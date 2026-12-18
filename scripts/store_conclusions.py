#!/usr/bin/env python3
"""Executive Conclusion Synthesis Engine for store-skill (Severity x Confidence ranked, sample-gated)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SEV_WEIGHT = {
    "P0红线": 100.0,
    "P0阻断": 100.0,
    "高关注": 86.0,
    "合规核查(控股/管理)": 82.0,
    "合规核查(集团关联)": 74.0,
    "合规核查": 74.0,
    "中关注": 66.0,
    "核心发现": 58.0,
    "样本观察": 48.0,
    "提示参考": 42.0,
}

_PROTECTED_PHRASES = (
    "未提供当事人角色",
    "未按事件去重",
    "跨产品数量不可相加",
    "不代表独立案件数",
    "负面舆情提示",
    "主体未确认",
    "未返回下游行业",
    "不作违法定性",
    "采购侧统计为空，不能据此宣称该企业存在采购需求",
)

_PROTECTED_FEATURES = (
    "司法记录核验",
    "关联投资与司法暴露",
    "扩张活动与司法暴露",
    "扩张活动交叉线索",
    "采购与中标角色区分",
    "负面舆情提示",
)

_GAP_PREFIXES = ("主体解析受阻", "数据缺口", "数据状态", "输入未唯一")

_HEDGE_ONLY_RE = re.compile(
    r"(仅描述|仅表示|仅为|仅说明|仅按|不能据此|不代表|不等同|不直接|不作|不推断|不足以)"
)
_ACTION_RE = re.compile(r"(建议|优先|应当|核查|核验|跟进|重点|立即|纳入|锁定|预警|排查|切入|拓展)")


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _num(v: Any) -> Optional[float]:
    if v in (None, "", "-", "—") or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group(0)) if m else None


def _is_blocked_or_empty(report: Mapping[str, Any]) -> bool:
    subj = report.get("subject") or {}
    ds = report.get("data_source") or {}
    qr = ds.get("quality_report") or {}
    if subj.get("blocked_reason") or subj.get("requires_confirmation") or ds.get("blocked_reason"):
        return True
    if subj.get("resolved") is False:
        return True
    if "populated_sections" in qr and int(qr.get("populated_sections") or 0) == 0:
        return True
    return False


def _pagination_gate(report: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute sample-size gate and truncation status from pagination + data_hygiene."""
    ds = report.get("data_source") or {}
    pag = ds.get("pagination") or {}
    hyg = ds.get("data_hygiene") or {}
    truncated: List[Tuple[str, int, int]] = []
    max_total = 0
    total_fetched = 0
    items = pag.items() if isinstance(pag, Mapping) else []
    for lbl, info in items:
        if not isinstance(info, Mapping):
            continue
        f = int(info.get("fetched") or info.get("count") or 0)
        t = int(info.get("total") or 0)
        total_fetched += f
        max_total = max(max_total, t)
        if t > f and f > 0:
            truncated.append((str(lbl), f, t))
    clean_n = int(hyg.get("clean_records") or hyg.get("clean_rows") or hyg.get("raw_records") or hyg.get("raw_total") or total_fetched or 0)
    small_truncated = any(f < 30 and t > f for _, f, t in truncated)
    return {
        "clean_n": clean_n,
        "max_total": max_total,
        "truncated": truncated,
        "small_truncated": small_truncated,
    }


def _detail_conf(sample_n: int, gate: Mapping[str, Any], *, is_stats: bool = False, is_l4: bool = False) -> Tuple[str, float]:
    if is_l4:
        return "高置信(多维核验)", 1.0
    if is_stats:
        return "高置信(全量统计)", 0.95
    trunc = gate.get("truncated") or []
    if sample_n >= 30:
        return f"中置信(样本{sample_n}条)", 0.85
    if trunc and sample_n > 0:
        lbl, f, t = trunc[0]
        return f"样本观察({f}/{t}条，可扩样复核)", 0.68
    if sample_n > 0:
        return f"样本观察(样本{sample_n}条)", 0.72
    return "线索观察(待补采)", 0.60


def _mk(
    severity: str,
    confidence: str,
    conf_score: float,
    layer: str,
    headline: str,
    evidence: str,
    action: str,
) -> Dict[str, Any]:
    sev = severity.strip() or "核心发现"
    w = _SEV_WEIGHT.get(sev, 52.0) * max(0.5, min(1.0, conf_score))
    act = action.strip().rstrip("。")
    if not act.startswith("建议"):
        act = "建议" + act
    hl = headline.strip().rstrip("。")
    ev = evidence.strip().rstrip("。")
    return {
        "severity": sev,
        "confidence": confidence,
        "score": round(w, 1),
        "layer": layer,
        "headline": hl,
        "evidence": ev,
        "action": act + "。",
        "summary_line": f"【{sev}｜{confidence}】{hl}；{act}。",
    }


def _apply_conclusions(
    report: Dict[str, Any],
    forensics_key: str,
    findings: List[Dict[str, Any]],
    *,
    consolidated_limit_note: str = "",
) -> Dict[str, Any]:
    if not findings:
        return report

    # Deduplicate by headline prefix and rank by severity * confidence
    seen: set[str] = set()
    uniq: List[Dict[str, Any]] = []
    for item in sorted(findings, key=lambda x: (-float(x.get("score") or 0), x.get("headline", ""))):
        key = re.sub(r"\s+", "", item.get("headline", ""))[:26]
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(item)

    top = uniq[:6]
    for idx, item in enumerate(top, 1):
        item["rank"] = idx

    # Store structured conclusions under forensics (never affects quality_report section count)
    core = report.setdefault("core_analysis", {})
    fobj = core.get(forensics_key)
    if isinstance(fobj, dict):
        fobj["synthesized_conclusions"] = top
    else:
        report["synthesized_conclusions"] = top

    # 1. Wire executive_summary: preserve leading gap lines, then Top 5 ranked conclusions
    existing_exec = list(report.get("executive_summary") or [])
    gap_lines = [str(x) for x in existing_exec if any(str(x).startswith(p) for p in _GAP_PREFIXES)]
    new_exec = gap_lines + [c["summary_line"] for c in top[:5]]
    report["executive_summary"] = list(dict.fromkeys(new_exec))

    # 2. Wire insights: prepend actionable forensic insights + retain protected compliance insights
    old_insights = [x for x in (report.get("insights") or []) if isinstance(x, Mapping)]
    protected: List[Dict[str, Any]] = []
    other_informative: List[Dict[str, Any]] = []
    for ins in old_insights:
        feat = str(ins.get("feature") or "")
        blob = f"{feat} {ins.get('evidence', '')} {ins.get('interpretation', '')}"
        if feat in _PROTECTED_FEATURES or any(p in blob for p in _PROTECTED_PHRASES):
            protected.append(dict(ins))
        elif _ACTION_RE.search(str(ins.get("interpretation") or "")) and not _HEDGE_ONLY_RE.search(str(ins.get("interpretation") or "")):
            other_informative.append(dict(ins))

    synth_insights: List[Dict[str, Any]] = [
        {
            "feature": f"[{c['severity']}] {c['layer']}",
            "evidence": f"{c['evidence']}（{c['confidence']}）。",
            "interpretation": f"{c['headline']}；{c['action']}",
        }
        for c in top[:5]
    ]
    report["insights"] = synth_insights + protected + other_informative[:2]

    # 3. Consolidate boundary disclaimer once in caliber.limit
    caliber = report.get("caliber")
    if isinstance(caliber, dict):
        gate = _pagination_gate(report)
        extra_bits: List[str] = []
        if consolidated_limit_note and consolidated_limit_note not in str(caliber.get("limit") or ""):
            extra_bits.append(consolidated_limit_note)
        if gate["small_truncated"]:
            lbl, f, t = gate["truncated"][0]
            gate_txt = f"采样边界提示：{lbl}当前仅采集 {f}/{t} 条，明细级规律标注为「样本观察」，如需全量统计可扩大分页采样范围复核。"
            if "采样边界提示" not in str(caliber.get("limit") or ""):
                extra_bits.append(gate_txt)
        if extra_bits:
            caliber["limit"] = (str(caliber.get("limit") or "").rstrip("；。") + "；" + "；".join(extra_bits)).lstrip("；")

    return report


def _extract_findings(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    core = report.get("core_analysis") or {}
    f = core.get("store_forensics") or {}
    fp = core.get("store_footprint") or {}
    gate = _pagination_gate(report)
    out: List[Dict[str, Any]] = []

    brand_comp = [x for x in (core.get("brand_comparison") or []) if isinstance(x, Mapping)]
    if brand_comp:
        region_sample = bool((report.get("data_source") or {}).get("store_region_sample"))
        count_key = "样本门店数" if region_sample else "线下检索门店数"
        count_suffix = " 家入样门店" if region_sample else " 店"
        conf, cs = _detail_conf(len(brand_comp), gate, is_stats=True)
        comp_txt = "；".join(
            f"「{x.get('品牌名称')}」{int(x.get(count_key) or 0):,}{count_suffix}（均价 {x.get('平均人均消费', '-')}、{x.get('覆盖城市数', '-')}）"
            for x in brand_comp[:4]
        )
        lead = brand_comp[0]
        gap_txt = ""
        if len(brand_comp) >= 2 and not region_sample:
            n0 = int(lead.get("线下检索门店数") or 0)
            n1 = int(brand_comp[1].get("线下检索门店数") or 0)
            if n1 > 0:
                gap_txt = f"，领先品牌规模约为第二名「{brand_comp[1].get('品牌名称')}」的约 {n0 / n1:.2f} 倍"
        out.append(_mk(
            "核心发现", conf, cs, "多品牌线下门店对标",
            f"横向对比 {len(brand_comp)} 个品牌：{comp_txt}{gap_txt}",
            "各品牌独立执行公开线下门店检索与代表样本统计（均价基于已返回非空样本均值）",
            "结合各品牌客单价定位、区域空白省份与商场店密度制定差异化选址与渠道竞品策略",
        ))

    subj = report.get("subject") or {}
    if subj.get("with_contact") and (core.get("offline_records") or []):
        off_rows = list(core.get("offline_records") or [])
        c_hits = sum(1 for r in off_rows if isinstance(r, Mapping) and str(r.get("联系方式可用") or "").startswith("有"))
        conf, cs = _detail_conf(len(off_rows), gate)
        out.append(_mk(
            "核心发现", conf, cs, "本地门店可触达商机筛选",
            f"已按联系方式可用条件导出 {len(off_rows)} 家区域线下门店线索（其中明确含手机/固话标识 {c_hits} 家）",
            f"筛选条件：{subj.get('address') or '全区域'} / {subj.get('category') or subj.get('brand') or '全部类目'}",
            "按商圈与在营状态分级推进电销或地推拜访，外呼前核验店铺最新营业状态",
        ))

    tiers = list(f.get("city_tier_penetration") or [])
    if tiers:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        t_txt = "、".join(f"{t.get('tier')} {t.get('store_count', '-')}店({t.get('share_text', '-')})" for t in tiers[:2])
        out.append(_mk(
            "核心发现", conf, cs, "城市能级渗透结构",
            f"门店城市能级分布：{t_txt}",
            f"独立统计省份与城市两套口径，共涵盖 {len(fp.get('province_stats') or [])} 省 / {len(fp.get('city_stats') or [])} 城样本",
            "对照低渗透能级空白市场制定加盟/直营下沉选址优先级",
        ))

    ws = list(f.get("whitespace_and_density") or [])
    if ws:
        conf, cs = _detail_conf(len(ws), gate, is_stats=True)
        out.append(_mk(
            "核心发现", conf, cs, f"{ws[0].get('dimension', '区域密度与空白市场')}",
            f"{ws[0].get('dimension', '核心区域')}：{ws[0].get('detail', '-')}",
            str(ws[0].get("note") or "-"),
            "结合空间地图重点评估空白省份冷链配套与单店加密后的分流风险",
        ))

    bfm = list(f.get("brand_format_matrix") or [])
    if bfm:
        b0 = bfm[0]
        conf, cs = _detail_conf(len(bfm), gate, is_stats=True)
        out.append(_mk(
            "核心发现", conf, cs, "品牌门店与商场占比结构",
            f"主力品牌「{b0.get('brand')}」（{b0.get('format')}）汇总 {b0.get('stores')} 家门店，其中商场店 {b0.get('mall_stores')} 家（{b0.get('mall_ratio')}）",
            f"母体对外投资 {((f.get('parent_summary') or {}).get('invest_total', 0))} 家关联主体",
            "结合商场店租金敏感度与餐饮共享供应链评估品牌盈利韧性",
        ))

    sups = list(fp.get("catering_suppliers") or fp.get("suppliers") or [])
    if sups:
        conf, cs = _detail_conf(len(sups), gate)
        out.append(_mk(
            "核心发现", conf, cs, "餐饮供应链共享生态",
            f"识别 {len(sups)} 家合作餐饮供应商（代表：{sups[0].get('supplier_name')}，供应 {sups[0].get('category')}）",
            f"同供品牌生态：{sups[0].get('cooperation_note', '-')}",
            "通过共享头部连锁供应商背书评估品控成熟度与同品类供应链拓展切入点",
        ))

    eps = list(f.get("entity_probes") or [])
    dual_top = report.get("risk_dual_track") if isinstance(report.get("risk_dual_track"), Mapping) else {}
    if eps:
        conf, cs = _detail_conf(len(eps), gate, is_l4=True)
        cur_alerts = sum(1 for x in eps if x.get("has_current_alert"))
        hist_only = sum(1 for x in eps if not x.get("current_risk_count") and x.get("historical_risk_count"))
        sev = "高关注" if cur_alerts > 0 else ("中关注" if any(x.get("current_risk_count") for x in eps) else "核心发现")
        verdict_txt = str(dual_top.get("verdict") or "")
        verdict_bit = f"；品牌主体司法记录摘要：{verdict_txt}" if verdict_txt else ""
        out.append(_mk(
            sev, conf, cs, "品牌分支及处罚和司法记录",
            f"核查 {len(eps)} 家品牌母体及子公司：检出当前存续/近12月高危预警 {cur_alerts} 家，仅存12月前历史记录 {hist_only} 家{verdict_bit}",
            "对行政处罚与司法涉诉严格按当前存续/近12个月与12个月前历史记录分别列示，避免陈旧案件误判当前经营状态",
            "优先核查有当前失信、限高或近12个月新增处罚、涉诉记录的区域运营子公司，历史已结案件作背景参考",
        ))
    return out


def synthesize_store_conclusions(report: Dict[str, Any]) -> Dict[str, Any]:
    """Synthesize top ranked, numbered, confidence-tagged, actionable conclusions from L3+L4 forensics."""
    if not isinstance(report, dict) or _is_blocked_or_empty(report):
        return report
    findings = _extract_findings(report)
    if not findings:
        return report
    return _apply_conclusions(
        report,
        "store_forensics",
        findings,
        consolidated_limit_note="所有口径局限与样本边界已统一收口至本附录，结论严格基于已返回客观数据与标注置信度。",
    )
