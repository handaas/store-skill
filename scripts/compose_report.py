#!/usr/bin/env python3
"""Compose a store big-data report by orchestrating the store MCP.

Calls the upstream store-mcp-server tools and assembles a structured JSON
payload rendered into a professional HTML / Markdown report. Supports
``--dry-run`` which returns a well-formed skeleton from the bundled sample data
WITHOUT contacting the MCP.

The store report has TWO modes:

- **Enterprise mode** (``--enterprise``): query a company's restaurant brands
  (`company_restaurant_branches`) and, for the top brand, its branch stats
  (`restaurant_branch_stats`, which takes a *brand id* as `matchKeyword`).
- **Search mode** (``--store-name`` / ``--brand`` / ``--category``): query
  offline stores directly via `offline_store_search`.

This file never prints secrets; MCP credentials live in the server's own .env.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re as _re
from functools import partial
from typing import Any, Dict, List, Mapping, Optional, Sequence
# V2 compatibility guard: legacy V1 report.html/report.md renderer removed.
def render_html(payload): return ''
def render_markdown(payload): return ''
def html_to_pdf(h, p): return None



from common import _pagination_total, billing_unconfirmed, large_page_plan
from common import REPORT_BANNER, REPORT_TYPE, attach_pagination, call_tool_once, collect_detail_pages, json_dumps, load_json_file, paid_call_scope, print_json
import mcp_client
from store_conclusions import synthesize_store_conclusions
def prepare_draft(payload): return payload


from store_content_review import apply_content_review
from store_footprint_model import build_store_footprint_model
from store_hygiene import clean_records_payload, summarize_hygiene
from store_forensics import build_store_forensics
from store_region_sampling import collect_store_regions, parse_store_regions
from deliver_store_workbook import build_store_workbook
from deliver_store_map import write_store_map_html

SAMPLE_PATH = pathlib.Path(__file__).resolve().parent.parent / "assets" / "report.example.json"

# Store MCP tools.
T_FUZZY = "store_bigdata_fuzzy_search"
T_BRANCHES = "store_bigdata_company_restaurant_branches"
T_OFFLINE_SEARCH = "store_bigdata_offline_store_search"
T_BRANCH_STATS = "store_bigdata_restaurant_branch_stats"
T_CATERING_SUPPLIERS = "store_bigdata_catering_suppliers"


def _available_tool_names() -> set[str]:
    try:
        if not mcp_client.get_connection_config():
            return set()
        return set(mcp_client.tool_names())
    except Exception:
        return set()


def _safe_filename(name: str) -> str:
    cleaned = _re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "目标主体")[:40]


def generate_deliverables(payload: Dict[str, Any], out_dir: pathlib.Path) -> List[Dict[str, str]]:
    """Produce mode-specific V3 deliverables:
      - `market`:        HTML看板 + Word专报 + Excel台账
      - `supply_chain`:  HTML看板 + Word专报
      - `brand_compare`: HTML看板 + Word专报 (bespoke institutional Word)
      - `enterprise`:    HTML看板 + Word专报 (bespoke institutional Word)
    """
    from store_scenarios import detect_store_mode
    mode = detect_store_mode(payload)
    if mode in ("market", "supply_chain"):
        from deliver_store_scenarios import generate_scenario_deliverables
        return generate_scenario_deliverables(payload, out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    subject = payload.get("subject") or {}
    core = payload.setdefault("core_analysis", {})
    if "store_footprint" not in core:
        core["store_footprint"] = build_store_footprint_model(
            payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
        )
    safe_name = _safe_filename(str(subject.get("enterprise") or subject.get("match_raw") or "目标主体"))
    html_path = out_dir / f"门店全国布局地图与看板_{safe_name}.html"
    docx_prefix = "多品牌线下门店对比专报" if mode == "brand_compare" else "企业线下门店布局与合规专报"
    docx_path = out_dir / f"{docx_prefix}_{safe_name}.docx"

    write_store_map_html(payload, html_path)
    cockpit_html = html_path.read_text(encoding="utf-8")
    from deliver_store_docx import build_store_standard_docx
    build_store_standard_docx(payload, docx_path, cockpit_html=cockpit_html, mode=mode)

    deliverables = [
        {"kind": "map_html", "title": "门店全国布局地图与看板（双态交互 HTML）", "path": str(html_path)},
        {"kind": "docx", "title": f"{docx_prefix}（可编辑 Word 专报）", "path": str(docx_path)},
    ]
    payload["deliverables"] = deliverables
    return deliverables


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _is_api_error(value: Any) -> bool:
    """Return True for failed MCP/tool envelopes, never for a successful empty result."""
    if value is None:
        return False
    if isinstance(value, str):
        text = value.strip().lower()
        return any(marker in text for marker in (
            "接口调用失败", "查询失败", "状态码：4", "状态码：5",
            "error executing tool", "validation error", "密钥错误", "鉴权失败",
        ))
    if isinstance(value, list):
        return any(_is_api_error(item) for item in value)
    if isinstance(value, dict):
        if value.get("isError") is True or value.get("is_error") is True or value.get("success") is False:
            return True
        if value.get("_error") not in (None, "", False) or value.get("error") not in (None, "", False):
            return True
        if set(value) <= {"text", "code", "status", "message", "msg"} and value.get("text"):
            text = str(value.get("text")).strip()
            if "查询数据为空" in text:
                return False
            return True
        return any(
            _is_api_error(value.get(key))
            for key in ("text", "message", "msg", "detail", "content")
            if key in value
        )
    return False


def _first_list(value: Any) -> List[Any]:
    """Extract business records without turning envelopes into phantom rows."""
    if _is_api_error(value):
        return []
    if isinstance(value, list):
        cleaned: List[Any] = []
        for item in value:
            if _is_api_error(item) or item in (None, "", {}, []):
                continue
            if isinstance(item, dict):
                business_values = [v for k, v in item.items() if k not in {"total", "count", "code", "message", "msg"}]
                if business_values and all(v in (None, "", "-", [], {}) for v in business_values):
                    continue
            cleaned.append(item)
        return cleaned
    if isinstance(value, dict):
        for key in ("resultList", "storeList", "list", "items", "data", "records"):
            nested = value.get(key)
            if isinstance(nested, list):
                return nested
        envelope_keys = {
            "text", "message", "msg", "code", "status", "success", "total", "count",
            "pageIndex", "pageSize", "isError", "is_error", "content", "structuredContent",
            "structured_content", "_error", "error",
        }
        if set(value) <= envelope_keys:
            return []
        if value:
            return [value]
    return []


def _first_record(value: Any) -> Dict[str, Any]:
    for record in _first_list(value):
        if isinstance(record, dict) and not _is_api_error(record):
            return record
    return {}


def _text(value: Any, limit: int = 0) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        t = json.dumps(value, ensure_ascii=False)
    else:
        t = str(value)
    t = " ".join(t.split())
    if limit and len(t) > limit:
        return t[: limit - 1].rstrip() + "…"
    return t


def _public_value(value: Any) -> str:
    """Render an upstream scalar/list/address dict without inventing fields."""
    if isinstance(value, list):
        return "、".join(_text(item) for item in value if item not in (None, "", "-"))
    if isinstance(value, dict):
        direct = value.get("value") or value.get("address")
        if direct:
            return _text(direct)
        parts = [value.get(key) for key in ("province", "city", "district") if value.get(key)]
        return "".join(_text(item) for item in parts)
    return _text(value)


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_call(tool: str, arguments: Dict[str, Any]) -> Any:
    try:
        result = call_tool_once(mcp_client.call_tool, tool, arguments)
        pending = billing_unconfirmed(result)
        if pending:
            return pending
        if _is_api_error(result):
            return {"_error": "API错误"}
        return result
    except Exception:
        return {"_error": "调用失败"}


def _safe_total(payload: Any, *keys: str) -> Any:
    if isinstance(payload, dict):
        if _is_api_error(payload):
            return None
        for key in keys:
            if payload.get(key) is not None:
                return payload.get(key)
        return payload.get("total")
    return None


def _failed_tools(sources: Mapping[str, Any]) -> List[str]:
    """Return only safe tool/dimension labels for failed calls."""
    return [name for name, payload in sources.items() if _is_api_error(payload)]


# --------------------------------------------------------------------------- #
# Resolution
# --------------------------------------------------------------------------- #

def resolve_enterprise_name(raw: str) -> Dict[str, Any]:
    raw = (raw or "").strip()
    if not raw:
        return {"keyword": "", "enterprise": "", "resolved": False, "reason": "关键词为空"}
    if any(suffix in raw for suffix in ("公司", "集团", "有限", "院", "厂", "中心", "事务所", "合作社", "合伙")):
        return {"keyword": raw, "enterprise": raw, "resolved": True, "reason": "视为企业全称"}
    fuzzy = _safe_call(T_FUZZY, {"matchKeyword": raw, "pageSize": 1})
    fuzzy_total = _int(_safe_total(fuzzy))
    if fuzzy_total is not None and fuzzy_total > 1:
        return {
            "keyword": raw,
            "enterprise": raw,
            "resolved": False,
            "reason": f"模糊查询返回多候选（{fuzzy_total}），未静默选择首条",
            "fuzzy_total": fuzzy_total,
            "fuzzy_requested": True,
        }
    record = _first_record(fuzzy)
    name = str(record.get("name") or "").strip()
    if name:
        return {"keyword": raw, "enterprise": name, "resolved": True, "reason": "由关键词模糊查询补全", "fuzzy_total": _int(_safe_total(fuzzy)), "record": record, "fuzzy_requested": True}
    return {"keyword": raw, "enterprise": raw, "resolved": False, "reason": "模糊查询未命中企业全称，按关键词直查", "fuzzy_requested": True}


# --------------------------------------------------------------------------- #
# Enterprise profile helpers (from fuzzy_search record)
# --------------------------------------------------------------------------- #

def _extract_profile(record: Dict[str, Any]) -> Dict[str, Any]:
    """Extract enterprise profile fields from a fuzzy_search record."""
    return {
        "name": _text(record.get("name")),
        "reg_capital": record.get("regCapitalValue"),
        "reg_capital_coin": _text(record.get("regCapitalCoinType")),
        "annual_turnover": _text(record.get("annualTurnover")),
        "oper_status": _text(record.get("operStatus")),
        "enterprise_type": _text(record.get("enterpriseType")),
        "found_time": _text(record.get("foundTime")),
        "legal_rep": _text(record.get("legalRepresentative")),
        "address": _text(record.get("address")),
        "homepage": _text(record.get("homepage")),
    }


def _format_capital(val: Any, coin: str = "") -> str:
    """Format capital value: 10995210218.0 -> '109.95 亿'."""
    try:
        v = float(val)
        if v >= 1e8:
            s = f"{v / 1e8:.2f} 亿"
        elif v >= 1e4:
            s = f"{v / 1e4:.2f} 万"
        else:
            s = f"{v:.0f}"
        if coin:
            s += f" {coin}"
        return s
    except (TypeError, ValueError):
        return _text(val) if val else "-"


def _enrich_metrics_with_profile(metrics: List[Dict[str, Any]], record: Any) -> List[Dict[str, Any]]:
    """Append enterprise profile metrics from a fuzzy_search record."""
    if not isinstance(record, dict):
        return metrics
    _prof = _extract_profile(record)
    if _prof.get("reg_capital") and _prof["reg_capital"] not in ("-", "", None):
        metrics.append({"label": "注册资本", "value": _format_capital(_prof["reg_capital"], _prof.get("reg_capital_coin", "")), "hint": "工商登记注册资本"})
    if _prof.get("found_time") and _prof["found_time"] != "-":
        metrics.append({"label": "成立时间", "value": _prof["found_time"], "hint": "工商登记成立日期"})
    if _prof.get("oper_status") and _prof["oper_status"] != "-":
        metrics.append({"label": "经营状态", "value": _prof["oper_status"], "hint": "工商登记经营状态"})
    if _prof.get("enterprise_type") and _prof["enterprise_type"] != "-":
        metrics.append({"label": "企业类型", "value": _prof["enterprise_type"], "hint": "工商登记企业类型"})
    if _prof.get("legal_rep") and _prof["legal_rep"] != "-":
        metrics.append({"label": "法定代表人", "value": _prof["legal_rep"], "hint": "工商登记法定代表人"})
    return metrics


def _derive_core_metrics(metrics: List[Dict[str, Any]], core: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Derive additional metrics from core analysis sections."""
    brands = core.get("brand_records", []) if isinstance(core, dict) else []
    branches = core.get("branch_city_stats", []) if isinstance(core, dict) else []
    if isinstance(brands, list) and brands:
        categories = set(str(r.get("一级类别", "")).strip() for r in brands if str(r.get("一级类别", "")).strip() not in ("", "-"))
        if categories:
            metrics.append({"label": "餐饮类别数", "value": str(len(categories)), "hint": "覆盖的餐饮一级类别数"})
        try:
            def _cnt(r):
                v = str(r.get("门店数", "0")).replace(",", "")
                return int(v) if v.isdigit() else 0
            top_brand = max(brands, key=_cnt)
            if top_brand.get("品牌名称"):
                cnt = _cnt(top_brand)
                metrics.append({"label": "主力品牌", "value": f"{top_brand['品牌名称']}（{cnt}家）", "hint": "门店数最多的品牌"})
        except (ValueError, TypeError):
            pass
    if isinstance(branches, list) and branches:
        try:
            nums = [int(str(r.get("门店数量", "0")).replace(",", "")) for r in branches if str(r.get("门店数量", "0")).replace(",", "").isdigit()]
            total = sum(nums)
            if total > 0:
                top3 = sum(sorted(nums, reverse=True)[:3])
                metrics.append({"label": "城市CR3", "value": f"{top3/total*100:.1f}%", "hint": "前3大城市门店集中度"})
        except (ValueError, TypeError):
            pass
    return metrics


# --------------------------------------------------------------------------- #
# Section builders
# --------------------------------------------------------------------------- #

def _contact_availability_label(item: Mapping[str, Any]) -> str:
    hm = item.get("hasMobile")
    hp = item.get("hasPhone")
    hc = item.get("hasContact")
    has_m = str(hm).strip() in ("1", "true", "True", "有")
    has_p = str(hp).strip() in ("1", "true", "True", "有")
    has_c = str(hc).strip() in ("1", "true", "True", "有")
    if has_m and has_p:
        return "有手机+固话"
    if has_m:
        return "有手机"
    if has_p:
        return "有固话"
    if has_c:
        return "有联系方式"
    if hm is not None or hp is not None or hc is not None:
        return "无公开联系方式"
    return "-"


def _parse_offline_row(item: Mapping[str, Any], subject: Mapping[str, Any], *, brand_override: str = "") -> Dict[str, Any]:
    cls = item.get("ooStoreCalClassification")
    cls_text = _text(cls) if not isinstance(cls, dict) else "、".join(_text(v) for v in cls.values() if v)
    actual_brand = _public_value(
        item.get("ooStoreBrandList") or item.get("ooStoreBrand") or item.get("brandName")
    ) or "-"
    resolved_brand = brand_override or (actual_brand if actual_brand != "-" else _text(subject.get("brand")) or "-")
    row = {
        "所属品牌": resolved_brand,
        "店铺名称": _text(item.get("ooStoreName")) or "-",
        "店铺分类": cls_text or "-",
        "店铺状态": _text(item.get("ooStoreStatus")) or "-",
        "商圈": _text(item.get("ooStoreTradingArea")) or "-",
        "人均价格": _text(item.get("ooStorePerCapitaConsumption")) or "-",
        "店铺排名": _text(item.get("ooStoreRank")) or "-",
        "联系方式可用": _contact_availability_label(item),
        "联系渠道数": _text(item.get("contactNumber")) or "-",
        "实际品牌": actual_brand,
        "实际地区": _public_value(item.get("address") or item.get("ooStoreAddress")) or "-",
        "实际地址": _public_value(item.get("ooStoreAddressValue") or item.get("addressValue")) or "-",
        "查询品牌条件": brand_override or _text(subject.get("brand")) or "-",
        "查询地区条件": _text(subject.get("address")) or "-",
        "查询地址条件": _text(subject.get("address_value")) or "-",
        "品牌匹配验证": ("以实际品牌字段为准" if item.get("ooStoreBrandList") or item.get("ooStoreBrand") or item.get("brandName")
                       else ("按所属品牌独立检索归集" if brand_override else ("未返回实际品牌，无法逐条验证多品牌条件" if subject.get("brand") else "未设置品牌条件"))),
        "地址匹配验证": ("以实际地区/地址字段为准" if item.get("address") or item.get("ooStoreAddress") or item.get("ooStoreAddressValue") or item.get("addressValue")
                       else ("未返回实际地区/地址，无法逐条验证地区条件" if subject.get("address") or subject.get("address_value") else "未设置地址条件")),
    }
    if region := item.get("_region_source_condition"):
        row["查询地区条件"] = "、".join(item.get("_region_query_conditions") or [str(region)])
        if row["实际地区"] == "-" and item.get("_region_evidence") == "verified":
            row["实际地区"] = "".join(_text(item.get(k)) for k in ("province", "city")) or "-"
        row["地址匹配验证"] = {
            "verified": "按返回地址核对",
            "region_conflict": "同一门店出现不同地区地址，归属待核实",
        }.get(item.get("_region_evidence"), "仅按来源筛选条件归集，暂无实际地址")
        row["品牌匹配验证"] = ("按返回品牌字段核对" if item.get("_brand_evidence") == "brand_field"
                             else "按门店名称关键词核对")
    return row


def _disclose_store_regions(report: Dict[str, Any], regions: Sequence[tuple[str, ...]], query_by: str) -> None:
    report["data_source"]["store_region_sample"] = True
    region_text = "、".join("".join(region) for region in regions)
    subject_label = "门店名称关键词" if query_by == "name" else "品牌字段"
    report["caliber"]["limit"] += (
        f"本次以{subject_label}分别查询{region_text}的来源样本。"
        "实际地区以记录地址为准；只有查询地区条件的样本单独核对，区域门店总量未汇总。"
    )
    detail = []
    for source, info in report["data_source"].get("pagination", {}).items():
        groups = [
            f"{item['region'].replace(',', '')}入样 {item['sample_count']} 家，"
            f"其中按实际地区核对 {item['region_verified_count']} 家，"
            f"品牌字段核对 {item.get('brand_field_count', 0)} 家，"
            f"名称匹配候选 {item.get('name_match_count', 0)} 家"
            + (f"，地址冲突待核实 {item['region_conflict_count']} 家" if item.get("region_conflict_count") else "")
            + ("，来源匹配总量未披露" if item.get("pagination", {}).get("stop_reason") == "missing_total" else "")
            for item in info.get("region_samples", [])
        ]
        if remaining := info.get("unvisited_regions"):
            groups.append(f"查询提前结束，{'、'.join(remaining)} 尚未查询")
        if groups:
            detail.append(f"{source}（{'，'.join(groups)}）。")
    report["caliber"]["limit"] += "".join(detail)


def build_subject(mode: str, raw: str, resolved: Mapping[str, Any], keyword_type: str, filters: Mapping[str, Any]) -> Dict[str, Any]:
    subject: Dict[str, Any] = {
        "mode": mode,
        "keywordType": keyword_type,
        "match_raw": raw,
    }
    if mode == "enterprise":
        subject.update({
            "enterprise": resolved.get("enterprise") or raw,
            "matchKeyword": resolved.get("enterprise") or raw,
            "resolved": bool(resolved.get("resolved")),
            "resolve_reason": resolved.get("reason", ""),
            "fuzzy_requested": bool(resolved.get("fuzzy_requested")),
        })
    elif mode == "brand_compare":
        blist = [str(b).strip() for b in (filters.get("brands") or []) if str(b).strip()]
        label = " vs ".join(blist) or raw
        subject.update({
            "enterprise": "",
            "matchKeyword": label,
            "brands": blist,
            "brand": ";".join(blist),
            "category": filters.get("category") or "",
            "address": filters.get("address") or "",
            "address_value": filters.get("address_value") or "",
            "with_contact": bool(filters.get("with_contact")),
        })
    else:
        subject.update({
            "enterprise": "",
            "matchKeyword": filters.get("store_name") or filters.get("brand") or filters.get("category") or raw,
            "store_name": filters.get("store_name") or "",
            "brand": filters.get("brand") or "",
            "category": filters.get("category") or "",
            "address": filters.get("address") or "",
            "address_value": filters.get("address_value") or "",
            "with_contact": bool(filters.get("with_contact")),
        })
    return subject


def build_metrics(branches: Any, branch_stats: Any, offline_search: Any) -> List[Dict[str, Any]]:
    metrics: List[Dict[str, Any]] = []
    b = branches if isinstance(branches, dict) else {}
    brand_total = _safe_total(b, "storeTotal", "total")
    if brand_total is not None:
        metrics.append({"label": "旗下品牌数", "value": _text(brand_total), "hint": "企业旗下餐饮品牌总数"})
    brand_list = _first_list(b.get("storeList") or b)
    if brand_list:
        # 旗下门店总数：汇总各品牌 brandStoreNum。
        total_stores = 0
        main_brand = ""
        main_n = 0
        for br in brand_list:
            if not isinstance(br, dict):
                continue
            n = _int(br.get("brandStoreNum")) or 0
            total_stores += n
            if n > main_n:
                main_n = n
                main_brand = _text(br.get("brandName")) or "-"
        if total_stores:
            metrics.append({"label": "门店总数(汇总)", "value": str(total_stores), "hint": "各品牌门店数汇总"})
        if main_brand and main_n:
            metrics.append({"label": "主力品牌门店数", "value": str(main_n), "hint": f"主力品牌“{main_brand}”门店数"})

    # 城市/省份覆盖：从 branches 主力品牌分布统计；回退到 branch_stats 接口。
    city_total: Any = None
    prov_total: Any = None
    if brand_list:
        try:
            top_brand = max(brand_list, key=lambda x: _int((x or {}).get("brandStoreNum")) or 0)
        except (TypeError, ValueError):
            top_brand = {}
        if isinstance(top_brand, dict):
            city_stats = _first_list(top_brand.get("brandStoreCityStats"))
            prov_stats = _first_list(top_brand.get("brandStoreProvinceStats"))
            city_total = len(city_stats) if city_stats else None
            prov_total = len(prov_stats) if prov_stats else None
    if city_total is None and isinstance(branch_stats, dict):
        city_total = branch_stats.get("cityStatsTotal")
    if prov_total is None and isinstance(branch_stats, dict):
        prov_total = branch_stats.get("provinceStatsTotal")
    if city_total is not None:
        metrics.append({"label": "覆盖城市数", "value": _text(city_total), "hint": "主力品牌门店覆盖城市数"})
    if prov_total is not None:
        metrics.append({"label": "覆盖省份数", "value": _text(prov_total), "hint": "主力品牌门店覆盖省份数"})

    offline_total = _safe_total(offline_search, "total")
    if offline_total is not None:
        metrics.append({"label": "线下门店检索结果", "value": _text(offline_total), "hint": "本次线下门店检索命中条数"})
    return [m for m in metrics if m.get("value") not in ("", None, "-")]


def requested_products(subject: Mapping[str, Any]) -> List[Dict[str, str]]:
    if subject.get("mode") in ("search", "brand_compare"):
        return [{"name": "线下门店检索", "product_id": "66ed53be15858a879f40242f"}]
    products: List[Dict[str, str]] = []
    if subject.get("fuzzy_requested"):
        products.append({"name": "企业模糊查询", "product_id": "675cea1f0e009a9ea37edaa1"})
    if subject.get("resolved") and not subject.get("blocked_reason"):
        products.append({"name": "餐饮品牌门店", "product_id": "66f3d8bf64bd2be52d68a0e9"})
    return products


def build_caliber(subject: Mapping[str, Any]) -> Dict[str, Any]:
    if subject.get("mode") == "enterprise":
        match_target = subject.get("enterprise") or subject.get("match_raw")
        match_type = "店铺大数据按企业主体匹配；支持企业名称、注册号、统一社会信用代码和企业 ID"
    elif subject.get("mode") == "brand_compare":
        blist = subject.get("brands") or []
        match_target = " vs ".join(blist) or subject.get("match_raw") or "多品牌对比"
        match_type = "按多品牌分别检索线下门店并横向对标（支持叠加地区、业态与联系方式筛选）"
    else:
        match_target = "、".join([v for v in (subject.get("store_name"), subject.get("brand"), subject.get("category"), subject.get("address"), subject.get("address_value")) if v]) or "线下门店检索条件"
        match_type = "店铺大数据按门店检索条件匹配（店铺名称 / 经营品牌 / 店铺分类 / 地区 / 地址" + (" / 仅含联系方式门店" if subject.get("with_contact") else "") + "）"
    products = [item["name"] for item in requested_products(subject)]
    if products == ["企业模糊查询"]:
        match_type = "仅执行企业模糊查询；主体未唯一确认，未调用餐饮品牌门店"
    return {
        "match_target": match_target,
        "match_type": match_type,
        "data_scope": "、".join(products) or "主体未确认，未调用业务数据产品",
        "products": products,
        "limit": "数据来自店铺公开数据库；少量字段可能存在更新延迟。城市与省份分布分别计算，不混合集中度；多品牌检索值是查询条件，不代表每条记录同时命中全部品牌。",
    }


def build_core_analysis(branches: Any, branch_stats: Any, offline_search: Any, subject: Mapping[str, Any]) -> Dict[str, Any]:
    # 餐饮品牌门店表 — brandClassification 是嵌套 dict {firstClassify, secondClassify}。
    b = branches if isinstance(branches, dict) else {}
    brand_rows = []
    for item in _first_list(b.get("storeList") or b):
        if not isinstance(item, dict):
            continue
        cls = item.get("brandClassification") or {}
        first_cls = cls.get("firstClassify") if isinstance(cls, dict) else None
        second_cls = cls.get("secondClassify") if isinstance(cls, dict) else None
        brand_rows.append({
            "品牌名称": _text(item.get("brandName")) or "-",
            "一级类别": _text(first_cls) or "-",
            "二级类别": _text(second_cls) or "-",
            "起源地": _text(item.get("brandCradle")) or "-",
            "门店数": _text(item.get("brandStoreNum")) or "-",
            "商场店数": _text(item.get("mallStoreNum")) or "-",
        })

    # 城市与省份保持两个独立统计口径，禁止混合计算集中度。
    city_rows: List[Dict[str, Any]] = []
    province_rows: List[Dict[str, Any]] = []
    top_brand_for_stats: Dict[str, Any] = {}
    source_brands = _first_list(b.get("storeList") or b)
    if source_brands:
        try:
            top_brand_for_stats = max(source_brands, key=lambda x: _int((x or {}).get("brandStoreNum")) or 0)
        except (TypeError, ValueError):
            top_brand_for_stats = {}
    if isinstance(top_brand_for_stats, dict):
        for item in _first_list(top_brand_for_stats.get("brandStoreCityStats")):
            if isinstance(item, dict):
                city_rows.append({"城市": _text(item.get("city")) or "-", "门店数量": _text(item.get("count")) or "-"})
        for item in _first_list(top_brand_for_stats.get("brandStoreProvinceStats")):
            if isinstance(item, dict):
                province_rows.append({"省份": _text(item.get("province")) or "-", "门店数量": _text(item.get("count")) or "-"})
    bs = branch_stats if isinstance(branch_stats, dict) and not _is_api_error(branch_stats) else {}
    if not city_rows:
        for item in _first_list(bs.get("cityStatsList")):
            if isinstance(item, dict):
                city_rows.append({"城市": _text(item.get("city")) or "-", "门店数量": _text(item.get("count")) or "-"})
    if not province_rows:
        for item in _first_list(bs.get("provinceStatsList")):
            if isinstance(item, dict):
                province_rows.append({"省份": _text(item.get("province")) or "-", "门店数量": _text(item.get("count")) or "-"})

    # 线下门店检索明细表
    offline_rows = []
    offline_total = _safe_total(offline_search, "total")
    for item in _first_list(offline_search):
        if not isinstance(item, dict):
            continue
        offline_rows.append(_parse_offline_row(item, subject))

    sections: List[Dict[str, Any]] = []
    if subject.get("mode") == "enterprise":
        if brand_rows:
            sections.append({"key": "brand_records", "title": "餐饮品牌门店", "kind": "table",
                             "note": f"展示 {len(brand_rows)} 个品牌",
                             "columns": [("品牌名称", "品牌名称"), ("一级类别", "一级类别"), ("二级类别", "二级类别"), ("起源地", "起源地"), ("门店数", "门店数"), ("商场店数", "商场店数")]})
        main_brand = top_brand_for_stats.get("brandName") if isinstance(top_brand_for_stats, dict) else None
        note_brand = f"；数据对应主力品牌“{main_brand}”" if main_brand else ""
        if city_rows:
            sections.append({"key": "branch_city_stats", "title": "餐饮门店城市分布", "kind": "bar",
                             "note": f"城市口径单独统计{note_brand}", "chart": {"name": "城市", "value": "门店数量", "orient": "h"},
                             "columns": [("城市", "城市"), ("门店数量", "门店数量")]})
        if province_rows:
            sections.append({"key": "branch_province_stats", "title": "餐饮门店省份分布", "kind": "bar",
                             "note": f"省份口径单独统计{note_brand}", "chart": {"name": "省份", "value": "门店数量", "orient": "h"},
                             "columns": [("省份", "省份"), ("门店数量", "门店数量")]})
    if offline_rows:
        note = (f"本次命中 {offline_total} 条，展示前 {len(offline_rows)} 条" if offline_total is not None
                else f"展示当前返回 {len(offline_rows)} 条")
        sections.append({"key": "offline_records", "title": "线下门店检索明细", "kind": "table", "note": note,
                         "columns": [("所属品牌", "所属品牌"), ("店铺名称", "店铺名称"), ("实际品牌", "实际品牌"), ("店铺分类", "店铺分类"), ("店铺状态", "店铺状态"), ("联系方式可用", "联系方式可用"), ("实际地区", "实际地区"), ("实际地址", "实际地址"), ("商圈", "商圈"), ("人均价格", "人均价格"), ("店铺排名", "店铺排名")]})
        if any(row.get("_region_source_condition") for row in _first_list(offline_search) if isinstance(row, Mapping)):
            sections[-1]["columns"][0] = ("查询品牌条件", "查询品牌")
            sections[-1]["columns"].extend([("查询地区条件", "查询地区条件"), ("地址匹配验证", "地址匹配验证"),
                                           ("品牌匹配验证", "品牌匹配验证")])

    return {"sections": sections, "brand_records": brand_rows, "branch_city_stats": city_rows,
            "branch_province_stats": province_rows, "offline_records": offline_rows}



def build_records(core: Mapping[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for item in core.get("brand_records") or []:
        out.append({
            "品牌名称": item.get("品牌名称") or "-",
            "门店数": item.get("门店数") or "-",
        })
    for item in core.get("offline_records") or []:
        out.append({
            "店铺名称": item.get("店铺名称") or "-",
            "店铺状态": item.get("店铺状态") or "-",
            "实际品牌": item.get("实际品牌") or "-",
            "实际地址": item.get("实际地址") or "-",
        })
    return out[:20]


def _concentration(rows: List[Mapping[str, Any]], top_n: int = 3) -> Dict[str, Any]:
    """Compute top-N concentration (CRn) of门店数量 across 地区 rows."""
    items = []
    for r in rows:
        try:
            items.append((r.get("城市") or r.get("省份") or "-", float(str(r.get("门店数量", 0)).replace(",", ""))))
        except (TypeError, ValueError):
            items.append((r.get("城市") or r.get("省份") or "-", 0.0))
    total = sum(v for _, v in items)
    if not total:
        return {}
    items.sort(key=lambda x: x[1], reverse=True)
    cr = sum(v for _, v in items[:top_n]) / total * 100
    return {"top": items[0][0], "top_type": "", "top_share": items[0][1] / total * 100, "cr": cr, "total": total}


def build_insights(subject: Mapping[str, Any], core: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    insights: List[Dict[str, Any]] = []
    metric_map = {m["label"]: str(m["value"]) for m in metrics}
    total = metric_map.get("门店总数(汇总)") or metric_map.get("旗下门店总数")
    brand_n = metric_map.get("旗下品牌数") or metric_map.get("品牌数量")
    city_n = metric_map.get("覆盖城市数")
    offline_n = metric_map.get("线下门店检索结果")

    if subject.get("mode") == "enterprise":
        if total:
            insights.append({
                "feature": "门店资产规模",
                "evidence": f"企业旗下餐饮门店总数（汇总）{total}。",
                "interpretation": "门店数汇总已查到的线下网点。省市分布可用于核对品牌覆盖地区。",
            })
        if brand_n:
            insights.append({
                "feature": "品牌矩阵",
                "evidence": f"旗下餐饮品牌 {brand_n} 个。",
                "interpretation": "多品牌矩阵通常意味着差异化定位与细分市场覆盖；单一品牌则代表集中化策略。",
            })
        if city_n:
            insights.append({
                "feature": "地域覆盖",
                "evidence": f"门店覆盖城市 {city_n} 个。",
                "interpretation": "覆盖城市数反映品牌可触达的消费市场广度；城市越分散，地域风险越分散。",
            })
    if offline_n:
        insights.append({
            "feature": "线下门店检索",
            "evidence": f"按检索条件命中线下门店 {offline_n} 家。",
            "interpretation": "命中量仅反映当前筛选条件下的返回规模；多品牌条件表示查询条件，不代表每条记录同时命中全部品牌。",
        })
    city_rows = core.get("branch_city_stats") or []
    if city_rows:
        conc = _concentration(city_rows, 3)
        if conc:
            insights.append({
                "feature": "城市门店集中度",
                "evidence": f"城市门店分布以“{conc['top']}”最多（占比约 {conc['top_share']:.0f}%），城市 CR3 为 {conc['cr']:.0f}%。",
                "interpretation": "该集中度仅在城市口径内计算，不与省份统计混合；且只代表所选主力品牌，不外推其他品牌。",
            })
    if not insights:
        insights.append({
            "feature": "数据完整性",
            "evidence": "部分维度未返回有效数据。",
            "interpretation": "建议核对匹配关键词（企业主体或门店检索条件），或核查检索口径与公开数据覆盖范围。",
        })
    return insights


def build_abstract(subject: Mapping[str, Any], core: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]]) -> str:
    if subject.get("mode") == "enterprise":
        name = subject.get("enterprise") or subject.get("match_raw") or "目标企业"
        parts = [f"本报告以“{name}”为分析对象，基于店铺公开数据，系统呈现企业旗下餐饮品牌门店、餐饮门店分布统计与线下门店检索明细。"]
    else:
        cond = "、".join([v for v in (subject.get("store_name"), subject.get("brand"), subject.get("category")) if v]) or "门店检索条件"
        parts = [f"本报告以“{cond}”为检索对象，基于店铺公开数据，系统呈现线下门店检索明细。"]
    if metrics:
        kv = "、".join(f"{m['label']} {m['value']}" for m in metrics[:5])
        parts.append(f"关键指标包括：{kv}。")
    parts.append("报告同时给出门店资产规模、品牌矩阵与地域覆盖的结构化解读，便于市场调研、选址分析与商业合作参考。")
    return "".join(parts)


# --------------------------------------------------------------------------- #
# Dry-run sample
# --------------------------------------------------------------------------- #

def build_dry_run_payload(
    mode: str,
    raw: str,
    keyword_type: str,
    filters: Mapping[str, Any],
    *,
    include_extended: bool = True,
    deep_probe: bool = True,
) -> Dict[str, Any]:
    from store_hygiene import clean_records_payload, summarize_hygiene
    from store_forensics import build_store_forensics

    try:
        sample = load_json_file(SAMPLE_PATH)
    except Exception:
        sample = {}
    sample = sample if isinstance(sample, dict) else {}
    enterprise_resolved = {"enterprise": filters.get("enterprise") or raw, "resolved": True, "reason": "dry-run"}
    if mode == "brand_compare":
        subject = build_subject(mode, raw, enterprise_resolved, keyword_type, filters)
    else:
        subject = sample.get("subject") or build_subject(mode, raw, enterprise_resolved, keyword_type, filters)
        subject = {**subject, "mode": mode, "match_raw": raw, "keywordType": keyword_type}
    core = dict(sample.get("core_analysis") or {})
    if mode == "brand_compare":
        blist = [str(b).strip() for b in (filters.get("brands") or []) if str(b).strip()] or ["示例品牌A", "示例品牌B"]
        core["brand_comparison"] = [
            {
                "品牌名称": b,
                "线下检索门店数": 1200 - idx * 350,
                "官方连锁门店数": "-",
                "商场店数": "-",
                "样本门店数": 50,
                "覆盖城市数": f"{18 - idx * 4} 城(样本)",
                "覆盖省份数": f"{9 - idx * 2} 省(样本)",
                "平均人均消费": f"约 ¥{22.5 + idx * 4.0:.1f}",
                "avg_spend_num": round(22.5 + idx * 4.0, 1),
                "在营门店数": 48 - idx * 3,
                "含联系方式门店": f"{40 - idx * 5}/50（约 {(40 - idx * 5) * 2}%）",
                "核心城市样本": "上海市、北京市、杭州市",
            }
            for idx, b in enumerate(blist)
        ]
        for row in core.get("offline_records") or []:
            if isinstance(row, dict):
                row.setdefault("所属品牌", blist[0])
                row.setdefault("联系方式可用", "有手机")
        metrics = [
            {"label": "对比品牌数", "value": f"{len(blist)} 个", "hint": "本次横向对比的线下品牌数"},
            {"label": "领先品牌检索门店", "value": f"{blist[0]}（1200 家）", "hint": "样例演练数据"},
        ]
    if not include_extended:
        core.pop("catering_suppliers_raw", None)
    if mode != "brand_compare":
        metrics = sample.get("metrics") or []
    _, a1 = clean_records_payload(core.get("brand_records") or [], dataset="品牌门店明细(样例)", key_fields=("品牌名称", "brandName"))
    _, a2 = clean_records_payload(core.get("branch_city_stats") or core.get("branch_stats") or [], dataset="城市分布(样例)", key_fields=("城市", "地区"))
    _, a3 = clean_records_payload(core.get("offline_records") or [], dataset="线下门店(样例)", key_fields=("店铺名称", "实际地址"))
    data_hygiene = summarize_hygiene([a1, a2, a3])
    report = _assemble(subject, core, metrics, dry_run=True)
    fp_model = build_store_footprint_model(report, dry_run=True)
    report["core_analysis"]["store_footprint"] = fp_model
    report["core_analysis"]["store_forensics"] = build_store_forensics(
        fp_model,
        extended_enabled=bool(include_extended),
        deep_probe_enabled=bool(deep_probe),
        dry_run=True,
    )
    if deep_probe and mode == "enterprise":
        import risk_time_split
        report["risk_dual_track"] = risk_time_split.analyze_risk_bundle_dual(
            litigation_profile={"edTotal": 0, "limitedTotal": 0, "enforcementTotal": 0, "caKaitingTotal": 3, "caKaitingList": [{"caRelatedCaseNumber": "(2022)沪01民初10号"}]},
            penalties={"punishmentCount": 1, "punishmentList": [{"punishDecisionDate": dt.date.today().isoformat(), "punishContent": "【样例演练】食品经营规范提示"}]},
        )
    report.setdefault("data_source", {})["data_hygiene"] = data_hygiene
    report["data_source"]["enabled_modules"] = {
        "deep_probe_enabled": bool(deep_probe),
        "extended_enabled": bool(include_extended),
    }
    return synthesize_store_conclusions(report)


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #

def _assemble(subject: Mapping[str, Any], core: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]], *, dry_run: bool, tool_errors: Optional[List[str]] = None) -> Dict[str, Any]:
    abstract = build_abstract(subject, core, metrics)
    records = build_records(core)
    insights = build_insights(subject, core, metrics)
    # Quality gate: count populated core-analysis sections.
    ca = core if isinstance(core, dict) else {}
    secs = ca.get("sections", [])
    if secs:
        total_secs = len(secs)
        populated = sum(1 for s in secs if isinstance(s, dict) and ca.get(s.get("key")) not in (None, "", [], {}))
    else:
        total_secs = max(1, len([k for k in ca if k != "sections"]))
        populated = sum(1 for k in ca if k != "sections" and ca.get(k) not in (None, "", [], {}))
    quality_report = {
        "total_sections": total_secs,
        "populated_sections": populated,
        "empty_sections": total_secs - populated,
        "coverage_pct": round(populated / max(1, total_secs) * 100),
    }
    if populated == 0:
        if subject.get("blocked_reason"):
            abstract = f"主体未唯一解析，已停止后续数据产品调用：{subject.get('blocked_reason')}。本报告不包含主体画像或业务结论。"
        elif tool_errors:
            abstract = "本次查询未获得有效核心数据，且存在上游调用失败维度：" + "、".join(tool_errors) + "。不据此生成业务规模或市场结论。"
        else:
            abstract = "本次查询未返回有效核心数据；报告仅记录查询边界，不生成业务规模或市场结论。"
        import sys
        print("⚠️ 交付检查提示: 所有核心分析维度均无数据", file=sys.stderr)
    if subject.get("mode") == "enterprise":
        title = f"{subject.get('enterprise') or '目标企业'} 店铺大数据报告"
    elif subject.get("mode") == "brand_compare":
        blist = subject.get("brands") or []
        title = f"“{' vs '.join(blist) or '多品牌'}” 线下门店多品牌对比报告"
    else:
        cond = "、".join([v for v in (subject.get("store_name"), subject.get("brand"), subject.get("category")) if v]) or "线下门店"
        title = f"“{cond}” 店铺大数据报告"
    report = {
        "report_type": REPORT_TYPE,
        "title": title,
        "banner": REPORT_BANNER,
        "subject": dict(subject),
        "abstract": abstract,
        "summary": abstract,
        "executive_summary": ((["主体解析受阻：" + str(subject.get("blocked_reason")) + "；已停止主体数据调用。"] if subject.get("blocked_reason") else (["数据缺口：" + "、".join(tool_errors or []) + "未成功返回，本报告仅呈现成功维度。"] if tool_errors else [])) + ([item["interpretation"] for item in insights][:5] or [abstract[:120]])),
        "metrics": list(metrics),
        "caliber": build_caliber(subject),
        "core_analysis": dict(core),
        "representative_records": records,
        "insights": insights,
        "data_source": {
            "mcp_server": "store-mcp-server",
            "products": requested_products(subject),
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "tool_errors": list(tool_errors or []),
            "blocked_reason": subject.get("blocked_reason"),
            "quality_report": quality_report,
        },
    }
    return apply_content_review(report)


def _brand_rank_page_plan(
    rows: List[Any], total_pages: int, budget: int, *, allow_large_scope: bool = True,
) -> List[int]:
    """Sample more page positions when the source shows ordered store ranks."""
    if budget < 2:
        return []
    ranks = []
    for row in rows:
        rank = _pagination_total(row.get("ooStoreRank")) if isinstance(row, Mapping) else None
        if rank is None:
            return []
        ranks.append(rank)
    if len(set(ranks)) < 3 or (ranks != sorted(ranks) and ranks != sorted(ranks, reverse=True)):
        return []
    if allow_large_scope and (plan := large_page_plan(rows, total_pages, budget)):
        return plan
    depth = min(total_pages, 3 * budget)
    return [1 + ((depth - 1) * step) // (budget - 1) for step in range(budget)]


@paid_call_scope
def build_payload_enterprise(
    raw: str,
    keyword_type: str,
    page_size: int,
    *,
    max_pages: int = 6,
    include_extended: bool = False,
    deep_probe: bool = False,
    probe_top: int = 10,
    store_regions: Sequence[tuple[str, ...]] = (),
    store_region_match: str = "name",
) -> Dict[str, Any]:
    from store_hygiene import clean_branches_payload, clean_records_payload, summarize_hygiene
    from store_forensics import build_store_forensics

    resolved = resolve_enterprise_name(raw)
    if not resolved.get("resolved"):
        subject = build_subject("enterprise", raw, resolved, keyword_type, {})
        subject["blocked_reason"] = resolved.get("reason") or "企业主体未唯一解析"
        report = _assemble(subject, build_core_analysis({}, {}, {}, subject), [], dry_run=False)
        report["data_source"]["blocked_reason"] = subject["blocked_reason"]
        report["data_source"]["data_hygiene"] = summarize_hygiene([])
        report["data_source"]["enabled_modules"] = {"deep_probe_enabled": bool(deep_probe), "extended_enabled": bool(include_extended)}
        return report
    enterprise = resolved["enterprise"]
    mk_args: Dict[str, Any] = {"matchKeyword": enterprise, "keywordType": keyword_type}
    raw_branches = _safe_call(T_BRANCHES, mk_args)

    # First-step MCP data hygiene BEFORE aggregation/forensics/deliverables
    branches, hy_audits = clean_branches_payload(raw_branches)

    # NOTE: branches 响应不带 brandId，且 branch_stats 接口按品牌 id 查询；因此
    # 企业模式的门店分布直接来自 branches 响应里的 brandStoreCityStats /
    # brandStoreProvinceStats（见 build_core_analysis），不再调用 branch_stats。
    branch_stats: Any = {}

    suppliers_raw = None
    if include_extended and T_CATERING_SUPPLIERS in _available_tool_names():
        raw_sup = _safe_call(T_CATERING_SUPPLIERS, mk_args)
        if isinstance(raw_sup, dict) and not _is_api_error(raw_sup):
            suppliers_raw, sup_aud = clean_records_payload(
                raw_sup, dataset="餐饮合作供应商明细", key_fields=("supplierName", "enterpriseName", "name"),
            )
            hy_audits.append(sup_aud)
        else:
            suppliers_raw = raw_sup

    # Supplemental multi-page offline store sample in enterprise mode so workbook/dashboard includes deep store details
    offline_sample: Any = {}
    raw_off: Any = None
    if T_OFFLINE_SEARCH in _available_tool_names():
        brand_candidates = [
            _text(r.get("brandName") or r.get("name") or r.get("ooStoreBrand") or r.get("brand"))
            for r in _first_list(branches)
            if isinstance(r, Mapping)
        ]
        top_brand = next((b for b in brand_candidates if b and b != "-"), "")
        if top_brand:
            eff_ps = min(max(int(page_size or 50), 1), 50)
            eff_mp = max(1, int(max_pages or 6))
            brand_args = {"ooStoreBrandList": top_brand, "pageSize": eff_ps}
            if store_regions:
                raw_off = collect_store_regions(
                    _safe_call, T_OFFLINE_SEARCH, brand_args, store_regions,
                    get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                    max_pages=eff_mp, query_by=store_region_match,
                )
            else:
                raw_off = collect_detail_pages(
                    _safe_call, T_OFFLINE_SEARCH, brand_args,
                    get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                    max_pages=eff_mp, page_plan=None if deep_probe else _brand_rank_page_plan,
                )
                if not _is_api_error(raw_off) and not _first_list(raw_off):
                    raw_off = collect_detail_pages(
                        _safe_call, T_OFFLINE_SEARCH,
                        {"ooStoreName": top_brand, "pageSize": eff_ps},
                        get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                        max_pages=eff_mp,
                    )
            if isinstance(raw_off, dict) and not _is_api_error(raw_off):
                offline_sample, off_aud = clean_records_payload(
                    raw_off, dataset="品牌线下门店抽样明细", key_fields=("ooStoreId", "ooStoreName", "storeName", "ooStoreAddress", "address"),
                )
                hy_audits.append(off_aud)

    data_hygiene = summarize_hygiene(hy_audits)

    subject = build_subject("enterprise", raw, resolved, keyword_type, {})
    core = build_core_analysis(branches, branch_stats, offline_sample, subject)
    if isinstance(suppliers_raw, dict) and not _is_api_error(suppliers_raw):
        core["catering_suppliers_raw"] = suppliers_raw
    metrics = build_metrics(branches, branch_stats, offline_sample if isinstance(offline_sample, dict) else {})
    _derive_core_metrics(metrics, core if isinstance(core, dict) else {})
    report = _assemble(subject, core, metrics, dry_run=False, tool_errors=_failed_tools({"餐饮品牌门店": branches}))
    if raw_off is not None:
        report = attach_pagination(report, {"品牌线下门店": raw_off})
        if store_regions:
            _disclose_store_regions(report, store_regions, store_region_match)
    if isinstance(suppliers_raw, dict) and not _is_api_error(suppliers_raw):
        report.setdefault("data_source", {}).setdefault("products", []).append({"name": "餐饮合作供应商", "product_id": "66f3d8bf64bd2be52d68a11a"})

    fp_model = build_store_footprint_model(report, dry_run=False)
    report["core_analysis"]["store_footprint"] = fp_model

    probe_result: Optional[Dict[str, Any]] = None
    if deep_probe and probe_top > 0 and enterprise:
        from store_cross_probe import probe_brand_parent_store
        probe_result = probe_brand_parent_store(enterprise, max_entities=probe_top)
        target_dual = probe_result.get("target_risk_dual") if isinstance(probe_result, Mapping) else None
        if isinstance(target_dual, Mapping) and (target_dual.get("current_items") or target_dual.get("historical_items")):
            report["risk_dual_track"] = dict(target_dual)
    forensics = build_store_forensics(
        fp_model,
        probe_result=probe_result,
        extended_enabled=bool(include_extended),
        deep_probe_enabled=bool(deep_probe),
        dry_run=False,
    )
    report["core_analysis"]["store_forensics"] = forensics
    report.setdefault("data_source", {})["data_hygiene"] = data_hygiene
    report["data_source"]["enabled_modules"] = {
        "deep_probe_enabled": bool(deep_probe),
        "extended_enabled": bool(include_extended),
    }
    return synthesize_store_conclusions(report)


@paid_call_scope
def build_payload_search(
    filters: Mapping[str, Any],
    page_size: int,
    max_pages: int = 6,
    *,
    deep_probe: bool = False,
    probe_top: int = 10,
) -> Dict[str, Any]:
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages 必须为正整数")
    search_args: Dict[str, Any] = {"pageSize": min(max(page_size, 1), 50)}
    if filters.get("store_name"):
        search_args["ooStoreName"] = filters["store_name"]
    if filters.get("brand"):
        search_args["ooStoreBrandList"] = filters["brand"]
    if filters.get("category"):
        search_args["ooStoreCalClassification"] = filters["category"]
    if filters.get("address"):
        search_args["address"] = filters["address"]
    if filters.get("address_value"):
        search_args["ooStoreAddressValue"] = filters["address_value"]
    if filters.get("with_contact"):
        search_args["hasMobile"] = "1"
    raw_offline = collect_detail_pages(_safe_call, T_OFFLINE_SEARCH, search_args,
                                       get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                                       max_pages=max_pages)
    if filters.get("with_contact") and not _is_api_error(raw_offline) and not _first_list(raw_offline):
        fallback_args = {k: v for k, v in search_args.items() if k != "hasMobile"}
        fallback_args["hasPhone"] = 1
        raw_offline = collect_detail_pages(_safe_call, T_OFFLINE_SEARCH, fallback_args,
                                           get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                                           max_pages=max_pages)
    offline_search, off_aud = clean_records_payload(
        raw_offline,
        dataset="线下门店检索明细",
        key_fields=("ooStoreName", "storeName", "ooStoreAddress", "address"),
    )
    data_hygiene = summarize_hygiene([off_aud])

    raw = filters.get("store_name") or filters.get("brand") or filters.get("category") or filters.get("address") or ""
    subject = build_subject("search", raw, {}, "name", filters)
    core = build_core_analysis({}, {}, offline_search, subject)
    metrics = build_metrics({}, {}, offline_search)
    if filters.get("with_contact"):
        contact_hits = sum(
            1 for r in (core.get("offline_records") or [])
            if isinstance(r, Mapping) and str(r.get("联系方式可用") or "").startswith("有")
        )
        metrics.append({
            "label": "含联系方式样本",
            "value": f"{contact_hits}/{len(core.get('offline_records') or [])} 家",
            "hint": "已启用联系方式过滤（手机/固话），便于本地拓展线索跟进",
        })
    report = attach_pagination(
        _assemble(subject, core, metrics, dry_run=False, tool_errors=_failed_tools({"线下门店检索": offline_search})),
        {"线下门店检索": offline_search},
    )
    fp_model = build_store_footprint_model(report, dry_run=False)
    report["core_analysis"]["store_footprint"] = fp_model
    report["core_analysis"]["store_forensics"] = build_store_forensics(
        fp_model,
        probe_result=None,
        extended_enabled=False,
        deep_probe_enabled=False,
        dry_run=False,
    )
    report.setdefault("data_source", {})["data_hygiene"] = data_hygiene
    report["data_source"]["enabled_modules"] = {
        "deep_probe_enabled": False,
        "extended_enabled": False,
        "with_contact": bool(filters.get("with_contact")),
    }
    return synthesize_store_conclusions(report)


def _infer_city_and_province_from_store(row: Mapping[str, Any]) -> tuple[str, str]:
    from store_footprint_model import _CITY_TO_PROVINCE, _infer_province
    blob = " ".join(str(row.get(k) or "") for k in ("实际地区", "实际地址", "店铺名称", "商圈"))
    prov = _infer_province(blob)
    city = ""
    for c_pre in _CITY_TO_PROVINCE:
        if c_pre in blob:
            city = c_pre + "市"
            if not prov:
                prov = _CITY_TO_PROVINCE[c_pre]
            break
    return city, prov


@paid_call_scope
def build_payload_brands(
    brands: Sequence[str],
    filters: Mapping[str, Any],
    page_size: int = 50,
    max_pages: int = 6,
    *,
    deep_probe: bool = False,
    store_regions: Sequence[tuple[str, ...]] = (),
    store_region_match: str = "name",
) -> Dict[str, Any]:
    """Compare multiple retail/catering brands side by side using store-mcp-server's own tools."""
    from store_hygiene import clean_records_payload, summarize_hygiene
    from store_forensics import build_store_forensics

    clean_brands = [b.strip() for b in brands if b and b.strip()][:6]
    eff_filters = dict(filters)
    eff_filters["brands"] = clean_brands
    subject = build_subject("brand_compare", " vs ".join(clean_brands), {}, "name", eff_filters)

    hy_audits: List[Dict[str, Any]] = []
    comp_rows: List[Dict[str, Any]] = []
    merged_offline: List[Dict[str, Any]] = []
    agg_city_counter: Dict[str, int] = {}
    agg_prov_counter: Dict[str, int] = {}
    tool_errors: Dict[str, Any] = {}
    paginated_map: Dict[str, Any] = {}
    avail_tools = _available_tool_names()

    eff_page_size = min(max(page_size, 1), 50)
    page_plan = None if deep_probe or filters.get("with_contact") else partial(
        _brand_rank_page_plan, allow_large_scope=not (filters.get("address") or filters.get("category")),
    )
    for brand in clean_brands:
        q_args: Dict[str, Any] = {"ooStoreBrandList": brand, "pageIndex": 1, "pageSize": eff_page_size}
        if filters.get("address"):
            q_args["address"] = filters["address"]
        if filters.get("category"):
            q_args["ooStoreCalClassification"] = filters["category"]
        if filters.get("with_contact"):
            q_args["hasMobile"] = "1"
        if store_regions:
            raw_res = collect_store_regions(
                _safe_call, T_OFFLINE_SEARCH, q_args, store_regions,
                get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                max_pages=max_pages, query_by=store_region_match,
            )
        else:
            raw_res = collect_detail_pages(
                _safe_call, T_OFFLINE_SEARCH, q_args,
                get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                max_pages=max_pages, page_plan=page_plan,
            )
            if not _is_api_error(raw_res) and not _first_list(raw_res):
                q_fallback = {k: v for k, v in q_args.items() if k != "ooStoreBrandList"}
                q_fallback["ooStoreName"] = brand
                raw_res = collect_detail_pages(
                    _safe_call, T_OFFLINE_SEARCH, q_fallback,
                    get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
                    max_pages=max_pages,
                )
        tool_errors[f"线下门店检索({brand})"] = raw_res
        cleaned, aud = clean_records_payload(
            raw_res,
            dataset=f"品牌线下门店({brand})",
            key_fields=("ooStoreId",) if store_regions else ("ooStoreName", "storeName", "ooStoreAddress", "address"),
        )
        hy_audits.append(aud)
        paginated_map[f"线下门店({brand})"] = cleaned
        total_n = _int(_safe_total(cleaned, "total"))

        b_offline_rows: List[Dict[str, Any]] = []
        spend_vals: List[float] = []
        operating_n = 0
        contact_n = 0
        b_cities: Dict[str, int] = {}
        b_provs: Dict[str, int] = {}
        for item in _first_list(cleaned):
            if not isinstance(item, dict):
                continue
            row = _parse_offline_row(item, subject, brand_override=brand)
            b_offline_rows.append(row)
            merged_offline.append(row)
            st_s = str(row.get("店铺状态") or "")
            if any(k in st_s for k in ("营业", "在营")) and not any(k in st_s for k in ("暂停", "尚未", "歇业", "关闭")):
                operating_n += 1
            if str(row.get("联系方式可用") or "").startswith("有"):
                contact_n += 1
            raw_spend = item.get("ooStorePerCapitaConsumption")
            try:
                sv = float(raw_spend)
                if sv > 0:
                    spend_vals.append(sv)
            except (TypeError, ValueError):
                pass
            geography = row
            if store_regions:
                geography = {k: row[k] for k in ("实际地区", "实际地址")} if item["_region_evidence"] == "verified" else {}
            c_name, p_name = _infer_city_and_province_from_store(geography)
            if c_name:
                b_cities[c_name] = b_cities.get(c_name, 0) + 1
                agg_city_counter[c_name] = agg_city_counter.get(c_name, 0) + 1
            if p_name:
                b_provs[p_name] = b_provs.get(p_name, 0) + 1
                agg_prov_counter[p_name] = agg_prov_counter.get(p_name, 0) + 1

        # Optional official chain branch enrichment via store's own fuzzy + company_restaurant_branches + branch_stats
        official_stores: Any = "-"
        official_malls: Any = "-"
        official_city_n: Optional[int] = None
        official_prov_n: Optional[int] = None
        official_top_cities: List[str] = []
        if T_FUZZY in avail_tools and T_BRANCHES in avail_tools:
            fres = _safe_call(T_FUZZY, {"matchKeyword": brand, "pageIndex": 1, "pageSize": 10})
            cands = [c for c in _first_list(fres) if isinstance(c, dict) and str(c.get("name") or "").strip()]
            cands.sort(key=lambda c: float(c.get("regCapitalValue") or 0), reverse=True)
            for cand in cands[:6]:
                cname = str(cand.get("name") or "").strip()
                br = _safe_call(T_BRANCHES, {"matchKeyword": cname, "keywordType": "name"})
                matched_br = None
                for b_item in _first_list(br.get("storeList") if isinstance(br, dict) else br):
                    if not isinstance(b_item, dict):
                        continue
                    bnm = str(b_item.get("brandName") or "").strip()
                    if bnm and (brand in bnm or bnm in brand):
                        matched_br = b_item
                        break
                if matched_br:
                    if matched_br.get("brandStoreNum") is not None:
                        official_stores = _int(matched_br.get("brandStoreNum")) or matched_br.get("brandStoreNum")
                    if matched_br.get("mallStoreNum") is not None:
                        official_malls = _int(matched_br.get("mallStoreNum")) or matched_br.get("mallStoreNum")
                    c_stats = _first_list(matched_br.get("brandStoreCityStats"))
                    p_stats = _first_list(matched_br.get("brandStoreProvinceStats"))
                    bid = str(matched_br.get("brandId") or "").strip()
                    if (not c_stats or not p_stats) and bid and T_BRANCH_STATS in avail_tools:
                        bs_extra = _safe_call(T_BRANCH_STATS, {"matchKeyword": bid, "pageIndex": 1, "pageSize": 50})
                        if isinstance(bs_extra, dict) and not _is_api_error(bs_extra):
                            c_stats = c_stats or _first_list(bs_extra.get("cityStatsList"))
                            p_stats = p_stats or _first_list(bs_extra.get("provinceStatsList"))
                    if c_stats:
                        official_city_n = len(c_stats)
                        official_top_cities = [
                            f"{x.get('city')}({x.get('count')})"
                            for x in sorted(c_stats, key=lambda r: _int((r or {}).get("count")) or 0, reverse=True)[:3]
                            if isinstance(x, dict) and x.get("city")
                        ]
                        for x in c_stats:
                            if isinstance(x, dict) and x.get("city"):
                                cn = str(x["city"]).strip()
                                cv = _int(x.get("count")) or 0
                                if cv > 0:
                                    agg_city_counter[cn] = agg_city_counter.get(cn, 0) + cv
                    if p_stats:
                        official_prov_n = len(p_stats)
                        for x in p_stats:
                            if isinstance(x, dict) and x.get("province"):
                                pn = str(x["province"]).strip()
                                pv = _int(x.get("count")) or 0
                                if pv > 0:
                                    agg_prov_counter[pn] = agg_prov_counter.get(pn, 0) + pv
                    break

        avg_spend_num = round(sum(spend_vals) / len(spend_vals), 1) if spend_vals else None
        sample_n = len(b_offline_rows)
        contact_txt = f"{contact_n}/{sample_n}（约 {contact_n / sample_n * 100:.0f}%）" if sample_n else "-"
        top_cities_txt = (
            "、".join(official_top_cities)
            if official_top_cities
            else ("、".join(f"{k}({v})" for k, v in sorted(b_cities.items(), key=lambda kv: kv[1], reverse=True)[:3]) or "-")
        )
        comp_rows.append({
            "品牌名称": brand,
            "线下检索门店数": None if store_regions else total_n if total_n is not None else sample_n,
            "官方连锁门店数": official_stores,
            "商场店数": official_malls,
            "样本门店数": sample_n,
            "覆盖城市数": f"{official_city_n} 城" if official_city_n is not None else (f"{len(b_cities)} 城(样本)" if b_cities else "-"),
            "覆盖省份数": f"{official_prov_n} 省" if official_prov_n is not None else (f"{len(b_provs)} 省(样本)" if b_provs else "-"),
            "平均人均消费": f"约 ¥{avg_spend_num:.1f}" if avg_spend_num is not None else "-",
            "avg_spend_num": avg_spend_num,
            "在营门店数": operating_n,
            "含联系方式门店": contact_txt,
            "核心城市样本": top_cities_txt,
        })

    comp_rows.sort(key=lambda r: int(r.get("线下检索门店数") or 0), reverse=True)
    city_rows = [{"城市": k, "门店数量": str(v)} for k, v in sorted(agg_city_counter.items(), key=lambda kv: kv[1], reverse=True)[:20]]
    prov_rows = [{"省份": k, "门店数量": str(v)} for k, v in sorted(agg_prov_counter.items(), key=lambda kv: kv[1], reverse=True)[:34]]

    sections: List[Dict[str, Any]] = [
        {
            "key": "brand_comparison",
            "title": "多品牌线下门店横向对比",
            "kind": "table",
            "note": (f"横向对比 {len(comp_rows)} 个品牌的地区来源样本、样本人均消费与已核对的覆盖范围"
                     if store_regions else f"横向对比 {len(comp_rows)} 个品牌线下门店总量、样本人均消费与覆盖范围（每品牌独立检索）"),
            "columns": [
                ("品牌名称", "品牌名称"), ("线下检索门店数", "线下检索门店数"), ("官方连锁门店数", "官方连锁门店数"),
                ("样本门店数", "样本门店数"), ("覆盖城市数", "覆盖城市数"), ("覆盖省份数", "覆盖省份数"),
                ("平均人均消费", "平均人均消费"), ("含联系方式门店", "含联系方式门店"), ("核心城市样本", "核心城市样本"),
            ],
        },
        {
            "key": "offline_records",
            "title": "各品牌代表性线下门店明细",
            "kind": "table",
            "note": (f"共汇集 {len(merged_offline)} 条候选样本，按查询品牌归集" if store_regions
                     else f"共汇集 {len(merged_offline)} 条代表性线下门店样本，按「所属品牌」独立标注"),
            "columns": [
                (("查询品牌条件", "查询品牌") if store_regions else ("所属品牌", "所属品牌")),
                ("店铺名称", "店铺名称"), ("店铺分类", "店铺分类"),
                ("店铺状态", "店铺状态"), ("联系方式可用", "联系方式可用"), ("实际地区", "实际地区"),
                ("实际地址", "实际地址"), ("商圈", "商圈"), ("人均价格", "人均价格"),
            ],
        },
    ]
    core: Dict[str, Any] = {
        "sections": sections,
        "brand_records": [],
        "brand_comparison": comp_rows,
        "branch_city_stats": city_rows,
        "branch_province_stats": prov_rows,
        "offline_records": merged_offline,
    }

    metrics: List[Dict[str, Any]] = [
        {"label": "对比品牌数", "value": f"{len(comp_rows)} 个", "hint": "本次横向对标品牌数量"},
    ]
    for cr in comp_rows[:4]:
        metrics.append({
            "label": f"{cr['品牌名称']} " + ("分组样本数" if store_regions else "门店数"),
            "value": f"{int(cr['样本门店数'] if store_regions else cr['线下检索门店数']):,}",
            "hint": f"样本均价 {cr['平均人均消费']}｜{cr['覆盖城市数']}",
        })

    data_hygiene = summarize_hygiene(hy_audits)
    report = attach_pagination(
        _assemble(subject, core, metrics, dry_run=False, tool_errors=_failed_tools(tool_errors)),
        paginated_map,
    )
    if store_regions:
        _disclose_store_regions(report, store_regions, store_region_match)
        sections[1]["columns"].extend([("查询地区条件", "查询地区条件"), ("地址匹配验证", "地址匹配验证"),
                                       ("品牌匹配验证", "品牌匹配验证")])
    fp_model = build_store_footprint_model(report, dry_run=False)
    report["core_analysis"]["store_footprint"] = fp_model
    report["core_analysis"]["store_forensics"] = build_store_forensics(
        fp_model,
        probe_result=None,
        extended_enabled=False,
        deep_probe_enabled=False,
        dry_run=False,
    )
    report.setdefault("data_source", {})["data_hygiene"] = data_hygiene
    report["data_source"]["enabled_modules"] = {
        "deep_probe_enabled": False,
        "extended_enabled": False,
        "brand_compare_enabled": True,
        "with_contact": bool(filters.get("with_contact")),
    }
    return synthesize_store_conclusions(report)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main() -> None:
    parser = argparse.ArgumentParser(description="Compose a store big-data report via the store MCP. Modes: enterprise, brands, search, market (--mode market), supply_chain (--mode supply_chain).")
    parser.add_argument("--mode", choices=["auto", "enterprise", "brands", "search", "market", "supply_chain"], default="auto", help="业务分析场景模式：auto（默认自动判定）/ enterprise / brands / search / market（城市价格带与商圈格局）/ supply_chain（连锁餐饮供应链与食安合规审计）")
    parser.add_argument("--enterprise", default=None, help="企业全称或关键词（关键词将自动模糊补全）；用于 enterprise 或 supply_chain 模式")
    parser.add_argument("--keyword-type", default="name", help="主体类型：name/nameId/regNumber/socialCreditCode")
    parser.add_argument("--brands", default=None, help="多品牌横向对比（逗号或分号分隔，例如 \"瑞幸咖啡,库迪咖啡\"）")
    parser.add_argument("--store-name", "--keyword", dest="store_name", default=None, help="店铺名称或业态关键词（检索/market 模式）")
    parser.add_argument("--brand", default=None, help="经营品牌（检索模式，多选用英文分号分隔）")
    parser.add_argument("--category", default=None, help="店铺分类或品类关键词（格式如 美食,咖啡厅 或 咖啡）")
    parser.add_argument("--address", "--region", "--city", dest="address", default=None, help="城市/地区过滤，如 上海市 或 广东省,广州市")
    parser.add_argument("--address-value", default=None, help="店铺地址关键词（检索模式）")
    parser.add_argument("--with-contact", action="store_true", help="仅筛选具备联系方式（手机/固话）的线下门店，用于本地商机线索导出")
    parser.add_argument("--page-size", type=int, default=50, help="分页大小（最多 50，默认 50）")
    parser.add_argument("--max-pages", type=int, default=6, help="线下门店明细分页采集上限（默认 6 页）")
    parser.add_argument("--store-regions", default="off",
                        help="按多个地区查询门店样本，如 广东省,广州市;上海市。默认关闭")
    parser.add_argument("--store-region-match", choices=("name", "brand"), default="name",
                        help="分组采样使用门店名称关键词或品牌字段，默认使用名称")
    parser.add_argument("--top-suppliers", type=int, default=6, help="supply_chain 模式下抽检头部供应商处罚及司法记录核查数量（默认 6）")
    parser.add_argument("--dry-run", action="store_true", help="不调用真实数据服务，使用样例数据组装报告骨架")
    parser.add_argument("--output", help="输出 JSON 路径；省略则打印到 stdout")
    parser.add_argument("--report-output", help="同时输出 HTML 报告（.html）与 Markdown 报告（.md）")
    parser.add_argument("--pdf-output", help="额外输出 PDF 报告（.pdf）；需要 Playwright + Chromium")
    parser.add_argument("--basic-only", action="store_true", help="仅调用基础门店工具，不探测餐饮供应商扩展接口，交付物彻底隐藏供应链板块")
    parser.add_argument("--probe-top", type=int, default=10, help="品牌母体及区域运营子公司合规穿透上限（默认 10）")
    parser.add_argument("--no-deep-probe", action="store_true", help="关闭品牌母体分支结构与食安/涉诉风险穿透，交付物隐藏对应板块")
    parser.add_argument("--no-deliverables", action="store_true", help="跳过生成门店扩张 Excel 与离线地图 HTML")
    args = parser.parse_args()

    brand_list = [b.strip() for b in _re.split(r"[,，;；]+", args.brands or "") if b.strip()] if args.brands else []
    search_mode = any([args.store_name, args.brand, args.category, args.address, args.address_value])
    if args.max_pages < 1:
        raise SystemExit("--max-pages 必须为正整数")

    req_mode = args.mode
    if req_mode == "market":
        mode = "market"
        city_val = args.address or "上海市"
        cat_raw = args.category or ""
        if args.store_name:
            kw_val = args.store_name
            cat_val = cat_raw
        elif cat_raw and "," not in cat_raw and ";" not in cat_raw:
            kw_val = cat_raw
            cat_val = ""
        else:
            kw_val = ""
            cat_val = cat_raw
        if not kw_val and not cat_val:
            parser.error("--mode market 需要提供 --store-name/--keyword 或 --category（如 --city 上海市 --category 咖啡）")
        raw = f"{city_val} {kw_val or cat_val}".strip()
    elif req_mode == "supply_chain":
        mode = "supply_chain"
        if not args.enterprise:
            parser.error("--mode supply_chain 需要提供 --enterprise（品牌主体企业全称）")
        raw = args.enterprise
    else:
        if not args.enterprise and not brand_list and not search_mode:
            parser.error("必须提供 --enterprise（企业模式）、--brands（多品牌对比）、--mode market/supply_chain 或 --store-name/--brand/--category/--region 之一")
        if req_mode == "brands" or brand_list:
            mode = "brand_compare"
            raw = " vs ".join(brand_list)
        elif req_mode == "enterprise" or args.enterprise:
            mode = "enterprise"
            raw = args.enterprise or ""
        else:
            mode = "search"
            raw = args.store_name or args.brand or args.category or args.address or ""

    filters = {
        "store_name": args.store_name,
        "brand": args.brand,
        "brands": brand_list,
        "category": args.category,
        "address": args.address,
        "address_value": args.address_value,
        "with_contact": bool(args.with_contact),
        "enterprise": args.enterprise,
    }

    ext_on = not args.basic_only
    deep_on = not args.no_deep_probe
    try:
        store_regions = parse_store_regions(args.store_regions)
    except ValueError as exc:
        parser.error(str(exc))
    if store_regions and (mode not in {"enterprise", "brand_compare"} or args.address or args.max_pages < len(store_regions)):
        parser.error("门店分组需要企业或多品牌场景、不另设单一地区，并为每组至少预留一页")

    if mode == "market":
        from store_scenarios import build_market_dry_run_payload, collect_market_scenario_payload
        if args.dry_run:
            payload = build_market_dry_run_payload(city=city_val, keyword=kw_val, category=cat_val)
        else:
            @paid_call_scope
            def _run_market() -> Dict[str, Any]:
                return collect_market_scenario_payload(
                    safe_call=_safe_call,
                    first_list=_first_list,
                    safe_total=_safe_total,
                    is_api_error=_is_api_error,
                    city=city_val,
                    keyword=kw_val,
                    category=cat_val,
                    page_size=args.page_size,
                    max_pages=args.max_pages,
                )
            payload = _run_market()
    elif mode == "supply_chain":
        from store_scenarios import build_supply_chain_dry_run_payload, collect_supply_chain_scenario_payload
        if args.dry_run:
            payload = build_supply_chain_dry_run_payload(enterprise=args.enterprise)
        else:
            @paid_call_scope
            def _run_supply() -> Dict[str, Any]:
                return collect_supply_chain_scenario_payload(
                    safe_call=_safe_call,
                    resolve_enterprise_fn=resolve_enterprise_name,
                    is_api_error=_is_api_error,
                    enterprise_raw=args.enterprise,
                    keyword_type=args.keyword_type,
                    top_suppliers=max(1, int(args.top_suppliers)),
                )
            payload = _run_supply()
    elif args.dry_run:
        payload = build_dry_run_payload(
            mode,
            raw,
            args.keyword_type,
            filters,
            include_extended=ext_on,
            deep_probe=deep_on,
        )
    elif mode == "brand_compare":
        payload = build_payload_brands(
            brand_list,
            filters,
            max(args.page_size, 50),
            args.max_pages,
            deep_probe=deep_on,
            store_regions=store_regions,
            store_region_match=args.store_region_match,
        )
    elif mode == "enterprise":
        payload = build_payload_enterprise(
            args.enterprise,
            args.keyword_type,
            args.page_size,
            max_pages=args.max_pages,
            include_extended=ext_on,
            deep_probe=deep_on,
            probe_top=max(0, int(args.probe_top)),
            store_regions=store_regions,
            store_region_match=args.store_region_match,
        )
    else:
        payload = build_payload_search(
            filters,
            args.page_size,
            args.max_pages,
            deep_probe=deep_on,
            probe_top=max(0, int(args.probe_top)),
        )

    payload = prepare_draft(payload)

    if not args.no_deliverables:
        deliv_dir = None
        if args.report_output:
            deliv_dir = pathlib.Path(args.report_output).expanduser().parent
        elif args.output:
            deliv_dir = pathlib.Path(args.output).expanduser().parent
        if deliv_dir is not None:
            generate_deliverables(payload, deliv_dir)

    if args.output:
        out = pathlib.Path(args.output).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json_dumps(payload, pretty=True), encoding="utf-8")
        print_json({"ok": True, "json": str(out), "dry_run": args.dry_run, "mode": mode, "deliverables": payload.get("deliverables", [])})
    else:
        print_json(payload)

    if args.report_output:
        base_out = pathlib.Path(args.report_output).expanduser()
        base_out.parent.mkdir(parents=True, exist_ok=True)
        html_path = base_out.with_suffix(".html") if base_out.suffix.lower() not in (".html", ".htm") else base_out
        md_path = html_path.with_suffix(".md")
        pass  # V2: flagship HTML emitted by build_deliverables.py
        pass  # V2: IM brief emitted by build_deliverables.py
        if args.pdf_output:
            pdf_path = pathlib.Path(args.pdf_output).expanduser()
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            html_to_pdf(render_html(payload), str(pdf_path))
        print_json({"ok": True, "html": str(html_path), "markdown": str(md_path), "pdf": str(pdf_path) if args.pdf_output else None, "dry_run": args.dry_run, "mode": mode})


if __name__ == "__main__":
    main()
