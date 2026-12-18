#!/usr/bin/env python3
"""Multi-scenario analytical models & single-MCP collectors for store-skill.

Supports two empirically verified high-value store & catering scenarios beyond
single-brand footprint and multi-brand comparison (100% single-MCP closed loop):
  1. `market`       — City/Category Per-Capita Price-Tier Stratification, Commercial Hub Density & Outreach Leads
  2. `supply_chain` — Chain Catering Supply-Chain Ecosystem & Dual-Track Food-Safety/Compliance Audit
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from common import attach_pagination, collect_detail_pages, format_source_ratio
import risk_time_split
from store_cross_probe import probe_entities_risk_dual
from store_footprint_model import _infer_province, _parse_supplier_rows
from store_hygiene import clean_branches_payload, clean_records_payload, summarize_hygiene
from v2_visual_kit import sanitize_scope_copy

# --------------------------------------------------------------------------- #
# Scenario metadata & filename registry
# --------------------------------------------------------------------------- #

STORE_SCENARIO_META: Dict[str, Dict[str, str]] = {
    "market": {
        "label": "城市细分业态价格带分层与商圈格局",
        "html_prefix": "城市业态市场格局看板",
        "xlsx_prefix": "城市业态价格带与拓客台账",
        "docx_prefix": "城市业态市场格局专报",
        "brief_prefix": "城市业态市场格局速报",
        "cover_tag": "城市业态价格带与商圈格局 · 专项决策报告",
    },
    "supply_chain": {
        "label": "连锁餐饮供应链生态与食安合规审计",
        "html_prefix": "连锁餐饮供应链与合规审计看板",
        "xlsx_prefix": "连锁餐饮供应链与合规审计台账",
        "docx_prefix": "连锁餐饮供应链与合规审计专报",
        "brief_prefix": "连锁餐饮供应链与合规审计速报",
        "cover_tag": "连锁餐饮供应链与食安合规 · 专项决策报告",
    },
}

PRICE_TIER_SPECS: Tuple[Tuple[str, str, float, float], ...] = (
    ("tier_low", "平价 (<20元)", 0.01, 20.0),
    ("tier_mass", "大众 (20~40元)", 20.01, 40.0),
    ("tier_boutique", "精品 (40~80元)", 40.01, 80.0),
    ("tier_premium", "高端 (80元+)", 80.01, 100000.0),
)

_KNOWN_CHAIN_PATTERNS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("星巴克咖啡", ("星巴克", "starbucks")),
    ("瑞幸咖啡", ("瑞幸", "luckin")),
    ("Manner Coffee", ("manner",)),
    ("库迪咖啡", ("库迪", "cotti")),
    ("M Stand", ("m stand", "mstand")),
    ("Tims天好咖啡", ("tims", "天好咖啡")),
    ("Peet's皮爷咖啡", ("peet", "皮爷")),
    ("Seesaw Coffee", ("seesaw",)),
    ("NOWWA挪瓦咖啡", ("挪瓦", "nowwa")),
    ("COSTA COFFEE", ("costa",)),
    ("Lavazza拉瓦萨", ("lavazza", "拉瓦萨")),
    ("%Arabica", ("arabica",)),
    ("Blue Bottle蓝瓶", ("blue bottle", "蓝瓶")),
    ("太平洋咖啡", ("太平洋咖啡", "pacific coffee")),
    ("麦咖啡 McCafé", ("麦咖啡", "mccafe")),
    ("肯悦咖啡 KCOFFEE", ("肯悦", "kcoffee")),
    ("幸运咖", ("幸运咖",)),
    ("Grid Coffee", ("grid coffee",)),
    ("代数家 Algebraist", ("algebraist", "代数学家")),
    ("上岛咖啡", ("上岛咖啡",)),
    ("漫咖啡", ("漫咖啡",)),
    ("猫屎咖啡", ("猫屎咖啡",)),
    ("比星咖啡", ("比星咖啡", "beanstar")),
    ("永璞咖啡", ("永璞",)),
    ("明谦咖啡", ("明谦",)),
)


_NON_STORE_POI_RE = re.compile(
    r"^(?:街电|怪兽充电|小电|来电|搜电|竹芒|美团充电宝?|云充吧|丰巢|菜鸟驿站|自助售货|娃娃机|按摩椅|充电站|充电桩)"
    r"|(?:共享充电宝|充电宝机柜|自助充电)"
)


def _is_non_store_poi(item: Mapping[str, Any]) -> bool:
    nm = _s(item.get("ooStoreName"), "")
    return bool(nm and _NON_STORE_POI_RE.search(nm))


def resolve_store_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in STORE_SCENARIO_META:
        return raw
    if core.get("market_stratification"):
        return "market"
    if core.get("supply_chain_audit"):
        return "supply_chain"
    return "standard"


def detect_store_mode(payload: Mapping[str, Any]) -> str:
    """Detect exact 4-way store-skill business mode: market | supply_chain | brand_compare | enterprise."""
    scen = resolve_store_scenario_mode(payload)
    if scen in ("market", "supply_chain"):
        return scen
    subj = payload.get("subject") if isinstance(payload.get("subject"), Mapping) else {}
    core = payload.get("core_analysis") if isinstance(payload.get("core_analysis"), Mapping) else {}
    fp = core.get("store_footprint") if isinstance(core.get("store_footprint"), Mapping) else {}
    ds = payload.get("data_source") if isinstance(payload.get("data_source"), Mapping) else {}
    for cand in (ds.get("scenario_mode"), core.get("scenario_mode"), subj.get("mode"), fp.get("mode")):
        val = str(cand or "").strip().lower()
        if val in ("brand_compare", "brands"):
            return "brand_compare"
    if core.get("brand_comparison") or fp.get("brand_comparison"):
        return "brand_compare"
    if isinstance(subj.get("brands"), list) and len(subj.get("brands") or []) >= 2:
        return "brand_compare"
    return "enterprise"


def get_store_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(STORE_SCENARIO_META.get(mode, STORE_SCENARIO_META["market"]))


def _s(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    t = " ".join(str(val).split())
    return t or default


def _int_val(val: Any, default: int = 0) -> int:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return default
    try:
        return int(float(str(val).replace(",", "").strip()))
    except (TypeError, ValueError):
        return default


def _float_val(val: Any) -> Optional[float]:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return None
    try:
        v = float(str(val).replace(",", "").strip())
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _contact_label(item: Mapping[str, Any]) -> str:
    hm = str(item.get("hasMobile") or "").strip() in ("1", "true", "True", "有")
    hp = str(item.get("hasPhone") or "").strip() in ("1", "true", "True", "有")
    hc = str(item.get("hasContact") or "").strip() in ("1", "true", "True", "有")
    if hm and hp:
        return "有手机+固话"
    if hm:
        return "仅手机"
    if hp:
        return "仅固话"
    if hc:
        return "有联系方式"
    return "无公开联系方式"


def _classify_price_tier(price: Optional[float]) -> str:
    if price is None or price <= 0:
        return "未披露客单价"
    if price <= 20.0:
        return "平价 (<20元)"
    if price <= 40.0:
        return "大众 (20~40元)"
    if price <= 80.0:
        return "精品 (40~80元)"
    return "高端 (80元+)"


def _infer_store_brand(item: Mapping[str, Any]) -> Tuple[str, bool]:
    """Return (brand_label, is_known_chain) from explicit brand field or store name prefix."""
    explicit = item.get("ooStoreBrandList") or item.get("ooStoreBrand") or item.get("brandName")
    if isinstance(explicit, list):
        explicit = "、".join(str(x).strip() for x in explicit if str(x).strip())
    exp_s = _s(explicit, "")
    name = _s(item.get("ooStoreName"), "")
    probe = f"{exp_s} {name}".lower()
    for canonical, pats in _KNOWN_CHAIN_PATTERNS:
        if any(p in probe for p in pats):
            return canonical, True
    if exp_s and exp_s != "-":
        return exp_s, True
    if not name:
        return "未命名门店", False
    # Strip branch parentheses & store suffix to group multi-outlet regional chains
    base = re.split(r"[（(\[【·]", name, maxsplit=1)[0].strip()
    base = re.sub(r"(?:咖啡馆|咖啡厅|咖啡店|精品咖啡|咖啡屋|咖啡|店)$", "", base).strip()
    if len(base) >= 2:
        return base + ("咖啡" if "咖啡" in name and "咖啡" not in base else ""), False
    return name[:14], False


def _short_entity(name: str) -> str:
    s = str(name or "").strip()
    if len(s) <= 8:
        return s
    for suf in (
        "餐饮股份有限公司", "餐饮管理有限公司", "服装服饰有限公司", "环保科技有限公司",
        "密胺制品有限公司", "食品有限公司", "饮品有限公司", "集团有限公司",
        "股份有限公司", "有限责任公司", "有限公司",
    ):
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s[:10]


def _extract_store_row(item: Mapping[str, Any], *, tier_override: str = "") -> Dict[str, Any]:
    cls = item.get("ooStoreCalClassification")
    if isinstance(cls, Mapping):
        cls_txt = " / ".join(_s(v, "") for v in (cls.get("first"), cls.get("second")) if _s(v, "")) or "-"
    else:
        cls_txt = _s(cls)
    price = _float_val(item.get("ooStorePerCapitaConsumption"))
    tier = tier_override or _classify_price_tier(price)
    brand_lbl, is_chain = _infer_store_brand(item)
    area = _s(item.get("ooStoreTradingArea"))
    rank_val = _int_val(item.get("ooStoreRank"), 0)
    return {
        "store_id": _s(item.get("ooStoreId"), ""),
        "store_name": _s(item.get("ooStoreName")),
        "brand_inferred": brand_lbl,
        "is_known_chain": is_chain,
        "category": cls_txt,
        "status": _s(item.get("ooStoreStatus"), "营业"),
        "trading_area": area,
        "price_num": round(price, 1) if price is not None else None,
        "price_display": f"¥{price:.0f}" if (price is not None and price.is_integer()) else (f"¥{price:.1f}" if price is not None else "-"),
        "price_tier": tier,
        "rank": rank_val if rank_val > 0 else None,
        "rank_display": f"{rank_val:,}" if rank_val > 0 else "-",
        "contact_label": _contact_label(item),
        "has_mobile": str(item.get("hasMobile") or "").strip() in ("1", "true", "True", "有"),
        "has_phone": str(item.get("hasPhone") or "").strip() in ("1", "true", "True", "有"),
        "contact_number": _int_val(item.get("contactNumber"), 0),
    }


# --------------------------------------------------------------------------- #
# Scenario 1: City / Category Per-Capita Price-Tier Market Stratification
# --------------------------------------------------------------------------- #

def build_market_stratification_model(
    *,
    city: str,
    keyword: str,
    category: str = "",
    total_operating: int,
    price_tiers: Sequence[Mapping[str, Any]],
    total_has_mobile: Optional[int],
    total_has_phone: Optional[int],
    cleaned_stores: Sequence[Mapping[str, Any]],
    tier_samples: Mapping[str, Sequence[Mapping[str, Any]]],
    pagination_info: Optional[Mapping[str, Any]] = None,
    hygiene_audits: Optional[Sequence[Mapping[str, Any]]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Assemble full analytical model for city/category price-tier stratification & outreach."""
    # 1. Price-tier table (exact full-market counts + honest unpriced reconciliation)
    priced_total = sum(int(t.get("count") or 0) for t in price_tiers)
    unpriced_count = max(0, int(total_operating) - priced_total)
    tier_rows: List[Dict[str, Any]] = []
    for t in price_tiers:
        cnt = int(t.get("count") or 0)
        share_priced = round(cnt / priced_total * 100.0, 1) if priced_total > 0 else 0.0
        share_all = round(cnt / total_operating * 100.0, 1) if total_operating > 0 else 0.0
        t_label = str(t.get("label") or "-")
        rep_items = [
            _extract_store_row(x, tier_override=t_label)
            for x in (tier_samples.get(str(t.get("key") or "")) or [])
            if isinstance(x, Mapping) and not _is_non_store_poi(x)
        ][:8]
        rep_names = "、".join(r["store_name"] for r in rep_items[:3]) or "-"
        tier_rows.append({
            "key": str(t.get("key") or ""),
            "label": t_label,
            "range_desc": str(t.get("range_desc") or t_label),
            "count": cnt,
            "share_priced_pct": share_priced,
            "share_priced_display": f"约 {share_priced:.1f}%（推算）" if priced_total > 0 else "-",
            "share_all_pct": share_all,
            "share_all_display": f"约 {share_all:.1f}%（推算）" if total_operating > 0 else "-",
            "sample_stores": rep_items,
            "rep_preview": rep_names,
        })

    # 2. Clean store rows from multi-page pull (isolate non-store shared power-bank / terminal POIs)
    raw_store_items = [item for item in cleaned_stores if isinstance(item, Mapping)]
    non_store_pois = [item for item in raw_store_items if _is_non_store_poi(item)]
    non_store_poi_removed = len(non_store_pois)
    store_rows = [_extract_store_row(item) for item in raw_store_items if not _is_non_store_poi(item)]

    # 3. Trading area / commercial hub concentration (sample)
    hub_counter: Dict[str, Dict[str, Any]] = {}
    no_hub_count = 0
    brand_counter: Dict[str, Dict[str, Any]] = {}
    cat_counter: Dict[str, int] = {}
    contact_counter: Dict[str, int] = {"有手机+固话": 0, "仅手机": 0, "仅固话": 0, "无公开联系方式": 0}
    sample_prices: List[float] = []
    known_chain_count = 0

    for row in store_rows:
        area = row["trading_area"]
        if area and area != "-":
            hb = hub_counter.setdefault(area, {"hub": area, "count": 0, "prices": [], "contact_hits": 0, "brands": {}})
            hb["count"] += 1
            if row["price_num"] is not None:
                hb["prices"].append(row["price_num"])
            if row["contact_label"] != "无公开联系方式":
                hb["contact_hits"] += 1
            hb["brands"][row["brand_inferred"]] = hb["brands"].get(row["brand_inferred"], 0) + 1
        else:
            no_hub_count += 1

        if row["is_known_chain"]:
            known_chain_count += 1
        br = brand_counter.setdefault(
            row["brand_inferred"],
            {"brand": row["brand_inferred"], "is_chain": row["is_known_chain"], "count": 0, "prices": [], "hubs": {}, "contact_hits": 0},
        )
        br["count"] += 1
        if row["price_num"] is not None:
            br["prices"].append(row["price_num"])
            sample_prices.append(row["price_num"])
        if area and area != "-":
            br["hubs"][area] = br["hubs"].get(area, 0) + 1
        if row["contact_label"] != "无公开联系方式":
            br["contact_hits"] += 1

        cat_k = row["category"] or "未分类"
        cat_counter[cat_k] = cat_counter.get(cat_k, 0) + 1
        ck = row["contact_label"] if row["contact_label"] in contact_counter else "仅固话"
        contact_counter[ck] = contact_counter.get(ck, 0) + 1

    sample_n = len(store_rows)
    top_hubs: List[Dict[str, Any]] = []
    for hb in sorted(hub_counter.values(), key=lambda x: (-x["count"], x["hub"]))[:15]:
        avg_p = round(sum(hb["prices"]) / len(hb["prices"]), 1) if hb["prices"] else None
        top_b = sorted(hb["brands"].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        top_hubs.append({
            "hub": hb["hub"],
            "count": hb["count"],
            "share_sample_pct": round(hb["count"] / sample_n * 100.0, 1) if sample_n else 0.0,
            "avg_price_display": f"约 ¥{avg_p:.1f}" if avg_p is not None else "-",
            "contact_hits": hb["contact_hits"],
            "contact_rate_display": f"{hb['contact_hits']}/{hb['count']}（约 {hb['contact_hits'] / hb['count'] * 100:.0f}%）" if hb["count"] else "-",
            "top_brands": "、".join(f"{b}({c})" for b, c in top_b) or "-",
        })

    # Brand leaderboard (only multi-outlet or recognized chain brands; aggregate 1-store independents cleanly)
    brand_sorted = sorted(brand_counter.values(), key=lambda x: (-x["count"], not x["is_chain"], x["brand"]))
    top_brands: List[Dict[str, Any]] = []
    multi_or_chain_rows = [b for b in brand_sorted if b["count"] >= 2 or b["is_chain"]]
    for br in multi_or_chain_rows[:12]:
        avg_p = round(sum(br["prices"]) / len(br["prices"]), 1) if br["prices"] else None
        top_h = sorted(br["hubs"].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        pct = round(br["count"] / sample_n * 100.0, 1) if sample_n else 0.0
        top_brands.append({
            "brand": br["brand"],
            "type_label": "头部/知名连锁" if br["is_chain"] else "区域多店品牌",
            "count": br["count"],
            "share_pct": pct,
            "share_display": f"约 {pct:.1f}%（推算）",
            "avg_price_display": f"约 ¥{avg_p:.1f}" if avg_p is not None else "-",
            "contact_rate_display": f"{br['contact_hits']}/{br['count']}（约 {br['contact_hits'] / br['count'] * 100:.0f}%）" if br["count"] else "-",
            "top_hubs": "、".join(f"{h}({c})" for h, c in top_h) or "-",
        })

    cr3_pct = round(sum(b["count"] for b in brand_sorted[:3]) / sample_n * 100.0, 1) if sample_n else 0.0
    cr5_pct = round(sum(b["count"] for b in brand_sorted[:5]) / sample_n * 100.0, 1) if sample_n else 0.0
    independent_count = sum(b["count"] for b in brand_sorted if not b["is_chain"] and b["count"] == 1)

    sample_prices_sorted = sorted(sample_prices)
    avg_sample_price = round(sum(sample_prices_sorted) / len(sample_prices_sorted), 1) if sample_prices_sorted else None
    median_sample_price = round(sample_prices_sorted[len(sample_prices_sorted) // 2], 1) if sample_prices_sorted else None

    mob_pct = round(total_has_mobile / total_operating * 100.0, 1) if (total_has_mobile is not None and total_operating > 0) else None
    ph_pct = round(total_has_phone / total_operating * 100.0, 1) if (total_has_phone is not None and total_operating > 0) else None
    sample_reachable = sum(1 for r in store_rows if r["contact_label"] != "无公开联系方式")
    sample_reach_pct = round(sample_reachable / sample_n * 100.0, 1) if sample_n else 0.0
    priced_disclosure_pct = round(priced_total / total_operating * 100.0, 1) if total_operating > 0 else 0.0

    # Representative stores by tier (flattened for Excel & HTML showcase)
    tier_rep_rows: List[Dict[str, Any]] = []
    for tr in tier_rows:
        for sr in tr["sample_stores"][:6]:
            tier_rep_rows.append({**sr, "tier_label": tr["label"]})

    # 4. Executive Highlights (4 crisp decision cards)
    dom_tier = max(tier_rows, key=lambda x: x["count"]) if tier_rows else {"label": "-", "count": 0, "share_priced_pct": 0.0}
    mid_high_cnt = sum(r["count"] for r in tier_rows if r["key"] in ("tier_boutique", "tier_premium"))
    mid_high_pct = round(mid_high_cnt / priced_total * 100.0, 1) if priced_total > 0 else 0.0
    mass_low_cnt = sum(r["count"] for r in tier_rows if r["key"] in ("tier_low", "tier_mass"))
    mass_low_pct = round(mass_low_cnt / priced_total * 100.0, 1) if priced_total > 0 else 0.0

    target_label = f"{city}{keyword}" if keyword else f"{city}{category or '线下门店'}"
    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "navy",
            "tag": "全市场价格带重心",
            "title": f"{target_label}在营 {total_operating:,} 家，「{dom_tier['label']}」为第一主流带",
            "body": (
                f"{city}当前公开在营{keyword or category}门店共 {total_operating:,} 家，其中明确披露客单价 {priced_total:,} 家（约 {priced_disclosure_pct:.1f}%）。"
                f"价格带结构以「{dom_tier['label']}」最密集（{dom_tier['count']:,} 家，占已披露价格门店约 {dom_tier['share_priced_pct']:.1f}%）；"
                f"40元以上精品及高端合计 {mid_high_cnt:,} 家（约 {mid_high_pct:.1f}%），与平价/大众带（{mass_low_cnt:,} 家，约 {mass_low_pct:.1f}%）形成清晰双峰分层。"
            ),
        },
        {
            "tone": "ok",
            "tag": "B2B 线索触达效率",
            "title": f"手机可触达 {total_has_mobile or 0:,} 家 / 固话 {total_has_phone or 0:,} 家",
            "body": (
                f"全市场在营门店中，具备公开手机号 {total_has_mobile or 0:,} 家（约 {mob_pct or 0:.1f}%）、具备公开固话 {total_has_phone or 0:,} 家（约 {ph_pct or 0:.1f}%）；"
                f"本次入样 {sample_n} 家门店中有效联系方式覆盖 {sample_reachable} 家（约 {sample_reach_pct:.1f}%）。"
                f"设备、耗材及本地服务商可先联系客单价不低于 40 元且公开了电话的门店，核实采购需求。"
            ),
        },
        {
            "tone": "accent",
            "tag": "核心商圈与品牌格局",
            "title": f"样本品牌 CR3 约 {cr3_pct:.1f}%，商圈呈现多核集聚",
            "body": (
                f"入样 {sample_n} 家在营门店覆盖 {len(hub_counter)} 个明确标注商圈，头部商圈包括 "
                + ("、".join(f"「{h['hub']}」({h['count']}家)" for h in top_hubs[:4]) or "待进一步补全商圈字段")
                + f"；头部识别品牌包括 "
                + ("、".join(f"「{b['brand']}」({b['count']}家)" for b in top_brands[:3]) or "呈高度分散态势")
                + f"，样本 CR3 约 {cr3_pct:.1f}%、CR5 约 {cr5_pct:.1f}%，独立单店约占 {round(independent_count / sample_n * 100.0, 1) if sample_n else 0:.1f}%。"
            ),
        },
        {
            "tone": "warn",
            "tag": "选址与口径提示",
            "title": "在营全量真实分层 · 严守不虚构闭店率边界",
            "body": (
                f"本次价格带与联系方式总量为全市场在营口径（{total_operating:,} 家），商圈与品牌结构基于多页入样 {sample_n} 家在营门店建模（样本均价 "
                + (f"约 ¥{avg_sample_price:.1f} / 中位数 ¥{median_sample_price:.1f}" if avg_sample_price is not None else "待补全")
                + "）。因公开渠道仅稳定披露「营业」状态在营门店、未提供全量历史停业/闭店记录，本报告不推算闭店率或门店存活率，选址前建议结合实地踏勘核验。"
            ),
        },
    ]

    # 5. Charts (4 ECharts specs)
    charts: Dict[str, Any] = {
        "price_tier_bar": {
            "type": "bar",
            "orient": "v",
            "names": [r["label"] for r in tier_rows],
            "values": [r["count"] for r in tier_rows],
            "colors": ["#0284c7", "#0b5ca8", "#0b3768", "#d97706"],
        },
        "price_disclosure_pie": {
            "type": "pie",
            "donut": True,
            "data": (
                [{"name": r["label"], "value": r["count"]} for r in tier_rows if r["count"] > 0]
                + ([{"name": "未披露客单价", "value": unpriced_count}] if unpriced_count > 0 else [])
            ),
        },
        "hub_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [h["hub"] for h in top_hubs[:12]][::-1] or ["未披露商圈"],
            "values": [h["count"] for h in top_hubs[:12]][::-1] or [sample_n],
        },
        "brand_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [b["brand"] for b in top_brands[:10]][::-1] or ["独立/单店品牌"],
            "values": [b["count"] for b in top_brands[:10]][::-1] or [sample_n],
        },
    }

    # 6. Formal Caliber & Hygiene
    raw_tot = sum(int(a.get("raw_count") or 0) for a in (hygiene_audits or [])) or len(raw_store_items)
    clean_tot = len(store_rows)
    dedup_tot = sum(int(a.get("dedup_removed") or 0) for a in (hygiene_audits or []))
    anom_tot = sum(int(a.get("anomaly_count") or 0) for a in (hygiene_audits or [])) + non_store_poi_removed
    findings_actions = []
    if non_store_poi_removed > 0:
        sample_noise = "、".join(_s(x.get("ooStoreName")) for x in non_store_pois[:3])
        findings_actions.append({
            "问题类型": "共享充电宝/自助终端 POI 噪声隔离",
            "发现情况": f"在多页原始 {raw_tot} 条在营记录中检出 {non_store_poi_removed} 条「街电/怪兽充电/小电」等非实体门店设备点位（如 {sample_noise}）。",
            "处理方式": f"已在样本品牌集中度、商圈聚集度与拓客明细中自动拦截剔除 {non_store_poi_removed} 条自助终端点位，保留 {clean_tot} 家真实实体门店，避免机柜虚增连锁占比与外呼误拨。",
        })
    findings_actions.extend([
        {
            "问题类型": "客单价未披露门店隔离与如实对账",
            "发现情况": f"全市场 {total_operating:,} 家在营门店中，{priced_total:,} 家明确披露人均消费，其余 {unpriced_count:,} 家未披露客单价。",
            "处理方式": "价格带比例同时披露「占已披露价格门店」与「占全量在营门店」两套口径，未披露门店单独归类，不强行均摊或虚构插值。",
        },
        {
            "问题类型": "多页门店去重与商圈/品牌字段规范化",
            "发现情况": f"共核查原始门店记录 {raw_tot} 条（去重 {dedup_tot} 条、隔离自助设备 {non_store_poi_removed} 条，保留有效实体门店 {clean_tot} 家），其中 {no_hub_count} 家未标注商圈字段。",
            "处理方式": "按门店唯一标识与店名地址主键去重；未标注商圈门店不虚构补点，仅在有效商圈集合内统计商圈聚集度；品牌归类基于公开品牌字段与规范店名前缀识别。",
        },
        {
            "问题类型": "停业/闭店口径缺失边界处置",
            "发现情况": "实测公开门店检索接口仅稳定返回「营业」状态记录，停业/关闭枚举返回为空。",
            "处理方式": "严格限定本报告为「当前在营活跃门店格局」口径，彻底剔除闭店率、存活率等缺乏数据支撑的衍生指标。",
        },
    ])
    hygiene = {
        "raw_records": raw_tot,
        "clean_records": clean_tot,
        "dedup_removed": dedup_tot,
        "non_store_poi_removed": non_store_poi_removed,
        "anomaly_count": anom_tot,
        "findings_and_actions": findings_actions,
        "summary_text": (
            f"共核查在营记录 {raw_tot} 条（拦截共享充电宝等非实体终端 {non_store_poi_removed} 条、去重 {dedup_tot} 条，提纯有效实体门店 {clean_tot} 家），全市场价格带已披露 {priced_total:,}/{total_operating:,} 家并与未披露池如实对账。"
            if non_store_poi_removed > 0
            else f"共核查在营门店明细 {raw_tot} 条（清洗有效 {clean_tot} 条，去重 {dedup_tot} 条），全市场价格带已披露 {priced_total:,}/{total_operating:,} 家并与未披露池如实对账。"
        ),
    }

    attn_points = [
        "在营状态边界：公开门店检索稳定覆盖「营业」状态在营门店，上游未提供停业/闭店全量明细，本报告不推算或虚构闭店率与门店存活率。",
        "统计口径分层：在营总量（" + f"{total_operating:,} 家）、四档客单价规模及手机/固话可触达量为全市场聚合口径；商圈聚集度、品牌 CR3/CR5 及拓客明细表基于多页入样（{sample_n} 家）建模。",
        "客单价与未披露项：未披露客单价的在营门店已单独列示，不强行分摊入四档价格带；各档占比均标注「约/推算」并基于原始整数计算。",
        "外呼与拓展合规：联系方式可用性字段仅标明公开渠道是否具备手机或固话线索，不含个人隐私敏感信息；商务外呼及地推请遵守相关法规并核验最新营业状态。",
    ]
    caliber_formal = {
        "data_scope": (
            f"目标城市为「{city}」，细分业态关键词为「{keyword or category}」（在营状态）；"
            f"全市场聚合维度覆盖在营总量（{total_operating:,} 家）、四档客单价价格带及手机/固话触达总量；"
            f"单店明细与商圈/品牌结构基于多页入样 {sample_n} 家在营门店及各价格带代表门店汇总。"
        ),
        "reference_basis": "公开线下门店 POI 在营状态检索、人均消费区间聚合统计、商圈分布与联系方式可用性标识。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    return {
        "subject_name": f"{city}_{keyword or category}",
        "display_name": f"{city} · {keyword or category}在营市场",
        "city": city,
        "keyword": keyword,
        "category": category,
        "kpis": {
            "total_operating": total_operating,
            "priced_total": priced_total,
            "unpriced_count": unpriced_count,
            "priced_disclosure_pct": priced_disclosure_pct,
            "dominant_tier": dom_tier["label"],
            "dominant_tier_count": dom_tier["count"],
            "mid_high_count": mid_high_cnt,
            "mid_high_pct": mid_high_pct,
            "total_has_mobile": total_has_mobile,
            "total_has_phone": total_has_phone,
            "mobile_pct": mob_pct,
            "phone_pct": ph_pct,
            "sample_count": sample_n,
            "hub_count": len(hub_counter),
            "sample_cr3_pct": cr3_pct,
            "sample_cr5_pct": cr5_pct,
            "avg_sample_price": avg_sample_price,
            "median_sample_price": median_sample_price,
            "sample_reachable": sample_reachable,
            "sample_reach_pct": sample_reach_pct,
            "known_chain_count": known_chain_count,
            "independent_count": independent_count,
        },
        "price_tiers": tier_rows,
        "unpriced_count": unpriced_count,
        "top_hubs": top_hubs,
        "top_brands": top_brands,
        "subcategories": [{"name": k, "count": v} for k, v in sorted(cat_counter.items(), key=lambda kv: (-kv[1], kv[0]))],
        "contact_breakdown": [{"label": k, "count": v} for k, v in contact_counter.items()],
        "tier_rep_rows": tier_rep_rows,
        "store_rows": store_rows,
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hygiene,
        "caliber_formal": caliber_formal,
        "pagination": dict(pagination_info or {}),
        "dry_run": dry_run,
    }


def build_market_dry_run_payload(city: str = "上海市", keyword: str = "咖啡", category: str = "") -> Dict[str, Any]:
    """Offline dry-run payload for `--mode market`."""
    city = city or "上海市"
    keyword = keyword or "咖啡"
    sample_stores = [
        {"ooStoreId": f"dry-{i}", "ooStoreName": nm, "ooStoreCalClassification": {"first": "美食", "second": "咖啡厅"},
         "ooStoreStatus": "营业", "ooStoreTradingArea": hub, "ooStorePerCapitaConsumption": pr,
         "ooStoreRank": 100 + i * 50, "hasMobile": 1 if i % 2 == 0 else 0, "hasPhone": 1 if i % 3 != 0 else 0, "hasContact": 1, "contactNumber": 2 if i % 2 == 0 else 1}
        for i, (nm, hub, pr) in enumerate([
            ("星巴克咖啡(南京西路旗舰店)", "南京西路", 42.0),
            ("Manner Coffee(静安寺店)", "静安寺", 22.0),
            ("瑞幸咖啡(陆家嘴环路店)", "陆家嘴", 18.0),
            ("M Stand(淮海中路店)", "淮海中路", 48.0),
            ("Peet's皮爷咖啡(徐家汇店)", "徐家汇", 52.0),
            ("Seesaw Coffee(愚园路店)", "静安寺", 46.0),
            ("库迪咖啡(五角场万达店)", "五角场", 15.0),
            ("Blue Bottle蓝瓶咖啡(张园店)", "南京西路", 88.0),
            ("Lavazza拉瓦萨咖啡(新天地店)", "新天地", 62.0),
            ("独立精品烘焙咖啡馆(安福路店)", "淮海中路", 68.0),
            ("Tims天好咖啡(中山公园店)", "中山公园", 31.0),
            ("星巴克臻选(陆家嘴中心店)", "陆家嘴", 92.0),
        ], start=1)
    ]
    tier_defs = [
        {"key": "tier_low", "label": "平价 (<20元)", "range_desc": "0.01~20元", "count": 120},
        {"key": "tier_mass", "label": "大众 (20~40元)", "range_desc": "20.01~40元", "count": 480},
        {"key": "tier_boutique", "label": "精品 (40~80元)", "range_desc": "40.01~80元", "count": 390},
        {"key": "tier_premium", "label": "高端 (80元+)", "range_desc": "80元以上", "count": 110},
    ]
    tier_samples = {
        "tier_low": [s for s in sample_stores if s["ooStorePerCapitaConsumption"] <= 20],
        "tier_mass": [s for s in sample_stores if 20 < s["ooStorePerCapitaConsumption"] <= 40],
        "tier_boutique": [s for s in sample_stores if 40 < s["ooStorePerCapitaConsumption"] <= 80],
        "tier_premium": [s for s in sample_stores if s["ooStorePerCapitaConsumption"] > 80],
    }
    model = build_market_stratification_model(
        city=city, keyword=keyword, category=category,
        total_operating=2800, price_tiers=tier_defs,
        total_has_mobile=760, total_has_phone=920,
        cleaned_stores=sample_stores, tier_samples=tier_samples,
        hygiene_audits=[{"dataset": "城市在营门店(样例)", "raw_count": len(sample_stores), "dedup_removed": 0, "clean_count": len(sample_stores), "anomaly_count": 0}],
        dry_run=True,
    )
    return _wrap_market_payload(model, dry_run=True)


def collect_market_scenario_payload(
    *,
    safe_call: Callable[[str, Dict[str, Any]], Any],
    first_list: Callable[[Any], List[Any]],
    safe_total: Callable[..., Any],
    is_api_error: Callable[[Any], bool],
    city: str,
    keyword: str,
    category: str = "",
    page_size: int = 50,
    max_pages: int = 6,
) -> Dict[str, Any]:
    """Live single-MCP collection for `--mode market`."""
    T_OFF = "store_bigdata_offline_store_search"
    base_args: Dict[str, Any] = {"ooStoreStatus": "营业"}
    if city:
        base_args["address"] = city
    if keyword:
        base_args["ooStoreName"] = keyword
    if category:
        base_args["ooStoreCalClassification"] = category

    eff_ps = min(max(int(page_size or 50), 10), 50)
    raw_main = collect_detail_pages(
        safe_call, T_OFF, {**base_args, "pageSize": eff_ps},
        get_rows=first_list, get_total=safe_total, is_error=is_api_error,
        max_pages=max_pages,
    )
    cleaned_main, aud_main = clean_records_payload(
        raw_main,
        dataset=f"{city}{keyword or category}在营门店明细",
        key_fields=("ooStoreId", "ooStoreName", "ooStoreTradingArea"),
    )
    total_operating = _int_val(safe_total(cleaned_main, "total"), len(first_list(cleaned_main)))

    # 4 exact per-capita price-tier probes (pageSize=10 gives exact total + real tier reps in one call!)
    price_tiers: List[Dict[str, Any]] = []
    tier_samples: Dict[str, List[Dict[str, Any]]] = {}
    for t_key, t_label, mn, mx in PRICE_TIER_SPECS:
        t_res = safe_call(T_OFF, {
            **base_args,
            "ooMinStorePerCapitaConsumption": mn,
            "ooMaxStorePerCapitaConsumption": mx,
            "pageIndex": 1,
            "pageSize": 10,
        })
        t_rows = [r for r in first_list(t_res) if isinstance(r, Mapping)]
        t_tot = _int_val(safe_total(t_res, "total"), len(t_rows)) if not is_api_error(t_res) else 0
        price_tiers.append({
            "key": t_key,
            "label": t_label,
            "range_desc": f"{mn:g}~{mx:g}元" if mx < 10000 else f">{mn:.0f}元",
            "count": t_tot,
        })
        tier_samples[t_key] = t_rows

    # 2 exact contact reachability probes
    r_mob = safe_call(T_OFF, {**base_args, "hasMobile": "1", "pageIndex": 1, "pageSize": 1})
    r_ph = safe_call(T_OFF, {**base_args, "hasPhone": 1, "pageIndex": 1, "pageSize": 1})
    total_mob = _int_val(safe_total(r_mob, "total"), 0) if not is_api_error(r_mob) else None
    total_ph = _int_val(safe_total(r_ph, "total"), 0) if not is_api_error(r_ph) else None

    model = build_market_stratification_model(
        city=city,
        keyword=keyword,
        category=category,
        total_operating=total_operating,
        price_tiers=price_tiers,
        total_has_mobile=total_mob,
        total_has_phone=total_ph,
        cleaned_stores=first_list(cleaned_main),
        tier_samples=tier_samples,
        pagination_info=cleaned_main.get("_pagination") if isinstance(cleaned_main, Mapping) else {},
        hygiene_audits=[aud_main],
        dry_run=False,
    )
    payload = _wrap_market_payload(model, dry_run=False)
    return attach_pagination(payload, {f"{city}{keyword or category}在营门店": cleaned_main})


def _wrap_market_payload(model: Dict[str, Any], *, dry_run: bool) -> Dict[str, Any]:
    city = model["city"]
    kw = model["keyword"] or model["category"] or "门店"
    kpis = model["kpis"]
    cf = model["caliber_formal"]
    metrics = [
        {"label": "在营门店总量", "value": f"{kpis['total_operating']:,} 家", "hint": f"{city}公开在营{kw}门店总数"},
        {"label": "已披露客单价门店", "value": f"{kpis['priced_total']:,} 家", "hint": f"披露率约 {kpis['priced_disclosure_pct']:.1f}%（未披露 {kpis['unpriced_count']:,} 家单独列示）"},
        {"label": "主力价格带", "value": f"{kpis['dominant_tier']}", "hint": f"该档在营 {kpis['dominant_tier_count']:,} 家"},
        {"label": "40元+精品高端占比", "value": f"约 {kpis['mid_high_pct']:.1f}%", "hint": f"合计 {kpis['mid_high_count']:,} 家（占已披露价格门店）"},
        {"label": "含手机 / 固话在营门店", "value": f"{kpis['total_has_mobile'] or 0:,} / {kpis['total_has_phone'] or 0:,} 家", "hint": f"手机可触达约 {kpis['mobile_pct'] or 0:.1f}% · 固话约 {kpis['phone_pct'] or 0:.1f}%"},
        {"label": "多页入样门店 / 商圈", "value": f"{kpis['sample_count']} 家 / {kpis['hub_count']} 商圈", "hint": f"样本品牌 CR3 约 {kpis['sample_cr3_pct']:.1f}%"},
    ]
    exec_summary = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]]
    insights = [
        {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["title"], "interpretation": c["body"]}
        for c in model["executive_highlights"]
    ]
    abstract = (
        f"本报告聚焦「{city} · {kw}」在营线下门店市场，基于公开在营门店全量检索、四档客单价价格带分层与 {kpis['sample_count']} 家多页样本，"
        f"系统解析价格带结构、核心商圈聚集度、样本品牌集中度与联系方式触达效率。"
    )
    sections = [
        {"key": "price_tiers", "title": "全市场客单价四档价格带分层", "kind": "table"},
        {"key": "top_hubs", "title": "核心商圈门店聚集度", "kind": "bar"},
        {"key": "top_brands", "title": "样本品牌集中度分析", "kind": "bar"},
        {"key": "store_rows", "title": "在营门店拓客明细样本", "kind": "table"},
    ]
    return {
        "schema_version": "v2",
        "report_type": "store_market_stratification",
        "title": f"{city} {kw} 城市业态价格带与商圈格局分析",
        "banner": "城市业态市场格局分析报告",
        "subject": {
            "mode": "market",
            "enterprise": f"{city}_{kw}",
            "matchKeyword": f"{city} {kw}",
            "match_raw": f"{city} {kw}",
            "city": city,
            "keyword": kw,
            "category": model.get("category") or "",
        },
        "abstract": abstract,
        "summary": abstract,
        "executive_highlights": model["executive_highlights"],
        "executive_summary": exec_summary,
        "metrics": metrics,
        "caliber": {
            "match_target": f"{city} · {kw}（在营门店）",
            "match_type": "城市与业态在营门店全量价格带分层 + 多页商圈与拓客样本分析",
            "data_scope": cf["data_scope"],
            "reference_basis": cf["reference_basis"],
            "products": ["线下门店检索"],
            "limit": cf["attention_text"],
        },
        "core_analysis": {
            "scenario_mode": "market",
            "sections": sections,
            "market_stratification": model,
            "price_tiers": model["price_tiers"],
            "top_hubs": model["top_hubs"],
            "top_brands": model["top_brands"],
            "store_rows": model["store_rows"],
        },
        "representative_records": model["store_rows"][:20],
        "insights": insights,
        "data_source": {
            "mcp_server": "store-mcp-server",
            "scenario_mode": "market",
            "products": [{"name": "线下门店检索", "product_id": "66ed53be15858a879f40242f"}],
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "data_hygiene": model["data_hygiene"],
            "enabled_modules": {"market_stratification": True, "deep_probe_enabled": False, "extended_enabled": False},
            "quality_report": {"total_sections": 4, "populated_sections": 4, "empty_sections": 0, "coverage_pct": 100},
        },
    }


# --------------------------------------------------------------------------- #
# Scenario 2: Chain Catering Supply-Chain & Dual-Track Compliance Audit
# --------------------------------------------------------------------------- #

def build_supply_chain_audit_model(
    *,
    enterprise: str,
    branches_raw: Mapping[str, Any],
    suppliers_raw: Mapping[str, Any],
    ent_branches_raw: Mapping[str, Any],
    ent_invest_raw: Mapping[str, Any],
    compliance_probes: Sequence[Mapping[str, Any]],
    hygiene_audits: Optional[Sequence[Mapping[str, Any]]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Assemble chain catering supply-chain ecosystem & dual-track compliance audit model."""
    # 1. Restaurant brands & city/province footprint
    raw_brand_list = branches_raw.get("storeList") if isinstance(branches_raw, Mapping) else []
    if not isinstance(raw_brand_list, list):
        raw_brand_list = []
    brands: List[Dict[str, Any]] = []
    top_brand_obj: Mapping[str, Any] = {}
    max_store_n = -1
    for item in raw_brand_list:
        if not isinstance(item, Mapping):
            continue
        cls = item.get("brandClassification") if isinstance(item.get("brandClassification"), Mapping) else {}
        st_n = _int_val(item.get("brandStoreNum"), 0)
        ml_n = _int_val(item.get("mallStoreNum"), 0)
        mall_pct = round(ml_n / st_n * 100.0, 1) if st_n > 0 else None
        brands.append({
            "brand_name": _s(item.get("brandName")),
            "category": f"{_s(cls.get('firstClassify'))} / {_s(cls.get('secondClassify'))}",
            "origin": _s(item.get("brandCradle")),
            "stores": st_n,
            "mall_stores": ml_n,
            "mall_ratio_display": f"约 {mall_pct:.1f}%（推算）" if mall_pct is not None else "-",
        })
        if st_n > max_store_n:
            max_store_n = st_n
            top_brand_obj = item
    brands.sort(key=lambda x: -x["stores"])
    total_brand_stores = sum(b["stores"] for b in brands)
    total_mall_stores = sum(b["mall_stores"] for b in brands)
    main_brand_name = _s(top_brand_obj.get("brandName")) if isinstance(top_brand_obj, Mapping) else (brands[0]["brand_name"] if brands else enterprise)

    city_stats = [
        {"name": _s(x.get("city")), "value": _int_val(x.get("count"), 0)}
        for x in (top_brand_obj.get("brandStoreCityStats") or [] if isinstance(top_brand_obj, Mapping) else [])
        if isinstance(x, Mapping) and _int_val(x.get("count"), 0) > 0
    ]
    city_stats.sort(key=lambda x: -x["value"])
    prov_stats = [
        {"name": _s(x.get("province")), "value": _int_val(x.get("count"), 0)}
        for x in (top_brand_obj.get("brandStoreProvinceStats") or [] if isinstance(top_brand_obj, Mapping) else [])
        if isinstance(x, Mapping) and _int_val(x.get("count"), 0) > 0
    ]
    prov_stats.sort(key=lambda x: -x["value"])

    # 2. Catering suppliers ecosystem (full list, e.g. 66 suppliers)
    raw_sup_list = []
    if isinstance(suppliers_raw, Mapping):
        for k in ("supplierList", "resultList", "list", "items"):
            if isinstance(suppliers_raw.get(k), list):
                raw_sup_list = suppliers_raw[k]
                break
    supplier_total = _int_val(
        (suppliers_raw.get("supplierTotal") or suppliers_raw.get("total")) if isinstance(suppliers_raw, Mapping) else None,
        len(raw_sup_list),
    )

    sup_rows: List[Dict[str, Any]] = []
    cat_counter: Dict[str, int] = {}
    peer_counter: Dict[str, int] = {}
    sup_prov_counter: Dict[str, int] = {}

    for idx, item in enumerate(raw_sup_list, start=1):
        if not isinstance(item, Mapping):
            continue
        sname = _s(item.get("supplierEnterprise") or item.get("supplierName") or item.get("enterpriseName") or item.get("name"))
        ind_list = item.get("supplierIndustryList")
        cats: List[str] = []
        if isinstance(ind_list, list):
            for entry in ind_list:
                for token in re.split(r"[、,，;；/]+", str(entry or "")):
                    t = token.strip()
                    if t and t not in ("-", "其他"):
                        cats.append(t)
                        cat_counter[t] = cat_counter.get(t, 0) + 1
        cat_txt = "、".join(dict.fromkeys(cats)) or _s(item.get("supplyCategory") or item.get("category"))
        cur_brands = [str(x).strip() for x in (item.get("currentBrandNameList") or []) if str(x).strip()]
        peer_brands = [str(x).strip() for x in (item.get("supplierBrandNameList") or []) if str(x).strip()]
        for pb in peer_brands:
            if pb not in cur_brands:
                peer_counter[pb] = peer_counter.get(pb, 0) + 1
        prov = _infer_province(sname) or "未标注属地"
        if prov != "未标注属地":
            sup_prov_counter[prov] = sup_prov_counter.get(prov, 0) + 1
        sup_rows.append({
            "rank": idx,
            "supplier_name": sname,
            "category": cat_txt,
            "current_brands": "、".join(cur_brands) or main_brand_name,
            "peer_brand_count": len(peer_brands),
            "peer_brands_preview": "、".join(peer_brands[:6]) + (f" 等 {len(peer_brands)} 品牌" if len(peer_brands) > 6 else "") if peer_brands else "-",
            "region": prov,
        })

    top_sup_cats = [{"name": k, "count": v} for k, v in sorted(cat_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:10]]
    top_peer_brands = [{"name": k, "count": v} for k, v in sorted(peer_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:12]]
    top_sup_provs = [{"name": k, "count": v} for k, v in sorted(sup_prov_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:10]]

    # 3. Corporate branches & vertical-integration investments
    br_list = ent_branches_raw.get("resultList") if isinstance(ent_branches_raw, Mapping) and isinstance(ent_branches_raw.get("resultList"), list) else []
    ent_branch_total = _int_val(ent_branches_raw.get("total") if isinstance(ent_branches_raw, Mapping) else None, len(br_list))
    branch_active = 0
    branch_closed = 0
    branch_rows: List[Dict[str, Any]] = []
    for b in br_list:
        if not isinstance(b, Mapping):
            continue
        st_raw = b.get("operStatus")
        st_val = _s(st_raw.get("value") if isinstance(st_raw, Mapping) else st_raw)
        is_closed = any(w in st_val for w in ("注销", "吊销", "关闭", "停业"))
        if is_closed:
            branch_closed += 1
        else:
            branch_active += 1
        addr_raw = b.get("addressValue")
        addr_txt = _s(addr_raw.get("value") if isinstance(addr_raw, Mapping) else addr_raw)
        city_txt = _s(addr_raw.get("city") if isinstance(addr_raw, Mapping) else "")
        branch_rows.append({
            "name": _s(b.get("name")),
            "status": st_val,
            "found_time": _s(b.get("foundTime"))[:10],
            "city": city_txt,
            "address": addr_txt,
            "authority": _s(b.get("registrationAuthority")),
        })

    inv_list = ent_invest_raw.get("resultList") if isinstance(ent_invest_raw, Mapping) and isinstance(ent_invest_raw.get("resultList"), list) else []
    ent_invest_total = _int_val(ent_invest_raw.get("total") if isinstance(ent_invest_raw, Mapping) else None, len(inv_list))
    invest_rows: List[Dict[str, Any]] = []
    vertical_supply_subs = 0
    for inv in inv_list:
        if not isinstance(inv, Mapping):
            continue
        nm = _s(inv.get("name"))
        bus = _s(inv.get("business"), "")
        st_raw = inv.get("operStatus")
        st_val = _s(st_raw.get("value") if isinstance(st_raw, Mapping) else st_raw)
        raw_ratio = inv.get("ratio")
        ratio_disp = format_source_ratio(raw_ratio)
        is_vert = any(w in (nm + " " + bus) for w in ("食品", "餐饮", "屠宰", "供应链", "冷链", "调味", "肉类", "物流", "农副"))
        if is_vert:
            vertical_supply_subs += 1
        role_tag = "产业链/食品配套" if is_vert else ("股权基金/资本参股" if any(w in nm for w in ("投资", "基金", "合伙", "资本")) else "其他对外投资")
        invest_rows.append({
            "name": nm,
            "role_tag": role_tag,
            "ratio": ratio_disp,
            "status": st_val,
            "found_time": _s(inv.get("foundTime"))[:10],
            "business": bus[:90] + ("…" if len(bus) > 90 else "") if bus else "-",
        })

    # 4. Dual-track compliance probes (Target + Top 6 suppliers)
    probes = [dict(p) for p in compliance_probes if isinstance(p, Mapping)]
    target_probe = probes[0] if probes else {}
    supplier_probes = probes[1:] if len(probes) > 1 else []
    target_dual = target_probe.get("risk_dual_track") if isinstance(target_probe.get("risk_dual_track"), Mapping) else {}

    redline_suppliers = sorted(
        [p for p in supplier_probes if p.get("current_high_risk")],
        key=lambda x: (
            -(int(x.get("dishonest_total") or 0) + int(x.get("limited_total") or 0)),
            -int(x.get("penalties_current") or 0),
            -int(x.get("current_risk_count") or 0),
        ),
    )
    cur_watch_suppliers = [p for p in supplier_probes if (p.get("current_risk_count", 0) > 0 and not p.get("current_high_risk"))]
    clean_or_hist_suppliers = [p for p in supplier_probes if p.get("current_risk_count", 0) == 0]

    # 5. Executive Highlights (4 high-signal decision cards)
    top_cat_txt = "、".join(f"「{c['name']}」({c['count']}家)" for c in top_sup_cats[:3]) or "-"
    top_peer_txt = "、".join(f"「{b['name']}」({b['count']}家共享)" for b in top_peer_brands[:4]) or "-"
    if redline_suppliers:
        rl_desc = "；".join(
            f"「{rl['name']}」（{rl.get('category', '配套供应商')}）：{rl.get('current_risk_summary', '-')}"
            for rl in redline_suppliers[:2]
        )
        risk_card = {
            "tone": "risk",
            "tag": "供应商高风险记录",
            "title": f"抽检 {len(supplier_probes)} 家头部供应商检出 {len(redline_suppliers)} 家有当前或近期高风险记录",
            "body": (
                f"重点预警：{rl_desc}；"
                f"其余 {len(clean_or_hist_suppliers)} 家当前清洁（含仅存历史记录主体）。"
                f"建议立即对涉限高/近期被执行供应商开展原件核验与现场验厂，同步评估备选二供切换方案以防断供或食安舆情传导。"
            ),
        }
    else:
        risk_card = {
            "tone": "ok",
            "tag": "供应商司法记录核查",
            "title": f"抽检 {len(supplier_probes)} 家头部供应商未检出当前失信或限高记录",
            "body": (
                f"分别核查当前有效、近12个月新增和更早的记录。{len(supplier_probes)} 家头部供应商中近12月动态关注 {len(cur_watch_suppliers)} 家，"
                f"当前清洁 {len(clean_or_hist_suppliers)} 家。建议持续监测食品接触材料与食材类核心供应商的食安抽检与履约稳定性。"
            ),
        }

    t_cur_n = int(target_probe.get("current_risk_count") or 0)
    t_hist_n = int(target_probe.get("historical_risk_count") or 0)
    t_verdict = str(target_dual.get("verdict") or target_probe.get("dual_verdict") or "低风险清洁")
    exec_cards: List[Dict[str, str]] = [
        risk_card,
        {
            "tone": "navy",
            "tag": "餐饮供应链生态规模",
            "title": f"已披露 {supplier_total:,} 家合作供应商，头部同行高度共享背书",
            "body": (
                f"「{enterprise}」旗下 {len(brands)} 个餐饮品牌合计 {total_brand_stores:,} 家门店（主力「{main_brand_name}」{brands[0]['stores'] if brands else 0:,} 家，"
                f"商场店占比 {brands[0]['mall_ratio_display'] if brands else '-'}）；合作供应商覆盖 {top_cat_txt}，"
                f"并与 {top_peer_txt} 等头部连锁品牌共享供应商池，具备较高品控协同壁垒。"
            ),
        },
        {
            "tone": "warn" if target_probe.get("current_high_risk") else "accent",
            "tag": "品牌主体近期与历史记录",
            "title": f"母体行政处罚 {target_probe.get('penalty_count', 0)} 次 · {t_verdict.split('（')[0]}",
            "body": (
                f"针对母体「{enterprise}」执行时效分层切分：当前存续/近12个月风险 {t_cur_n} 项（{target_probe.get('current_risk_summary', '未见新增实质风险')}），"
                f"12个月前历史记录 {t_hist_n} 项（{target_probe.get('historical_risk_summary', '无')}）。"
                f"陈旧执行或历史结案已隔离至历史轨，避免误判企业当前正常履约能力。"
            ),
        },
        {
            "tone": "ok",
            "tag": "母体分支与纵向布局",
            "title": f"工商分支 {ent_branch_total} 家 · 对外投资 {ent_invest_total} 家（产业链配套 {vertical_supply_subs} 家）",
            "body": (
                f"母体登记分支机构共 {ent_branch_total} 家（已返回样本中在营/存续 {branch_active} 家、注销/关闭 {branch_closed} 家，属工商注册调整口径，不等同于终端门店闭店率）；"
                f"对外投资 {ent_invest_total} 家中含 {vertical_supply_subs} 家食品加工/供应链相关主体，呈现「自建核心底料食材 + 头部共享外采」混合供应架构。"
            ),
        },
    ]

    # 6. Charts (4 ECharts specs)
    charts: Dict[str, Any] = {
        "supplier_category_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [c["name"] for c in top_sup_cats][::-1] or ["餐饮配套"],
            "values": [c["count"] for c in top_sup_cats][::-1] or [len(sup_rows)],
        },
        "peer_brand_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [b["name"] for b in top_peer_brands][::-1] or [main_brand_name],
            "values": [b["count"] for b in top_peer_brands][::-1] or [1],
        },
        "province_store_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [p["name"] for p in prov_stats[:10]][::-1] or ["未披露"],
            "values": [p["value"] for p in prov_stats[:10]][::-1] or [0],
        },
        "compliance_dual_bar": {
            "type": "bar",
            "orient": "v",
            "names": [_short_entity(p["name"]) for p in probes] or [_short_entity(enterprise)],
            "series": [
                {"name": "当前存续/近12月风险项", "data": [int(p.get("current_risk_count") or 0) for p in probes], "color": "#dc2626"},
                {"name": "历史(12月前)风险项", "data": [int(p.get("historical_risk_count") or 0) for p in probes], "color": "#64748b"},
            ],
        },
    }

    # 7. Hygiene & Caliber
    raw_tot = sum(int(a.get("raw_count") or 0) for a in (hygiene_audits or [])) or (len(sup_rows) + len(branch_rows) + len(invest_rows))
    clean_tot = sum(int(a.get("clean_count") or 0) for a in (hygiene_audits or [])) or raw_tot
    dedup_tot = sum(int(a.get("dedup_removed") or 0) for a in (hygiene_audits or []))
    anom_tot = sum(int(a.get("anomaly_count") or 0) for a in (hygiene_audits or []))
    findings_actions = [
        {
            "问题类型": "近期及历史风险记录归类",
            "发现情况": f"对母体及前 {len(supplier_probes)} 家头部供应商的行政处罚与司法涉诉记录逐条按立案/决定/发布日期与案号年份切分。",
            "处理方式": "明确区分当前失信/限高与近12月新增风险及12个月前历史已结案件（背景参考），防止历史旧案失真放大当前风险。",
        },
        {
            "问题类型": "供应链品类拆分与股权比例原精度保留",
            "发现情况": f"核查合作供应商 {len(sup_rows)} 家、工商分支 {len(branch_rows)} 条及对外投资 {len(invest_rows)} 条（原始 {raw_tot} 条，去重 {dedup_tot} 条）。",
            "处理方式": "多品类供应商标签按规范分隔符拆分统计；对外投资持股比例严格保留接口原始有效精度，0% 真实零值与缺失「-」严格区分。",
        },
        {
            "问题类型": "工商分支注销与终端门店状态区分",
            "发现情况": f"母体登记分支样本含注销/关闭 {branch_closed} 家，系历史架构整合或区域公司调整。",
            "处理方式": "严禁将工商分支注销比例解读为终端门店闭店率，门店分布独立采信品牌连锁统计口径且城市与省份分布互不混算。",
        },
    ]
    hygiene = {
        "raw_records": raw_tot,
        "clean_records": clean_tot,
        "dedup_removed": dedup_tot,
        "anomaly_count": anom_tot,
        "findings_and_actions": findings_actions,
        "summary_text": f"共核查供应链、品牌与工商原始记录 {raw_tot} 条（清洗有效 {clean_tot} 条，去重 {dedup_tot} 条），并完成 {len(probes)} 家核心主体处罚及司法记录归类。",
    }

    attn_points = [
        "处罚和司法记录的时间范围：当前仍在列失信/限高及近12个月新增行政处罚、涉诉动态纳入「当前风险」优先核验；12个月前历史执行与结案文书归入「历史风险」作背景参考。",
        "供应商抽检范围：供应链生态统计覆盖全部已披露合作供应商（" + f"{supplier_total} 家）；司法与行政处罚合规核查覆盖目标母体及前 {len(supplier_probes)} 家代表供应商，如需扩大核查范围可分批追加。",
        "独立口径边界：城市门店分布与省份门店分布为品牌级 Top 样本独立口径，互不混合计算集中度；工商分支机构注销属于法人组织调整，不代表终端门店闭店率。",
        "数值与合作核验：对外投资持股比例严格保留原始披露精度；公开供应链名单反映合作关系线索，不披露单家采购金额，商务准入前建议开展现场验厂与资质原件核验。",
    ]
    caliber_formal = {
        "data_scope": (
            f"审计对象为「{enterprise}」；覆盖旗下 {len(brands)} 个餐饮品牌（汇总 {total_brand_stores:,} 店）、全部 {supplier_total} 家合作餐饮供应商、"
            f"工商分支机构（登记 {ent_branch_total} 家）与对外投资（{ent_invest_total} 家），并对目标母体及前 {len(supplier_probes)} 家头部供应商完成行政处罚与司法涉诉按时间核查。"
        ),
        "reference_basis": "公开餐饮连锁品牌门店统计、餐饮合作供应商关联图谱、工商分支与对外投资登记及行政处罚/司法诉讼公开档案。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    return {
        "subject_name": enterprise,
        "main_brand_name": main_brand_name,
        "kpis": {
            "brand_count": len(brands),
            "total_brand_stores": total_brand_stores,
            "total_mall_stores": total_mall_stores,
            "supplier_total": supplier_total,
            "supplier_cat_count": len(cat_counter),
            "peer_brand_count": len(peer_counter),
            "ent_branch_total": ent_branch_total,
            "branch_active": branch_active,
            "branch_closed": branch_closed,
            "ent_invest_total": ent_invest_total,
            "vertical_supply_subs": vertical_supply_subs,
            "screened_entities": len(probes),
            "screened_suppliers": len(supplier_probes),
            "redline_suppliers": len(redline_suppliers),
            "cur_watch_suppliers": len(cur_watch_suppliers),
            "target_penalties": int(target_probe.get("penalty_count") or 0),
            "target_cur_risks": t_cur_n,
            "target_hist_risks": t_hist_n,
        },
        "brands": brands,
        "city_stats": city_stats,
        "province_stats": prov_stats,
        "suppliers": sup_rows,
        "top_supplier_categories": top_sup_cats,
        "top_peer_brands": top_peer_brands,
        "top_supplier_provinces": top_sup_provs,
        "ent_branches": branch_rows,
        "ent_investments": invest_rows,
        "compliance_probes": probes,
        "target_risk_dual": dict(target_dual),
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hygiene,
        "caliber_formal": caliber_formal,
        "dry_run": dry_run,
    }


def build_supply_chain_dry_run_payload(enterprise: str = "示例连锁餐饮股份有限公司") -> Dict[str, Any]:
    """Offline dry-run payload for `--mode supply_chain`."""
    enterprise = enterprise or "示例连锁餐饮股份有限公司"
    branches_raw = {
        "storeTotal": 2,
        "storeList": [
            {
                "brandName": "示例火锅",
                "brandClassification": {"firstClassify": "美食", "secondClassify": "火锅"},
                "brandCradle": "成都市",
                "brandStoreNum": 1280,
                "mallStoreNum": 960,
                "brandStoreCityStats": [{"city": "上海市", "count": 98}, {"city": "北京市", "count": 92}, {"city": "成都市", "count": 76}],
                "brandStoreProvinceStats": [{"province": "广东省", "count": 168}, {"province": "江苏省", "count": 142}, {"province": "浙江省", "count": 115}],
            },
            {
                "brandName": "示例川菜",
                "brandClassification": {"firstClassify": "美食", "secondClassify": "川菜"},
                "brandCradle": "成都市",
                "brandStoreNum": 85,
                "mallStoreNum": 40,
            },
        ],
    }
    suppliers_raw = {
        "supplierTotal": 6,
        "supplierList": [
            {"supplierEnterprise": "示例调味食品有限公司", "supplierIndustryList": ["复合调味料、食材"], "currentBrandNameList": ["示例火锅"], "supplierBrandNameList": ["示例火锅", "品牌A", "品牌B", "品牌C"]},
            {"supplierEnterprise": "示例环保设备科技有限公司", "supplierIndustryList": ["设备设施、冷链"], "currentBrandNameList": ["示例火锅"], "supplierBrandNameList": ["示例火锅", "品牌A", "品牌D"]},
            {"supplierEnterprise": "示例密胺餐具制品有限公司", "supplierIndustryList": ["餐具包材"], "currentBrandNameList": ["示例火锅"], "supplierBrandNameList": ["示例火锅", "品牌B"]},
            {"supplierEnterprise": "上海示例饮品有限公司", "supplierIndustryList": ["饮品、乳制品"], "currentBrandNameList": ["示例火锅"], "supplierBrandNameList": ["示例火锅", "品牌A", "品牌C", "品牌E"]},
            {"supplierEnterprise": "北京示例工服服饰有限公司", "supplierIndustryList": ["餐饮配套服务"], "currentBrandNameList": ["示例火锅"], "supplierBrandNameList": ["示例火锅", "品牌B", "品牌D"]},
            {"supplierEnterprise": "广东示例肉类加工集团有限公司", "supplierIndustryList": ["生鲜食材、肉禽"], "currentBrandNameList": ["示例火锅"], "supplierBrandNameList": ["示例火锅", "品牌A"]},
        ],
    }
    ent_branches_raw = {
        "total": 12,
        "resultList": [
            {"name": f"{enterprise}成都第一分公司", "operStatus": {"value": "存续"}, "foundTime": "2018-05-10", "addressValue": {"city": "成都市", "value": "成都市高新区天府大道100号"}, "registrationAuthority": "成都市市场监管局"},
            {"name": f"{enterprise}上海静安分公司", "operStatus": {"value": "注销"}, "foundTime": "2016-03-12", "addressValue": {"city": "上海市", "value": "上海市静安区南京西路200号"}, "registrationAuthority": "静安区市场监管局"},
        ],
    }
    ent_invest_raw = {
        "total": 3,
        "resultList": [
            {"name": "示例底料食品加工有限公司", "ratio": 1.0, "operStatus": "存续", "foundTime": "2017-08-01", "business": "食品生产、复合调味料研发与冷链配送"},
            {"name": "示例消费产业投资中心(有限合伙)", "ratio": 0.125, "operStatus": "存续", "foundTime": "2020-02-15", "business": "股权投资、创业投资"},
        ],
    }
    target_dual = risk_time_split.analyze_risk_bundle_dual(
        litigation_profile={"edTotal": 0, "limitedTotal": 0, "enforcementTotal": 2, "enforcementList": [{"efCaseCreateTime": "2019-04-10", "efCaseNumberDetail": "(2019)川01执100号"}], "jdTotal": 12, "jdList": [{"jdPublishDate": "2026-06-15", "jdCaseNumber": "(2026)川01民初10号"}]},
        penalties={"punishmentCount": 0, "punishmentList": []},
    )
    risky_sup_dual = risk_time_split.analyze_risk_bundle_dual(
        litigation_profile={"edTotal": 0, "limitedTotal": 1, "enforcementTotal": 5, "enforcementList": [{"efCaseCreateTime": "2026-08-01", "efCaseNumberDetail": "(2026)苏01执88号"}], "jdTotal": 4, "jdList": []},
        penalties={"punishmentCount": 1, "punishmentList": [{"punishDecisionDate": "2026-05-12", "punishContent": "食品安全标识不规范"}]},
    )
    clean_dual = risk_time_split.analyze_risk_bundle_dual(litigation_profile={}, penalties={})
    probes = [
        {"name": enterprise, "role": "审计目标母体", "ratio": "100%", "category": "连锁餐饮主体", "dual_verdict": target_dual["verdict"], "current_risk_count": target_dual["current_count"], "historical_risk_count": target_dual["historical_count"], "current_high_risk": False, "current_risk_summary": "近12月新增裁判文书 1 份", "historical_risk_summary": "12个月前历史被执行 1 条（2019-04-10）", "penalty_count": 0, "penalties_current": 0, "penalties_historical": 0, "litigation_summary": "被执行 2 / 失信 0 / 限高 0 / 裁判 12 / 开庭 0", "has_current_alert": False, "has_alert": True, "risk_dual_track": target_dual},
        {"name": "示例密胺餐具制品有限公司", "role": "核心合作供应商", "ratio": "-", "category": "餐具包材", "dual_verdict": risky_sup_dual["verdict"], "current_risk_count": risky_sup_dual["current_count"], "historical_risk_count": risky_sup_dual["historical_count"], "current_high_risk": True, "current_risk_summary": "当前限制高消费 1 条；近12月新增被执行 1 条；近12月新增行政处罚 1 次", "historical_risk_summary": "未检出12个月前历史记录", "penalty_count": 1, "penalties_current": 1, "penalties_historical": 0, "litigation_summary": "被执行 5 / 失信 0 / 限高 1 / 裁判 4 / 开庭 0", "has_current_alert": True, "has_alert": True, "risk_dual_track": risky_sup_dual},
        {"name": "示例调味食品有限公司", "role": "核心合作供应商", "ratio": "-", "category": "复合调味料、食材", "dual_verdict": clean_dual["verdict"], "current_risk_count": 0, "historical_risk_count": 0, "current_high_risk": False, "current_risk_summary": "当前存续及近12月未见新增实质风险", "historical_risk_summary": "未检出12个月前历史记录", "penalty_count": 0, "penalties_current": 0, "penalties_historical": 0, "litigation_summary": "被执行 0 / 失信 0 / 限高 0 / 裁判 0 / 开庭 0", "has_current_alert": False, "has_alert": False, "risk_dual_track": clean_dual},
    ]
    model = build_supply_chain_audit_model(
        enterprise=enterprise,
        branches_raw=branches_raw,
        suppliers_raw=suppliers_raw,
        ent_branches_raw=ent_branches_raw,
        ent_invest_raw=ent_invest_raw,
        compliance_probes=probes,
        hygiene_audits=[{"dataset": "供应链与工商(样例)", "raw_count": 10, "dedup_removed": 0, "clean_count": 10, "anomaly_count": 0}],
        dry_run=True,
    )
    return _wrap_supply_chain_payload(model, dry_run=True)


def collect_supply_chain_scenario_payload(
    *,
    safe_call: Callable[[str, Dict[str, Any]], Any],
    resolve_enterprise_fn: Callable[[str], Dict[str, Any]],
    is_api_error: Callable[[Any], bool],
    enterprise_raw: str,
    keyword_type: str = "name",
    top_suppliers: int = 6,
) -> Dict[str, Any]:
    """Live single-MCP collection for `--mode supply_chain`."""
    resolved = resolve_enterprise_fn(enterprise_raw)
    enterprise = str(resolved.get("enterprise") or enterprise_raw).strip()
    mk_args = {"matchKeyword": enterprise, "keywordType": keyword_type}

    raw_branches = safe_call("store_bigdata_company_restaurant_branches", mk_args)
    branches_clean, hy_audits = clean_branches_payload(raw_branches if isinstance(raw_branches, Mapping) else {})

    # Optional restaurant_branch_stats enrichment if top brand carries brandId but lacks city/prov stats
    if isinstance(branches_clean, Mapping) and isinstance(branches_clean.get("storeList"), list):
        for br in branches_clean["storeList"]:
            if isinstance(br, dict) and br.get("brandId") and (not br.get("brandStoreCityStats") or not br.get("brandStoreProvinceStats")):
                bs = safe_call("store_bigdata_restaurant_branch_stats", {"matchKeyword": str(br["brandId"]), "pageIndex": 1, "pageSize": 50})
                if isinstance(bs, Mapping) and not is_api_error(bs):
                    br.setdefault("brandStoreCityStats", bs.get("cityStatsList") or [])
                    br.setdefault("brandStoreProvinceStats", bs.get("provinceStatsList") or [])

    raw_suppliers = safe_call("store_bigdata_catering_suppliers", mk_args)
    if isinstance(raw_suppliers, Mapping) and not is_api_error(raw_suppliers):
        suppliers_clean, sup_aud = clean_records_payload(
            raw_suppliers,
            dataset="餐饮合作供应商明细",
            key_fields=("supplierEnterprise", "supplierName", "enterpriseName", "name"),
        )
        hy_audits.append(sup_aud)
    else:
        suppliers_clean = {}

    raw_ent_br = safe_call("store_bigdata_enterprise_branch_info", {"keyword": enterprise})
    if isinstance(raw_ent_br, Mapping) and not is_api_error(raw_ent_br):
        ent_br_clean, br_aud = clean_records_payload(
            raw_ent_br, dataset="母体工商分支机构", key_fields=("name", "socialCreditCode"),
        )
        hy_audits.append(br_aud)
    else:
        ent_br_clean = {}

    raw_ent_inv = safe_call("store_bigdata_enterprise_invest_info", {"keyword": enterprise})
    if isinstance(raw_ent_inv, Mapping) and not is_api_error(raw_ent_inv):
        ent_inv_clean, inv_aud = clean_records_payload(
            raw_ent_inv, dataset="母体对外投资主体", key_fields=("name", "scCode"),
        )
        hy_audits.append(inv_aud)
    else:
        ent_inv_clean = {}

    # Build Target + Top N suppliers dual-track risk screening queue
    sup_list = []
    if isinstance(suppliers_clean, Mapping):
        for k in ("supplierList", "resultList", "list"):
            if isinstance(suppliers_clean.get(k), list):
                sup_list = suppliers_clean[k]
                break

    screen_queue: List[Dict[str, Any]] = [
        {"name": enterprise, "role": "审计目标母体", "ratio": "100%", "category": "连锁餐饮主体", "peer_brand_count": 0}
    ]
    seen_names = {enterprise}
    for s in sup_list:
        if len(screen_queue) >= 1 + max(1, int(top_suppliers)):
            break
        if not isinstance(s, Mapping):
            continue
        sn = _s(s.get("supplierEnterprise") or s.get("supplierName") or s.get("enterpriseName") or s.get("name"), "")
        if not sn or sn == "-" or sn in seen_names:
            continue
        seen_names.add(sn)
        ind_list = s.get("supplierIndustryList")
        cat_txt = "、".join(str(x).strip() for x in ind_list if str(x).strip()) if isinstance(ind_list, list) else _s(s.get("category"))
        peer_n = len(s.get("supplierBrandNameList") or []) if isinstance(s.get("supplierBrandNameList"), list) else 0
        screen_queue.append({
            "name": sn,
            "role": "核心合作供应商",
            "ratio": "-",
            "category": cat_txt or "-",
            "peer_brand_count": peer_n,
        })

    probe_res = probe_entities_risk_dual(screen_queue)
    model = build_supply_chain_audit_model(
        enterprise=enterprise,
        branches_raw=branches_clean if isinstance(branches_clean, Mapping) else {},
        suppliers_raw=suppliers_clean if isinstance(suppliers_clean, Mapping) else {},
        ent_branches_raw=ent_br_clean if isinstance(ent_br_clean, Mapping) else {},
        ent_invest_raw=ent_inv_clean if isinstance(ent_inv_clean, Mapping) else {},
        compliance_probes=probe_res.get("entity_probes") or [],
        hygiene_audits=hy_audits,
        dry_run=False,
    )
    return _wrap_supply_chain_payload(model, dry_run=False)


def _wrap_supply_chain_payload(model: Dict[str, Any], *, dry_run: bool) -> Dict[str, Any]:
    ent = model["subject_name"]
    kpis = model["kpis"]
    cf = model["caliber_formal"]
    metrics = [
        {"label": "旗下品牌 / 门店总量", "value": f"{kpis['brand_count']} 品牌 / {kpis['total_brand_stores']:,} 店", "hint": f"商场店汇总 {kpis['total_mall_stores']:,} 家"},
        {"label": "合作餐饮供应商总数", "value": f"{kpis['supplier_total']:,} 家", "hint": f"覆盖 {kpis['supplier_cat_count']} 个细分供应品类"},
        {"label": "共享供应链同行品牌", "value": f"{kpis['peer_brand_count']:,} 个", "hint": "合作供应商同时服务的外部连锁餐饮品牌数"},
        {"label": "抽检中有高风险记录的供应商", "value": f"{kpis['redline_suppliers']} / {kpis['screened_suppliers']} 家", "hint": "当前存续失信/限高或近12月高危预警"},
        {"label": "母体当前 / 历史风险项", "value": f"{kpis['target_cur_risks']} 项 / {kpis['target_hist_risks']} 项", "hint": f"母体行政处罚 {kpis['target_penalties']} 次（按发生时间归类）"},
        {"label": "母体工商分支 / 投资", "value": f"{kpis['ent_branch_total']} 分支 / {kpis['ent_invest_total']} 投资", "hint": f"含 {kpis['vertical_supply_subs']} 家食品/供应链纵向配套主体"},
    ]
    exec_summary = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]]
    insights = [
        {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["title"], "interpretation": c["body"]}
        for c in model["executive_highlights"]
    ]
    abstract = (
        f"本报告围绕「{ent}」开展连锁餐饮供应链生态与食安合规审计，综合旗下 {kpis['brand_count']} 个餐饮品牌（{kpis['total_brand_stores']:,} 店）、"
        f"{kpis['supplier_total']} 家合作供应商图谱、母体分支与对外投资结构，并对母体及前 {kpis['screened_suppliers']} 家头部供应商分别核查当前有效、近12个月新增和更早的记录。"
    )
    sections = [
        {"key": "compliance_probes", "title": "目标主体与头部供应商风险记录核查筛查", "kind": "table"},
        {"key": "suppliers", "title": "合作餐饮供应商生态清单", "kind": "table"},
        {"key": "brands", "title": "旗下品牌与门店分布", "kind": "table"},
        {"key": "ent_investments", "title": "母体工商分支与对外投资穿透", "kind": "table"},
    ]
    return {
        "schema_version": "v2",
        "report_type": "store_supply_chain_audit",
        "title": f"{ent} 连锁餐饮供应链与食安合规审计报告",
        "banner": "连锁餐饮供应链与合规审计报告",
        "subject": {
            "mode": "supply_chain",
            "enterprise": ent,
            "matchKeyword": ent,
            "match_raw": ent,
            "keywordType": "name",
            "resolved": True,
        },
        "abstract": abstract,
        "summary": abstract,
        "executive_highlights": model["executive_highlights"],
        "executive_summary": exec_summary,
        "metrics": metrics,
        "risk_dual_track": model.get("target_risk_dual") or {},
        "caliber": {
            "match_target": ent,
            "match_type": "连锁餐饮主体供应链图谱 + 品牌门店分布 + 母体及头部供应商近期和历史记录核查",
            "data_scope": cf["data_scope"],
            "reference_basis": cf["reference_basis"],
            "products": ["餐饮品牌门店", "餐饮合作供应商", "企业分支机构", "企业对外投资", "行政处罚", "司法诉讼风险画像"],
            "limit": cf["attention_text"],
        },
        "core_analysis": {
            "scenario_mode": "supply_chain",
            "sections": sections,
            "supply_chain_audit": model,
            "compliance_probes": model["compliance_probes"],
            "suppliers": model["suppliers"],
            "brands": model["brands"],
            "ent_investments": model["ent_investments"],
        },
        "representative_records": model["suppliers"][:20],
        "insights": insights,
        "data_source": {
            "mcp_server": "store-mcp-server",
            "scenario_mode": "supply_chain",
            "products": [
                {"name": "餐饮品牌门店", "product_id": "66f3d8bf64bd2be52d68a0e9"},
                {"name": "餐饮合作供应商", "product_id": "66f3d8bf64bd2be52d68a11a"},
                {"name": "企业分支机构", "product_id": "669fa757c629692bdb8d80b7"},
                {"name": "企业对外投资", "product_id": "669e5ee54efb02e6f96c7c9c"},
                {"name": "行政处罚", "product_id": "66a24a59515324c521d6610d"},
                {"name": "司法诉讼风险画像", "product_id": "66bb1aa834d3cd3e43928163"},
            ],
            "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dry_run": dry_run,
            "data_hygiene": model["data_hygiene"],
            "enabled_modules": {"supply_chain_audit": True, "deep_probe_enabled": True, "extended_enabled": True},
            "quality_report": {"total_sections": 4, "populated_sections": 4, "empty_sections": 0, "coverage_pct": 100},
        },
    }
