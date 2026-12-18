"""Bounded and verifiable brand samples across administrative regions."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Callable, Mapping, Sequence

from common import collect_detail_pages

_MUNICIPALITIES = {name: name + "市" for name in ("北京", "上海", "天津", "重庆")}
_PROVINCE = r"[^省市区县,， ]{2,12}(?:省|自治区|特别行政区)"
_PLACE = rf"(?:{_PROVINCE}|[\u4e00-\u9fff]{{2,12}}(?:市|盟|自治州|地区))"
_DISTRICT = r"[\u4e00-\u9fff]{1,18}(?:区|县|旗|市)"
_ADDRESS_FIELDS = ("address", "ooStoreAddress", "addressValue", "ooStoreAddressValue")
_BRAND_FIELDS = ("ooStoreBrandList", "ooStoreBrand", "brandName")


def parse_store_regions(raw: str) -> tuple[tuple[str, ...], ...]:
    if not raw or raw.strip().lower() == "off":
        return ()
    regions: list[tuple[str, ...]] = []
    for value in re.split("[;；]", raw):
        parts = tuple(_MUNICIPALITIES.get(p.strip(), p.strip()) for p in re.split("[,，]", value))
        municipality = parts[0] in _MUNICIPALITIES.values()
        if len(parts) == 1:
            valid = bool(re.fullmatch(_PLACE, parts[0]))
        elif municipality:
            valid = len(parts) == 2 and bool(re.fullmatch(_DISTRICT, parts[1]))
        else:
            valid = (len(parts) in {2, 3} and bool(re.fullmatch(_PROVINCE, parts[0]))
                     and bool(re.fullmatch(_PLACE, parts[1])) and not re.fullmatch(_PROVINCE, parts[1])
                     and (len(parts) == 2 or bool(re.fullmatch(_DISTRICT, parts[2]))))
        if not valid:
            raise ValueError("门店分组须使用省、市及可选区县，直辖市可用简称，各组以分号分隔")
        if any(parts[:len(r)] == r or r[:len(parts)] == parts or (
            min(len(parts), len(r)) == 1 and (parts[0] in r or r[0] in parts)
        ) for r in regions):
            raise ValueError("门店分组不能重复或包含相互重叠的地区")
        regions.append(parts)
    return tuple(regions)


def _region_evidence(row: Mapping[str, Any], region: tuple[str, ...]) -> str:
    addresses = [row.get(field) for field in _ADDRESS_FIELDS]
    if any(row.get(k) for k in ("province", "city")):
        addresses.append(row)
    candidates: list[str] = []
    for value in addresses:
        if isinstance(value, Mapping):
            local = tuple(dict.fromkeys(_MUNICIPALITIES.get(p, p) for name in ("province", "city", "district", "county")
                                        if isinstance((p := value.get(name)), str) and p))
            if local and (local[:len(region)] == region or (len(region) == 1 and region[0] in local)):
                return "verified"
            if local and local != region[:len(local)]:
                candidates.append("".join(local))
            value = value.get("address") or value.get("value")
        if not isinstance(value, str) or not value.strip():
            continue
        value = re.sub(r"[\s,，、/]", "", value.strip()).removeprefix("中国")
        if not value or value in {"-", "--", "未知", "null"}:
            continue
        for name, full_name in _MUNICIPALITIES.items():
            if value.startswith(name) and not value.startswith(full_name):
                value = full_name + value[len(name):]
                break
        if any(value == "".join(region[:i]) for i in range(1, len(region))):
            continue
        candidates.append(value)
        if value.startswith("".join(region)):
            return "verified"
        if len(region) == 1 and (value in _MUNICIPALITIES and _MUNICIPALITIES[value] == region[0]
                                or re.match(rf"^{_PROVINCE}{re.escape(region[0])}", value)):
            return "verified"
    return "region_mismatch" if candidates else "region_missing"


def _verify_store(row: Any, region: tuple[str, ...], brand: str) -> tuple[str, str]:
    if not isinstance(row, Mapping):
        return "invalid_row", ""
    place = _region_evidence(row, region)
    if place == "region_mismatch":
        return place, ""
    observed_brand = next((row.get(k) for k in _BRAND_FIELDS if row.get(k)), None)
    brand_evidence = "brand_field"
    if observed_brand is not None:
        tags = observed_brand if isinstance(observed_brand, list) else re.split(r"[,，;；、]", str(observed_brand))
        if not any(str(tag).strip().casefold() == brand.casefold() for tag in tags):
            return "brand_mismatch", ""
    else:
        name = row.get("ooStoreName")
        if not isinstance(name, str) or brand.casefold() not in name.casefold():
            return "brand_missing", ""
        brand_evidence = "store_name"
    key = row.get("ooStoreId")
    if type(key) not in (str, int) or not str(key).strip() or str(key).strip() == "-":
        return "store_id_missing", ""
    return place, brand_evidence


def collect_store_regions(
    call: Callable,
    tool: str,
    arguments: dict[str, Any],
    regions: Sequence[tuple[str, ...]],
    *,
    get_rows: Callable,
    get_total: Callable,
    is_error: Callable,
    max_pages: int,
    query_by: str = "name",
) -> dict[str, Any]:
    if max_pages < len(regions):
        raise ValueError("门店分页总预算须至少为每个地区预留一页")
    if arguments.get("address"):
        raise ValueError("门店分组采样与单一地区条件不能同时使用")
    if query_by not in {"name", "brand"}:
        raise ValueError("门店分组检索须按门店名称或品牌字段")
    query = dict(arguments)
    brand = query.pop("ooStoreBrandList")
    query["ooStoreName" if query_by == "name" else "ooStoreBrandList"] = brand
    rows: dict[str, dict[str, Any]] = {}
    owners: dict[str, int] = {}
    region_stats: list[dict[str, Any]] = []
    pages_used = successful_pages = scanned = 0
    stop_reason = "regions_sampled"
    for index, region in enumerate(regions):
        allocation = (max_pages - pages_used) // (len(regions) - index)
        region_name = ",".join(region)
        rejected: Counter[str] = Counter()
        unverified_page = False

        def reject_page(payload: Any) -> bool:
            nonlocal unverified_page
            if is_error(payload):
                return True
            page = get_rows(payload)
            evidence = [_verify_store(row, region, brand) for row in page]
            if evidence and not any(brand_evidence for _, brand_evidence in evidence):
                rejected.update(verdict for verdict, _ in evidence)
                unverified_page = True
                return True
            return False

        result = collect_detail_pages(
            call, tool, {**query, "address": region_name},
            get_rows=get_rows, get_total=get_total, is_error=reject_page, max_pages=allocation,
        )
        info = result["_pagination"]
        pages_used += info["pages_fetched"]
        successful_pages += info["pages_succeeded"]
        scanned += info["rows_fetched"] + sum(rejected.values())
        reason = "store_conditions_unverified" if unverified_page else info["stop_reason"]
        group: dict[str, Any] = {
            "region": region_name, "pagination": {**info, "stop_reason": reason}, "excluded_rows": rejected,
        }
        region_stats.append(group)
        for row in result["resultList"]:
            verdict, brand_evidence = _verify_store(row, region, brand)
            if not brand_evidence:
                rejected[verdict] += 1
                continue
            key = str(row["ooStoreId"]).strip()
            candidate = {**row, "_region_source_condition": region_name, "_region_evidence": verdict,
                         "_brand_evidence": brand_evidence}
            if key not in rows:
                rows[key] = candidate
                owners[key] = index
                continue
            previous = rows[key]
            conditions = list(previous.get("_region_query_conditions") or [previous["_region_source_condition"]])
            if region_name not in conditions:
                conditions.append(region_name)
            if (previous["_region_evidence"] == verdict == "verified"
                    and previous["_region_source_condition"] != region_name):
                previous["_region_evidence"] = "region_conflict"
            rank = {"verified": 2, "region_conflict": 1, "region_missing": 0}
            incoming = (rank[verdict], brand_evidence == "brand_field")
            current = (rank[previous["_region_evidence"]], previous["_brand_evidence"] == "brand_field")
            if previous["_region_evidence"] != "region_conflict" and incoming > current:
                region_stats[owners[key]]["excluded_rows"]["duplicate_store"] += 1
                rows[key] = candidate
                owners[key] = index
            else:
                rejected["duplicate_store"] += 1
            rows[key]["_region_query_conditions"] = conditions
        if reason not in {"confirmed_empty", "total_exhausted", "max_pages", "missing_total"}:
            stop_reason = reason
            break
    group_rows: dict[int, list[dict[str, Any]]] = {}
    for key, row in rows.items():
        group_rows.setdefault(owners[key], []).append(row)
    for index, group in enumerate(region_stats):
        samples = group_rows.get(index, [])
        place_evidence = Counter(row["_region_evidence"] for row in samples)
        group.update(sample_count=len(samples), source_condition_only_count=place_evidence["region_missing"],
                     region_verified_count=place_evidence["verified"], region_conflict_count=place_evidence["region_conflict"],
                     brand_field_count=sum(row["_brand_evidence"] == "brand_field" for row in samples),
                     name_match_count=sum(row["_brand_evidence"] == "store_name" for row in samples),
                     excluded_rows=dict(group["excluded_rows"]))
    pagination = {
        "collection_mode": "business_region_sample", "page_size": arguments["pageSize"],
        "max_pages": max_pages, "call_budget": max_pages, "pages_fetched": pages_used,
        "pages_succeeded": successful_pages, "pages_requested": sum(
            g["pagination"].get("pages_requested", g["pagination"]["pages_fetched"]) for g in region_stats
        ),
        "rows_fetched": scanned, "rows_accepted": len(rows), "rows_scanned": len(rows), "sample_count": len(rows),
        "upstream_total": None, "total_pages": None, "remaining_rows": None, "unfetched_rows": None,
        "remaining_pages": None, "source_exhausted": False, "stop_reason": stop_reason,
        "latest_total": region_stats[-1]["pagination"]["latest_total"] if region_stats else None,
        "region_query_basis": query_by, "region_samples": region_stats,
        "unvisited_regions": [",".join(r) for r in regions[len(region_stats):]],
    }
    result = {"resultList": list(rows.values()), "_pagination": pagination}
    if stop_reason == "billing_unconfirmed":
        pagination["billing_status"] = result["billing_status"] = "unconfirmed"
    return result
