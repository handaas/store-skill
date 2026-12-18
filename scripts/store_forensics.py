#!/usr/bin/env python3
"""L3 city-tier penetration, regional CR3, whitespace gaps & brand/format matrix + L4 parent risk probe for store-skill."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional


_TIER1 = {"北京", "上海", "广州", "深圳"}
_NEW_TIER1 = {
    "成都", "杭州", "重庆", "武汉", "苏州", "西安", "南京", "长沙",
    "天津", "郑州", "东莞", "无锡", "宁波", "青岛", "合肥", "佛山",
}
_MAINLAND_PROVINCES = [
    "北京市", "天津市", "河北省", "山西省", "内蒙古自治区", "辽宁省", "吉林省", "黑龙江省",
    "上海市", "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省", "河南省",
    "湖北省", "湖南省", "广东省", "广西壮族自治区", "海南省", "重庆市", "四川省",
    "贵州省", "云南省", "西藏自治区", "陕西省", "甘肃省", "青海省", "宁夏回族自治区",
    "新疆维吾尔自治区",
]


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _int(v: Any) -> int:
    m = re.search(r"\d+", str(v or "").replace(",", ""))
    return int(m.group(0)) if m else 0


def _norm_city(name: str) -> str:
    return re.sub(r"(市|地区|自治州|盟)$", "", str(name or "").strip())


def _norm_prov(name: str) -> str:
    return re.sub(r"(省|市|壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区)$", "", str(name or "").strip())


def _build_dry_run_forensics(
    subject_name: str,
    *,
    extended_enabled: bool,
    deep_probe_enabled: bool,
) -> Dict[str, Any]:
    e_probes = (
        [
            {
                "name": subject_name,
                "role": "品牌母体",
                "ratio": "100%",
                "dual_verdict": "中度关注（存在近12月一般涉诉/处罚动态，需核验进展）",
                "current_risk_count": 1,
                "historical_risk_count": 1,
                "current_high_risk": False,
                "current_risk_summary": "【样例演练】近12月新增行政处罚 1 次（建议核查整改完成情况）",
                "historical_risk_summary": "【样例演练】12个月前历史开庭公告 3 条",
                "penalty_count": 1,
                "penalties_current": 1,
                "penalties_historical": 0,
                "litigation_summary": "被执行 0 / 失信 0 / 限高 0 / 开庭 3",
                "risk_flags": "【样例演练】行政处罚(1，近12月 1 / 历史 0)；开庭(3)",
                "has_current_alert": True,
                "has_alert": True,
            },
            {
                "name": "示例华东餐饮运营管理有限公司（样例）",
                "role": "区域运营/供应链子公司",
                "ratio": "100%",
                "dual_verdict": "低风险清洁（当前及历史公开维度均未见异常或涉诉记录）",
                "current_risk_count": 0,
                "historical_risk_count": 0,
                "current_high_risk": False,
                "current_risk_summary": "当前存续及近12月未见新增实质风险",
                "historical_risk_summary": "未检出12个月前历史记录",
                "penalty_count": 0,
                "penalties_current": 0,
                "penalties_historical": 0,
                "litigation_summary": "被执行 0 / 失信 0 / 限高 0 / 开庭 0",
                "risk_flags": "【样例演练】在已查公开记录中未发现行政处罚或高风险司法事项",
                "has_current_alert": False,
                "has_alert": False,
            },
        ]
        if deep_probe_enabled
        else []
    )
    return {
        "dry_run": True,
        "extended_enabled": bool(extended_enabled),
        "deep_probe_enabled": bool(deep_probe_enabled),
        "summary_kpis": {
            "city_cr3_text": "约 58.0%（推算，已返回城市样本内）",
            "province_cr3_text": "约 64.5%（推算，已返回省份样本内）",
            "tier1_plus_new1_share": "约 72.0%（推算）",
            "blank_province_count": 21,
            "brand_count": 2,
            "probed_entities": len(e_probes),
            "parent_branch_total": 42 if deep_probe_enabled else 0,
            "parent_invest_total": 6 if deep_probe_enabled else 0,
            "compliance_alerts": sum(1 for x in e_probes if x["has_alert"]),
            "current_compliance_alerts": sum(1 for x in e_probes if x.get("has_current_alert")),
        },
        "city_tier_penetration": [
            {"tier": "一线城市（北上广深）", "city_count": 3, "store_count": 48, "share_text": "约 42.1%（推算）", "note": "核心高线商圈与品牌势能阵地"},
            {"tier": "新一线城市", "city_count": 4, "store_count": 34, "share_text": "约 29.8%（推算）", "note": "区域中心扩张主引擎"},
            {"tier": "二线及以下城市", "city_count": 3, "store_count": 32, "share_text": "约 28.1%（推算）", "note": "下沉渗透样本参考"},
        ],
        "whitespace_and_density": [
            {"dimension": "高密度堡垒城市（Top 3）", "detail": "【样例演练】广州、深圳、上海（已返回城市样本 CR3 约 58.0% 推算）", "note": "需关注同城门店加密后的客流分流与单店坪效"},
            {"dimension": "省份样本未覆盖区域（潜在空白参考）", "detail": "【样例演练】已返回省份样本外尚有 21 个省级行政区未入榜", "note": "上游分布通常仅返还 Top 样本，未入榜不绝对等同于 0 门店，需以官网门店名录复核"},
        ],
        "brand_format_matrix": [
            {"brand": "示例主力餐饮品牌（样例）", "format": "餐饮 / 现制饮品", "stores": 120, "mall_stores": 78, "mall_ratio": "约 65.0%（推算）", "origin": "广东"},
        ],
        "parent_summary": {"enterprise": subject_name, "branch_total": 42, "invest_total": 6} if deep_probe_enabled else {},
        "entity_probes": e_probes,
        "probe_errors": [],
        "methodology": "【样例演练】基于清洗后品牌与省市独立口径执行城市线级渗透、各自 CR3 集中度、同城密度与空白省份提示及品牌业态矩阵拆解；同步穿透工商与风控记录，区分当前存续/近12月与12月前历史风险。",
    }


def build_store_forensics(
    footprint_model: Mapping[str, Any],
    *,
    probe_result: Optional[Mapping[str, Any]] = None,
    extended_enabled: bool = True,
    deep_probe_enabled: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Compute L3 city-tier penetration, separate city/province CR3, whitespace gaps & brand/format matrix + L4 probe."""
    subject_name = _s(footprint_model.get("subject_name"), "目标主体")
    if dry_run:
        return _build_dry_run_forensics(
            subject_name,
            extended_enabled=extended_enabled,
            deep_probe_enabled=deep_probe_enabled,
        )

    city_stats = list(footprint_model.get("city_stats") or [])
    prov_stats = list(footprint_model.get("province_stats") or [])
    brands = list(footprint_model.get("brands") or [])

    # 1. City-tier penetration & city-sample CR3 (strictly within returned city sample)
    tier_buckets: Dict[str, Dict[str, int]] = {
        "一线城市（北上广深）": {"cities": 0, "stores": 0},
        "新一线城市": {"cities": 0, "stores": 0},
        "二线及以下城市": {"cities": 0, "stores": 0},
    }
    tot_city_stores = sum(int(c.get("value") or 0) for c in city_stats)
    for c in city_stats:
        cn = _norm_city(str(c.get("name") or ""))
        v = int(c.get("value") or 0)
        if cn in _TIER1:
            key = "一线城市（北上广深）"
        elif cn in _NEW_TIER1:
            key = "新一线城市"
        else:
            key = "二线及以下城市"
        tier_buckets[key]["cities"] += 1
        tier_buckets[key]["stores"] += v

    city_tier_penetration: List[Dict[str, Any]] = []
    if tot_city_stores > 0:
        for tier_label, vals in tier_buckets.items():
            share = vals["stores"] / tot_city_stores * 100
            city_tier_penetration.append({
                "tier": tier_label,
                "city_count": vals["cities"],
                "store_count": vals["stores"],
                "share_text": f"约 {share:.1f}%（推算）",
                "note": "基于已返回城市分布样本独立计算",
            })
        t1_n1 = (tier_buckets["一线城市（北上广深）"]["stores"] + tier_buckets["新一线城市"]["stores"]) / tot_city_stores * 100
        t1_n1_text = f"约 {t1_n1:.1f}%（推算）"
    else:
        t1_n1_text = "-"

    city_cr3_text = "-"
    if city_stats and tot_city_stores > 0:
        c_cr3 = sum(int(c.get("value") or 0) for c in city_stats[:3]) / tot_city_stores * 100
        city_cr3_text = f"约 {c_cr3:.1f}%（推算，已返回城市样本内）"

    prov_cr3_text = "-"
    tot_prov_stores = sum(int(p.get("value") or 0) for p in prov_stats)
    if prov_stats and tot_prov_stores > 0:
        p_cr3 = sum(int(p.get("value") or 0) for p in prov_stats[:3]) / tot_prov_stores * 100
        prov_cr3_text = f"约 {p_cr3:.1f}%（推算，已返回省份样本内）"

    # 2. Same-city density vs blank-province whitespace gaps
    whitespace_and_density: List[Dict[str, str]] = []
    if city_stats:
        top3_c = "、".join(f"{c['name']}({c['value']}家)" for c in city_stats[:3])
        whitespace_and_density.append({
            "dimension": "高密度核心城市（Top 3）",
            "detail": f"{top3_c}；已返回城市样本 CR3：{city_cr3_text}",
            "note": "同城高密度区域需关注直营/加盟加密后的单店分流",
        })
    seen_prov_norms = {_norm_prov(str(p.get("name") or "")) for p in prov_stats if p.get("name")}
    blank_provs = [p for p in _MAINLAND_PROVINCES if _norm_prov(p) not in seen_prov_norms]
    if prov_stats:
        preview = "、".join(_norm_prov(p) for p in blank_provs[:10]) + (f" 等 {len(blank_provs)} 省" if len(blank_provs) > 10 else "")
        whitespace_and_density.append({
            "dimension": "未入榜省份（潜在拓展空白参考）",
            "detail": f"已返回 {len(prov_stats)} 省（样本 CR3：{prov_cr3_text}）；未出现在当前省份样本中的大陆省级行政区 {len(blank_provs)} 个（{preview or '无'}）",
            "note": "上游地区分布常为 Top 样本，未入榜不绝对等同于 0 门店，须以官方名录核实",
        })

    # 3. Brand / format matrix
    brand_format_matrix: List[Dict[str, Any]] = []
    for b in brands:
        st_n = _int(b.get("门店数"))
        ml_n = _int(b.get("商场店数"))
        mall_ratio = f"约 {ml_n / st_n * 100:.1f}%（推算）" if (st_n > 0 and b.get("商场店数") not in (None, "", "-")) else "-"
        brand_format_matrix.append({
            "brand": _s(b.get("品牌名称")),
            "format": f"{_s(b.get('一级类别'))} / {_s(b.get('二级类别'))}",
            "stores": st_n if b.get("门店数") not in (None, "", "-") else "-",
            "mall_stores": ml_n if b.get("商场店数") not in (None, "", "-") else "-",
            "mall_ratio": mall_ratio,
            "origin": _s(b.get("起源地")),
        })

    # 4. L4 Brand parent branch/invest + risk probes (strictly empty when deep_probe_enabled=False)
    parent_summary = dict((probe_result or {}).get("parent_summary") or {}) if deep_probe_enabled else {}
    e_probes = list((probe_result or {}).get("entity_probes") or []) if deep_probe_enabled else []
    probe_errors = list((probe_result or {}).get("errors") or []) if deep_probe_enabled else []

    return {
        "dry_run": False,
        "extended_enabled": bool(extended_enabled),
        "deep_probe_enabled": bool(deep_probe_enabled),
        "summary_kpis": {
            "city_cr3_text": city_cr3_text,
            "province_cr3_text": prov_cr3_text,
            "tier1_plus_new1_share": t1_n1_text,
            "blank_province_count": len(blank_provs) if prov_stats else 0,
            "brand_count": len(brand_format_matrix),
            "probed_entities": len(e_probes),
            "parent_branch_total": int(parent_summary.get("branch_total") or 0),
            "parent_invest_total": int(parent_summary.get("invest_total") or 0),
            "compliance_alerts": sum(1 for x in e_probes if x.get("has_alert")),
            "current_compliance_alerts": sum(1 for x in e_probes if x.get("has_current_alert")),
        },
        "city_tier_penetration": city_tier_penetration,
        "whitespace_and_density": whitespace_and_density,
        "brand_format_matrix": brand_format_matrix,
        "parent_summary": parent_summary,
        "entity_probes": e_probes,
        "probe_errors": probe_errors,
        "methodology": "严守城市与省份独立口径，执行城市线级渗透、各自样本 CR3 集中度、同城密度/空白省份提示与品牌商场店结构拆解；开启主体穿透时同步核查品牌母体分支机构/对外投资结构，并对行政处罚与司法涉诉按当前存续/近12个月与12个月前历史记录分别列示。",
    }
