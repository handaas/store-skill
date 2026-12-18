#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into mode-confirmed deliverables.

Enforces the exact V3 mode-specific deliverable matrix for `store-skill`:
  - `brand_compare`: HTML看板 + Word专报 (.docx) + data.json (NO .xlsx / .md / .pdf)
  - `enterprise`:    HTML看板 + Word专报 (.docx) + data.json (NO .xlsx / .md / .pdf)
  - `market`:        HTML看板 + Word专报 (.docx) + Excel台账 (.xlsx) + data.json (NO .md / .pdf)
  - `supply_chain`:  HTML看板 + Word专报 (.docx) + data.json (NO .xlsx / .md / .pdf)

Retires `.md` IM briefs and standalone `.pdf` exports across all 4 modes (`--pdf` is accepted
as a harmless compatibility no-op CLI flag), purges all stale retired files in `output_dir`,
applies institutional reading-flow (`数据洞察` + bottom directly expanded appendix), and
executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Set

from common import json_dumps, print_json
from store_scenarios import detect_store_mode
from v2_visual_kit import (
    enhance_flagship_html,
    sanitize_scope_copy,
)
from verify_gate import verify_directory


DELIVERABLE_MATRIX: Dict[str, Dict[str, bool]] = {
    "brand_compare": {"emit_html": True, "emit_docx": True, "emit_xlsx": False, "emit_md": False, "emit_pdf": False},
    "enterprise": {"emit_html": True, "emit_docx": True, "emit_xlsx": False, "emit_md": False, "emit_pdf": False},
    "market": {"emit_html": True, "emit_docx": True, "emit_xlsx": True, "emit_md": False, "emit_pdf": False},
    "supply_chain": {"emit_html": True, "emit_docx": True, "emit_xlsx": False, "emit_md": False, "emit_pdf": False},
}


def get_deliverable_spec(mode: str) -> Dict[str, bool]:
    key = str(mode or "enterprise").strip().lower()
    return dict(DELIVERABLE_MATRIX.get(key, DELIVERABLE_MATRIX["enterprise"]))


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights, Mapping) and isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


_LEGACY_REPORT_COPY = (
    ('建议设备、耗材及本地服务商优先锁定高客单价（40元+）且具手机/固话线索门店开展精准破冰与重点跟进', '设备、耗材及本地服务商可先联系客单价不低于 40 元且公开了电话的门店，核实采购需求'),
    ("品牌主体分支与时效双轨合规穿透", "品牌分支及处罚和司法记录"),
    ('省市主战场与城市线级渗透格局', '省市门店分布与城市等级'),
    ('用于衡量赛道连锁化程度', '用于比较样本中主要品牌的门店数量占比'),
    ('门店总量反映企业在餐饮赛道的线下布局广度，是品牌影响力与渠道覆盖的直接信号。', '门店数汇总已查到的线下网点。省市分布可用于核对品牌覆盖地区。'),
    ('该赛道并非纯低价走量市场，供应商必须具备大型项目交付资质、资金垫付能力与方案集成实力方可切入主流池。', '涉及大型采购项目时，可结合项目文件核对交付资质、账期和配套要求。'),
    ('对食品接触材料、食材及核心配套供应商具备准入一票否决或备选二供切换提示意义', '涉及食品接触材料、食材或关键配套时，建议核实记录是否仍然有效及涉及产品'),
    ('当前及历史公开维度均未见处罚或涉诉红线', '在已查公开记录中未发现行政处罚或高风险司法事项'),
    ('暂未检出行政处罚或司法红线', '在已查范围内未发现行政处罚或高风险司法事项'),
    ('近12个月高危红线与12个月前历史已结记录', '近12个月新增记录与更早的记录'),
    ('近12个月高危红线与12个月前历史记录', '近12个月新增记录与更早的记录'),
    ('优先核查存在当前红线或近12月新增行政处罚/涉诉动态', '优先核查有当前失信、限高或近12个月新增处罚、涉诉记录'),
    ('抽检供应商高危红线', '抽检中有高风险记录的供应商'),
    ('头部供应商红线预警', '主要供应商当前高风险记录'),
    ('供应链高危红线预警', '供应商高风险记录'),
    ('当前高危红线预警', '当前或近期高风险记录'),
    ('家当前高危红线', '家有当前或近期高风险记录'),
    ('当前失信/限高红线', '当前失信或限高记录'),
    ('当前红线 · 历史隔离', '当前与历史记录'),
    ('当前红线：失信', '当前记录：失信'),
    ('（优先核验红线）', ''),
    ('风险时效双轨分层', '风险记录的时间范围'),
    ('风险时效双轨原则', '处罚和司法记录的时间范围'),
    ('风险时效双轨筛查', '近期和历史记录核查'),
    ('风险时效双轨合规审计', '处罚与司法记录核查'),
    ('风险时效双轨切分', '处罚及司法记录归类'),
    ('主体时效双轨研判', '品牌主体近期与历史记录'),
    ('供应链双轨合规初筛', '供应商司法记录核查'),
    ('风险记录时效双轨隔离（近12月 vs 12月前）', '近期及历史风险记录归类'),
    ('与历史已结双轨筛查', '和较早记录分别核查'),
    ('与历史已结双轨风险筛查', '和较早记录分别核查'),
    ('双轨时效合规核查', '近期和历史记录核查'),
    ('双轨时效核查', '按时间核查'),
    ('双轨合规穿透', '处罚与司法记录核查'),
    ('双轨合规', '处罚及司法记录核查'),
    ('双轨风控', '风险记录核查'),
    ('双轨风险项对照', '近期与历史风险事项对照'),
    ('双轨综合评级', '记录核查结果'),
    ('双轨时效评级', '记录核查结果'),
    ('双轨时效研判', '记录核查结果'),
    ('双轨评级', '记录核查结果'),
    ('时效双轨隔离', '按发生时间归类'),
    ('时效双轨切分', '按发生时间归类'),
    ('历史双轨切分', '历史记录分别列示'),
    ('历史双轨分层', '历史记录分别列示'),
    ('合规双轨对比', '近期与历史合规记录对照'),
    ('母体双轨研判', '品牌主体司法记录摘要'),
    ('双轨穿透核查', '逐家核查'),
    ('双轨风险时效切分', '风险记录的时间范围'),
    ('高风险关注（存在当前存续或近12月实质红线风险）', '已查得当前或近12个月的高风险记录'),
    ('（高危红线）', ''),
    ('当前风险 · 历史风险双轨', '当前与历史记录'),
    ('准入评审应以当期表现为准、避免历史陈案误杀', '准入评审应核对近期记录及实际履约资料'),
)
_REPORT_COPY_FIELDS = {
    'abstract', 'summary', 'executive_summary', 'tag', 'title',
    'subtitle', 'body', 'feature', 'interpretation', 'evidence',
    'topic', 'sentence', 'conclusion', 'label', 'hint',
    'note', 'verdict', 'risk_verdict', 'risk_dual_verdict', 'risk_flags',
    'scope_note', 'summary_text', 'limit', 'data_scope', 'methodology',
    'attention_points', 'attention_text', 'reference_basis', 'pillar', 'dimension',
    'match_type', 'finding', 'action', 'headline', 'summary_line',
    '处理方式', '问题类型', '发现情况', 'layer', 'current_risk_summary', 'historical_risk_summary',
}


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "scenario_mode", "keywordType",
        "schema_version", "report_type", "domain", "kind", "path", "url",
        "key", "tone", "type", "orient",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        if key in _REPORT_COPY_FIELDS:
            for old, new in _LEGACY_REPORT_COPY:
                obj = obj.replace(old, new)
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x, key=key) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v2"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def _purge_stale_deliverables(out_dir: pathlib.Path, keep_paths: Set[pathlib.Path]) -> List[str]:
    """Remove any retired (.md, .pdf, .pptx, retired mode .xlsx, legacy report.html/md) or stale files in out_dir."""
    removed: List[str] = []
    deliverable_suffixes = {".html", ".docx", ".xlsx", ".md", ".pdf", ".pptx"}
    for child in sorted(out_dir.iterdir()):
        if not child.is_file():
            continue
        if child.suffix.lower() not in deliverable_suffixes:
            continue
        if child.resolve() in keep_paths:
            continue
        child.unlink(missing_ok=True)
        removed.append(child.name)
    return removed


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    # emit_pdf is accepted as a harmless no-op under V3 (standalone .pdf retired; Word .docx emitted instead).
    _ = emit_pdf

    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="store-skill", domain_label="线下门店与连锁餐饮")

    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bundle = _clean_v2_bundle(payload)
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, ai_insights)

    from report_evidence import enrich_report
    enrich_report(bundle, "store")

    if bundle.get("data_insights_source") != "ai_override":
        from data_insights_engine import build_data_insights as _build_di
        bundle["data_insights"] = _build_di(bundle)

    mode = detect_store_mode(bundle)
    spec = get_deliverable_spec(mode)

    import compose_report as _domain_entry
    raw_deliverables = list(_domain_entry.generate_deliverables(bundle, out_dir) or [])

    deliverables: List[Dict[str, str]] = []
    emitted_paths: Set[pathlib.Path] = set()
    for item in raw_deliverables:
        p = pathlib.Path(str(item.get("path") or ""))
        if not p.is_file():
            continue
        suf = p.suffix.lower()
        if suf in (".md", ".pdf"):
            p.unlink(missing_ok=True)
            continue
        if suf == ".xlsx" and not spec["emit_xlsx"]:
            p.unlink(missing_ok=True)
            continue
        if suf == ".html":
            raw_html = p.read_text(encoding="utf-8")
            p.write_text(enhance_flagship_html(raw_html, bundle), encoding="utf-8")
        deliverables.append(dict(item))
        emitted_paths.add(p.resolve())

    # Apply institutional Word reading flow (colored top 数据洞察 + clean bottom appendices)
    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    for item in deliverables:
        p = pathlib.Path(str(item.get("path") or ""))
        if p.is_file() and p.suffix.lower() == ".docx":
            _apply_docx_flow(p, bundle)

    data_path = (out_dir / "data.json").resolve()
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    emitted_paths.add(data_path)

    purged_files = _purge_stale_deliverables(out_dir, emitted_paths)

    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from workbook_metric_sheet import add_workbook_metrics
    add_workbook_metrics(deliverables, bundle, sanitize_scope_copy=sanitize_scope_copy)

    from html_report_style import apply_html_style
    apply_html_style(deliverables, bundle)

    from workbook_style import style_deliverables
    style_deliverables(deliverables, bundle)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "scenario_mode": mode,
        "output_dir": str(out_dir),
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "purged_stale_files": purged_files,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into mode-confirmed deliverables.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
