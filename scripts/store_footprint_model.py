#!/usr/bin/env python3
"""Domain data model for store-skill deliverables (Store Expansion Workbook & Offline China Map HTML)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping


_CITY_TO_PROVINCE = {
    "北京": "北京市", "上海": "上海市", "天津": "天津市", "重庆": "重庆市",
    "广州": "广东省", "深圳": "广东省", "佛山": "广东省", "东莞": "广东省", "珠海": "广东省", "惠州": "广东省", "中山": "广东省",
    "杭州": "浙江省", "宁波": "浙江省", "温州": "浙江省", "嘉兴": "浙江省", "绍兴": "浙江省", "金华": "浙江省",
    "南京": "江苏省", "苏州": "江苏省", "无锡": "江苏省", "常州": "江苏省", "南通": "江苏省", "徐州": "江苏省",
    "成都": "四川省", "绵阳": "四川省", "武汉": "湖北省", "宜昌": "湖北省", "长沙": "湖南省", "株洲": "湖南省",
    "西安": "陕西省", "郑州": "河南省", "洛阳": "河南省", "合肥": "安徽省", "芜湖": "安徽省",
    "福州": "福建省", "厦门": "福建省", "泉州": "福建省", "济南": "山东省", "青岛": "山东省", "烟台": "山东省",
    "沈阳": "辽宁省", "大连": "辽宁省", "哈尔滨": "黑龙江省", "长春": "吉林省",
    "昆明": "云南省", "贵阳": "贵州省", "南宁": "广西壮族自治区", "海口": "海南省", "三亚": "海南省",
    "石家庄": "河北省", "太原": "山西省", "南昌": "江西省", "呼和浩特": "内蒙古自治区",
    "兰州": "甘肃省", "银川": "宁夏回族自治区", "西宁": "青海省", "乌鲁木齐": "新疆维吾尔自治区", "拉萨": "西藏自治区",
}

_PROVINCE_NAMES = [
    "北京市", "天津市", "河北省", "山西省", "内蒙古自治区", "辽宁省", "吉林省", "黑龙江省",
    "上海市", "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省", "河南省",
    "湖北省", "湖南省", "广东省", "广西壮族自治区", "海南省", "重庆市", "四川省",
    "贵州省", "云南省", "西藏自治区", "陕西省", "甘肃省", "青海省", "宁夏回族自治区",
    "新疆维吾尔自治区", "香港特别行政区", "澳门特别行政区", "台湾省",
]


def _int_val(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    text = str(val).replace(",", "").strip()
    m = re.search(r"-?\d+", text)
    if not m:
        return None
    try:
        return int(m.group(0))
    except ValueError:
        return None


def _text(val: Any, default: str = "-") -> str:
    if val is None:
        return default
    t = " ".join(str(val).split())
    return t if t else default


def _infer_province(region_text: str) -> str:
    txt = str(region_text or "").strip()
    if not txt or txt == "-":
        return ""
    for pname in _PROVINCE_NAMES:
        short = re.sub(r"(省|市|壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区)$", "", pname)
        if txt.startswith(pname) or txt.startswith(short):
            return pname
    for city_prefix, pname in _CITY_TO_PROVINCE.items():
        if city_prefix in txt:
            return pname
    return ""


def _parse_supplier_rows(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return []
    items = []
    for k in ("resultList", "supplierList", "list", "items", "data"):
        if isinstance(raw.get(k), list):
            items = raw[k]
            break
    out: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        ind_list = item.get("supplierIndustryList")
        cat_txt = "、".join(_text(x, "") for x in ind_list if _text(x, "")) if isinstance(ind_list, list) and ind_list else _text(item.get("supplyCategory") or item.get("category") or item.get("businessScope"))
        cur_brands = item.get("currentBrandNameList")
        brand_txt = "、".join(_text(x, "") for x in cur_brands if _text(x, "")) if isinstance(cur_brands, list) and cur_brands else _text(item.get("brandName") or item.get("serviceBrand"))
        peer_brands = item.get("supplierBrandNameList")
        if isinstance(peer_brands, list) and peer_brands:
            peer_note = f"同供 {len(peer_brands)} 品牌（如 {'、'.join(_text(x, '') for x in peer_brands[:5])}）"
        else:
            peer_note = _text(item.get("cooperationDesc") or item.get("remark") or "上游关联线索，未核验交易金额")
        reg_txt = _text(item.get("province") or item.get("city") or item.get("address"))
        if reg_txt == "-":
            sup_name = _text(item.get("supplierEnterprise") or item.get("supplierName") or item.get("enterpriseName") or item.get("name"), "")
            inferred = _infer_province(sup_name)
            reg_txt = f"{inferred}（按企业名属地线索）" if inferred else "-"
        out.append({
            "supplier_name": _text(item.get("supplierEnterprise") or item.get("supplierName") or item.get("enterpriseName") or item.get("name")),
            "category": cat_txt or "-",
            "brand": brand_txt or "-",
            "region": reg_txt,
            "cooperation_note": peer_note,
        })
    return out


def build_store_footprint_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Build normalized Store Expansion Footprint, Geo Map, and Catering Supply Chain model."""
    subject = dict(payload.get("subject") or {})
    core = dict(payload.get("core_analysis") or {})
    ds = dict(payload.get("data_source") or {})
    region_sample = bool(ds.get("store_region_sample"))

    mode = _text(subject.get("mode"), "enterprise")
    subject_name = _text(subject.get("enterprise") or subject.get("match_raw"), "目标主体")
    brands = [dict(r) for r in (core.get("brand_records") or []) if isinstance(r, Mapping)]

    # Support both split branch_city_stats/branch_province_stats and legacy combined branch_stats
    city_rows = [dict(r) for r in (core.get("branch_city_stats") or []) if isinstance(r, Mapping)]
    prov_rows = [dict(r) for r in (core.get("branch_province_stats") or []) if isinstance(r, Mapping)]
    for row in core.get("branch_stats") or []:
        if not isinstance(row, Mapping):
            continue
        rtype = str(row.get("地区类型") or "")
        area = _text(row.get("地区"))
        cnt = _text(row.get("门店数量"))
        if "省" in rtype:
            prov_rows.append({"省份": area, "门店数量": cnt})
        else:
            city_rows.append({"城市": area, "门店数量": cnt})

    offline_rows = [dict(r) for r in (core.get("offline_records") or []) if isinstance(r, Mapping)]
    brand_comparison = [dict(r) for r in (core.get("brand_comparison") or []) if isinstance(r, Mapping)]
    supplier_rows = _parse_supplier_rows(core.get("catering_suppliers_raw"))
    metrics = [dict(r) for r in (payload.get("metrics") or []) if isinstance(r, Mapping)]
    insights = [dict(r) for r in (payload.get("insights") or []) if isinstance(r, Mapping)]

    city_stats = []
    for r in city_rows:
        n = _int_val(r.get("门店数量"))
        if n is not None:
            city_stats.append({"name": _text(r.get("城市")), "value": n})

    province_stats = []
    for r in prov_rows:
        n = _int_val(r.get("门店数量"))
        if n is not None:
            province_stats.append({"name": _text(r.get("省份")), "value": n})

    # If search mode has offline_records without branch_province_stats, derive map sample counts strictly from returned regions
    if not province_stats and offline_rows:
        prov_counter: Dict[str, int] = {}
        city_counter: Dict[str, int] = {}
        for r in offline_rows:
            if region_sample and r.get("地址匹配验证") != "按返回地址核对":
                continue
            reg = _text(r.get("实际地区") or r.get("实际地址"), "")
            pname = _infer_province(reg)
            if pname:
                prov_counter[pname] = prov_counter.get(pname, 0) + 1
            for c_pre in _CITY_TO_PROVINCE:
                if c_pre in reg:
                    city_counter[c_pre + "市"] = city_counter.get(c_pre + "市", 0) + 1
                    break
        province_stats = [{"name": k, "value": v} for k, v in sorted(prov_counter.items(), key=lambda kv: kv[1], reverse=True)]
        if not city_stats and city_counter:
            city_stats = [{"name": k, "value": v} for k, v in sorted(city_counter.items(), key=lambda kv: kv[1], reverse=True)]

    total_brands = len(brands)
    sum_brand_stores = sum((_int_val(b.get("门店数")) or 0) for b in brands)
    sum_mall_stores = sum((_int_val(b.get("商场店数")) or 0) for b in brands)

    if brand_comparison:
        leader = brand_comparison[0]
        spends = [float(x["avg_spend_num"]) for x in brand_comparison if x.get("avg_spend_num") is not None]
        spend_range = (
            f"¥{min(spends):.1f}–¥{max(spends):.1f}" if len(spends) >= 2
            else (f"约 ¥{spends[0]:.1f}" if spends else "-")
        )
        kpis = [
            {"label": "横向对比品牌数", "value": f"{len(brand_comparison)} 个", "hint": " vs ".join(str(x.get("品牌名称") or "-") for x in brand_comparison)},
            {"label": "样本平均客单区间", "value": spend_range, "hint": "按各品牌代表样本人均消费均价对比"},
            {"label": "各品牌样本条数" if region_sample else "入样代表性门店",
             "value": f"{len(offline_rows)} {'条' if region_sample else '家'}",
             "hint": "按查询品牌汇总候选样本" if region_sample else "按「所属品牌」分列标注联系方式与商圈"},
            {"label": "样本覆盖省/市", "value": f"{len(province_stats)} 省 / {len(city_stats)} 城", "hint": "按返回门店属地线索汇总"},
        ]
        if not region_sample:
            kpis.insert(1, {"label": "领先品牌门店总量", "value": f"{leader.get('品牌名称')} {int(leader.get('线下检索门店数') or 0):,} 家", "hint": "线下门店检索命中总量首位"})
    else:
        kpis = [
            {"label": "商场店汇总", "value": str(sum_mall_stores) if sum_mall_stores else "-", "hint": "购物中心与商场渠道门店汇总"},
            {"label": "旗下品牌数", "value": str(total_brands) if total_brands else "-", "hint": "已返回餐饮品牌记录数"},
            {"label": "品牌汇总门店数", "value": str(sum_brand_stores) if sum_brand_stores else "-", "hint": "已返回连锁品牌门店数汇总"},
            {"label": "分布城市 / 省份样本", "value": f"{len(city_stats)} 城 / {len(province_stats)} 省", "hint": "城市与省份口径各自独立统计"},
            {"label": "线下检索 / 供应链线索", "value": f"{len(offline_rows)} / {len(supplier_rows)}", "hint": "本次分页返还门店明细与供应商扩展线索"},
        ]

    disclosures: List[str] = [
        "城市门店分布与省份门店分布属于两个独立统计口径，禁止跨口径混合或简单加总计算集中度。",
        "地图仅按本次返回数据的省份/城市字段投影着色，未披露地理坐标或省份的门店不予虚构补点。",
    ]
    if subject.get("with_contact"):
        disclosures.append("已开启联系方式过滤（优先筛选含手机号/固话的线下门店），可用于本地拓展线索核验。")
    if dry_run or ds.get("dry_run"):
        disclosures.append("当前基于样例数据生成，用于校验地图投影与多工作表台账结构。")

    return {
        "subject_name": subject_name,
        "mode": mode,
        "with_contact": bool(subject.get("with_contact")),
        "generated_at": _text(ds.get("generated_at")),
        "dry_run": bool(dry_run or ds.get("dry_run")),
        "kpis": kpis,
        "brands": brands,
        "brand_comparison": brand_comparison,
        "city_stats": sorted(city_stats, key=lambda x: x["value"], reverse=True),
        "province_stats": sorted(province_stats, key=lambda x: x["value"], reverse=True),
        "offline_records": offline_rows,
        "catering_suppliers": supplier_rows,
        "metrics": metrics,
        "insights": insights,
        "disclosures": disclosures,
    }
