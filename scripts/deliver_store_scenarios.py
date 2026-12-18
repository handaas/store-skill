#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for `market` and `supply_chain` store scenarios.

100% self-contained inside `store-skill`:
  1. Flagship Dual-Mode HTML (Interactive Board + offline ECharts SVG + native @media print A4/PDF)
  2. Multi-Sheet Excel Workbook (.xlsx)
  3. Editable Word Report (.docx) with institutional cover & 2x Retina PNG charts
  4. Executive IM Markdown Brief (.md)
"""
from __future__ import annotations

import html
import io
import json
import math
import pathlib
import re
import tempfile
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import risk_time_split
from static_charts import embed_static_charts
from store_scenarios import get_store_scenario_meta, resolve_store_scenario_mode
from v2_visual_kit import (
    V2_ENHANCE_CSS,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

# --------------------------------------------------------------------------- #
# Scenario glossaries & helpers
# --------------------------------------------------------------------------- #

_SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "market": [
        ("全市场客单价四档分层", "通过公开门店人均消费区间参数直接统计在营门店规模，划分为平价(<20元)、大众(20~40元)、精品(40~80元)、高端(80元+)四档，并单独列示未披露客单价池。"),
        ("在营门店活跃口径", "当前公开门店检索仅稳定返回「营业」状态在营门店，上游未披露全量停业/闭店状态明细，因此本报告不推算或虚构闭店率与门店存活率。"),
        ("联系方式可触达率", "全市场口径按具备公开手机号与固话分别统计在营门店总量，样本口径细分为「有手机+固话」「仅手机」「仅固话」「无公开联系方式」，便于制定地推与外呼优先级。"),
        ("核心商圈聚集度", "基于多页入样在营门店中已标注的商圈字段聚合排名；未披露商圈字段的门店不予虚构补点，真实反映核心商业体热度分布。"),
        ("样本品牌集中度（CR3/CR5）", "结合公开品牌字段与规范店名前缀识别连锁品牌与独立单店，在多页入样门店集合内推算头部 3/5 大品牌占比，用于比较样本中主要品牌的门店数量占比。"),
        ("POI 更新时滞", "线下门店开闭与客单价调整在公开平台存在一定收录周期，核心选址与重点客户拜访前建议结合实地踏勘与官方小程序核验。"),
    ],
    "supply_chain": [
        ("风险记录的时间范围", "将目标主体与核心供应商的行政处罚与司法涉诉记录按切分日期严格分为「当前存续/近12个月新增」与「12个月前/已终结历史」（背景参考）。"),
        ("当前或近期高风险记录", "指当前仍在列的失信被执行人、限制高消费令、或近12个月新增行政处罚/被执行记录；涉及食品接触材料、食材或关键配套时，建议核实记录是否仍然有效及涉及产品。"),
        ("共享供应链同行背书", "统计目标企业的合作餐饮供应商同时服务的外部连锁品牌重合频次，重合度越高说明该供应商经多头部连锁品控验证、供应链成熟度越强。"),
        ("品牌商场店占比（推算）", "基于品牌级门店总数与商场店数推算的购物中心渠道依赖度，用于研判连锁品牌的客流结构与租金敏感度。"),
        ("工商分支与终端门店口径区分", "母体登记分支机构（含注销/存续）反映法人组织与区域分公司设立调整，严禁与终端门店闭店率混为一谈；门店分布独立采信连锁品牌省市口径。"),
        ("股权比例原始精度纪律", "对外投资持股比例严格保留公开接口原始有效精度，0% 代表经核查的真实零值，“-”代表公开渠道未披露，不作任意舍入或倒算。"),
    ],
}

_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0, total = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    total++;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? td.textContent.trim().indexOf(sv) >= 0 : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' / ' + total + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '25';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0, total = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row')){
      total++;
      if(window.getComputedStyle(tr).display !== 'none') vis++;
    }
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' / ' + total + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c);
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "-"), quote=True)


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "门店分析")[:40]


def _sec_head(num: str, title: str, sub: str = "", badge: str = "") -> str:
    b_html = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    s_html = f'<p class="bv-sec-sub">{_esc(sanitize_scope_copy(sub))}</p>' if sub else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{s_html}</div>{b_html}</div>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    pts = [str(p).strip() for p in (cf.get("attention_points") or []) if str(p).strip()]
    attn_items = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    attn_block = (
        f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_items}</div></div>'
        if attn_items else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope") or "-")}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis") or "-")}</div></div>'
        '</div>'
        f'{attn_block}</div>'
    )


def _hygiene_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or 0)
    cln_c = int(hyg.get("clean_records") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始核查记录</div><div class="bv-fval">{raw_c:,} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c:,} 条</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重归并拦截</div><div class="bv-fval">{ded_c:,} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">校准/标记异常</div><div class="bv-fval">{ano_c:,} 处</div></div>'
        '</div>'
    )
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(x.get("问题类型") or "数据核查")}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(x.get("发现情况") or "-")}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(x.get("处理方式") or "-")}</div>'
        '</article>'
        for x in (hyg.get("findings_and_actions") or [])
    )
    return f'{funnel}<div class="bv-issue-grid">{cards}</div>'


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, pill_label: str) -> str:
    parts = []
    for c in list(cards)[:4]:
        tone = str(c.get("tone") or "navy")
        cls = f"exec-card tone-{tone}" if tone in ("accent", "warn", "ok", "risk") else "exec-card"
        parts.append(
            f'<article class="{cls}">'
            f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag") or "核心研判")}</span>'
            f'<strong class="exec-title">{_esc(c.get("title") or "")}</strong></div>'
            f'<div class="exec-body">{highlight_conclusion_html(c.get("body") or "")}</div>'
            '</article>'
        )
    return (
        '<section class="exec-strip" id="v2-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(pill_label)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 多维量化核验</span>'
        '</div>'
        f'<div class="exec-grid">{"".join(parts)}</div>'
        '</section>'
    )


def _chart_card(title: str, sub: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub_html = f'<div class="chart-sub">{_esc(sub)}</div>' if sub else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">矢量图表</span></div>'
        f'{sub_html}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _glossary_html(glossary: Sequence[Tuple[str, str]]) -> str:
    items = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(t)}</div><div class="bv-gloss-def">{_esc(d)}</div></div>'
        for t, d in glossary
    )
    return f'<div class="bv-gloss-grid">{items}</div>'


def _html_shell(
    *,
    title: str,
    subject_name: str,
    hero_sub: str,
    hero_pill: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块快速导航"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0f3a6e; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-title-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:21px;letter-spacing:.2px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.9;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.exec-card.tone-risk{{border-left-color:#dc2626;}}
.exec-card.tone-risk .exec-tag{{background:#fee2e2;color:#b91c1c;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:21px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
body.theme-dark .kpi .val{{color:var(--accent);}}
.kpi .hint{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;scroll-margin-top:56px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14.5px;margin-bottom:8px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:305px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-risk{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;}}
{V2_ENHANCE_CSS}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">切换显示主题</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)}（A4 规范打印视图） · 生成日期 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1. HTML Renderers (`market` & `supply_chain`)
# --------------------------------------------------------------------------- #

def render_market_scenario_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("market_stratification") or {}
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    city = str(m.get("city") or "")
    kw = str(m.get("keyword") or m.get("category") or "门店")
    display_name = str(m.get("display_name") or f"{city} · {kw}在营市场")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    tiers: List[Dict[str, Any]] = list(m.get("price_tiers") or [])
    unpriced_cnt = int(m.get("unpriced_count") or 0)
    hubs: List[Dict[str, Any]] = list(m.get("top_hubs") or [])
    brands: List[Dict[str, Any]] = list(m.get("top_brands") or [])
    stores: List[Dict[str, Any]] = list(m.get("store_rows") or [])

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "城市业态格局核心研判"))

    # 01 Caliber
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head("01", "口径与边界", "明确全市场在营价格带聚合、多页商圈采样及停业口径边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Issues & Hygiene
    hyg = m.get("data_hygiene") or {}
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head("02", "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 价格带对账")
        + _hygiene_html(hyg)
        + '</section>'
    )

    # 03 KPI Strip + 4-Tier Price Stratification Table + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">全市场在营门店总量</div><div class="val">{int(kpis.get("total_operating") or 0):,} 家</div><div class="hint">已披露客单价 {int(kpis.get("priced_total") or 0):,} 家（约 {kpis.get("priced_disclosure_pct", 0):.1f}%）</div></div>'
        f'<div class="kpi"><div class="label">第一主流价格带</div><div class="val">{_esc(kpis.get("dominant_tier", "-"))}</div><div class="hint">在营 {int(kpis.get("dominant_tier_count") or 0):,} 家 · 40元+精品高端约 {kpis.get("mid_high_pct", 0):.1f}%</div></div>'
        f'<div class="kpi"><div class="label">全市场手机 / 固话触达</div><div class="val">{int(kpis.get("total_has_mobile") or 0):,} / {int(kpis.get("total_has_phone") or 0):,}</div><div class="hint">手机覆盖约 {kpis.get("mobile_pct") or 0:.1f}% · 固话约 {kpis.get("phone_pct") or 0:.1f}%</div></div>'
        f'<div class="kpi"><div class="label">多页入样门店 / 识别商圈</div><div class="val">{int(kpis.get("sample_count") or 0)} 家 / {int(kpis.get("hub_count") or 0)} 商圈</div><div class="hint">样本品牌 CR3 约 {kpis.get("sample_cr3_pct", 0):.1f}% · CR5 约 {kpis.get("sample_cr5_pct", 0):.1f}%</div></div>'
        '</div>'
    )
    tier_tr_parts = [
        f'<tr><td><strong>{_esc(t["label"])}</strong></td>'
        f'<td>{_esc(t["range_desc"])}</td>'
        f'<td class="num-col">{int(t["count"]):,} 家</td>'
        f'<td><span class="badge">{_esc(t["share_priced_display"])}</span></td>'
        f'<td>{_esc(t["share_all_display"])}</td>'
        f'<td>{_esc(t["rep_preview"])}</td></tr>'
        for t in tiers
    ]
    if unpriced_cnt > 0:
        unp_pct = round(unpriced_cnt / max(1, int(kpis.get("total_operating") or 1)) * 100.0, 1)
        tier_tr_parts.append(
            f'<tr><td><span style="color:var(--muted);font-weight:700;">未披露客单价池</span></td>'
            f'<td>未标注人均消费</td>'
            f'<td class="num-col">{unpriced_cnt:,} 家</td>'
            f'<td>-（不计入已披露分母）</td>'
            f'<td>约 {unp_pct:.1f}%（推算）</td>'
            f'<td style="color:var(--muted);">单独列示对账，不强行分摊入价格带</td></tr>'
        )
    tier_tr = "".join(tier_tr_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无价格带统计记录。</td></tr>'

    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card(f"{city}{kw}四档客单价价格带规模（家）", "基于全市场在营门店人均消费区间直接聚合", charts.get("price_tier_bar") or {})
        + _chart_card("全市场客单价披露与价格带结构", "含四档已披露价格带与未披露客单价池完整对账", charts.get("price_disclosure_pie") or {})
        + _chart_card("核心商圈在营门店聚集度 TOP 12", "基于多页入样门店中已标注商圈字段统计", charts.get("hub_hbar") or {})
        + _chart_card("样本品牌集中度排行 TOP 10", "结合公开品牌字段与店名前缀识别多店品牌", charts.get("brand_hbar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-strat">'
        + _sec_head("03", "全市场客单价价格带分层与核心图表", "全量在营四档价格带、联系方式覆盖与商圈品牌结构可视化", "价格带分层 · 全量聚合")
        + kpi_html
        + '<div class="card-head-row" style="margin-top:14px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>客单价四档价格带与未披露池完整对账表</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'tierTable\',\'价格带分层_{_esc(city)}_{_esc(kw)}.csv\')">导出 CSV</button></div>'
        + '<table id="tierTable"><thead><tr><th>价格带档位</th><th>人均消费区间</th><th>全市场在营门店数</th><th>占已披露价格门店</th><th>占全量在营门店</th><th>档位代表门店示例</th></tr></thead>'
        + f'<tbody>{tier_tr}</tbody></table>'
        + charts_html
        + '</section>'
    )

    # 04 Commercial Hubs & Brand Concentration Tables
    hub_tr = "".join(
        f'<tr><td>{i}</td><td><strong>{_esc(h["hub"])}</strong></td>'
        f'<td class="num-col">{h["count"]} 家</td>'
        f'<td>约 {h["share_sample_pct"]:.1f}%</td>'
        f'<td><span class="badge">{_esc(h["avg_price_display"])}</span></td>'
        f'<td>{_esc(h["contact_rate_display"])}</td>'
        f'<td>{_esc(h["top_brands"])}</td></tr>'
        for i, h in enumerate(hubs, start=1)
    ) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前样本暂未返回有效商圈标注。</td></tr>'

    br_tr = "".join(
        f'<tr><td>{i}</td><td><strong>{_esc(b["brand"])}</strong></td>'
        f'<td><span class="badge">{_esc(b["type_label"])}</span></td>'
        f'<td class="num-col">{b["count"]} 家</td>'
        f'<td>{_esc(b["share_display"])}</td>'
        f'<td>{_esc(b["avg_price_display"])}</td>'
        f'<td>{_esc(b["contact_rate_display"])}</td>'
        f'<td>{_esc(b["top_hubs"])}</td></tr>'
        for i, b in enumerate(brands, start=1)
    ) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">当前样本品牌呈单店分散态势。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-hubs">'
        + _sec_head("04", "核心商圈聚集度与品牌竞争格局", "定位高客单价高密商圈与连锁/独立品牌分布特征", f"样本 CR3 约 {kpis.get('sample_cr3_pct', 0):.1f}%")
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">'
        + f'<span>核心商圈门店聚集度排行（Top {len(hubs)} · 样本口径）</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'hubTable\',\'商圈热度排行_{_esc(city)}_{_esc(kw)}.csv\')">导出 CSV</button></div>'
        + '<table id="hubTable"><thead><tr><th>#</th><th>商圈名称</th><th>入样门店数</th><th>占样本比例</th><th>样本均价</th><th>联系方式可触达</th><th>代表品牌</th></tr></thead>'
        + f'<tbody>{hub_tr}</tbody></table>'
        + '<div class="card-head-row" style="margin-top:18px;"><div class="panel-title" style="margin:0;border:0;padding:0;">'
        + f'<span>样本识别品牌集中度排行（Top {len(brands)}）</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'brandTable\',\'品牌集中度_{_esc(city)}_{_esc(kw)}.csv\')">导出 CSV</button></div>'
        + '<table id="brandTable"><thead><tr><th>#</th><th>品牌名称</th><th>品牌形态</th><th>入样门店</th><th>样本份额(推算)</th><th>样本均价</th><th>联系方式可触达</th><th>核心入驻商圈</th></tr></thead>'
        + f'<tbody>{br_tr}</tbody></table>'
        + '</section>'
    )

    # 05 Filterable Multi-Page Store Outreach Ledger
    st_limit = 25
    st_parts: List[str] = []
    for idx, r in enumerate(stores):
        ec = ' class="row-extra"' if idx >= st_limit else ""
        c_cls = "pill-ok" if r["contact_label"].startswith("有") or r["contact_label"].startswith("仅") else "badge"
        st_parts.append(
            f'<tr{ec}><td><strong>{_esc(r["store_name"])}</strong></td>'
            f'<td><span class="badge">{_esc(r["brand_inferred"])}</span></td>'
            f'<td>{_esc(r["trading_area"])}</td>'
            f'<td>{_esc(r["price_tier"])}</td>'
            f'<td class="num-col">{_esc(r["price_display"])}</td>'
            f'<td><span class="{c_cls}">{_esc(r["contact_label"])}</span></td>'
            f'<td>{_esc(r["category"])}</td>'
            f'<td class="num-col">{_esc(r["rank_display"])}</td></tr>'
        )
    st_tr = "".join(st_parts) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">暂无在营门店明细。</td></tr>'
    tier_opts = "".join(f'<option value="{_esc(t["label"])}">仅看 {_esc(t["label"])}</option>' for t in tiers)
    fold_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(stores)}" data-limit="{st_limit}" '
        f'onclick="toggleFoldRows(\'mktStoreBody\',this)">展开全部 {len(stores)} 条</button>'
        if len(stores) > st_limit else ""
    )
    blocks.append(
        '<section class="card" id="sec-stores">'
        + _sec_head("05", "在营门店拓客明细台账", "支持按价格带、商圈、品牌名称与联系方式实时检索与 CSV 导出", f"共 {len(stores)} 条有效在营样本")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{fold_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'mktStoreTable\',\'在营门店拓客明细_{_esc(city)}_{_esc(kw)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="mktStoreFilter" type="search" placeholder="筛选店名、品牌、商圈或联系方式..." oninput="filterTableRows(\'mktStoreFilter\',\'mktStoreBody\',\'mktTierSel\',3)">'
        + f'<select id="mktTierSel" onchange="filterTableRows(\'mktStoreFilter\',\'mktStoreBody\',\'mktTierSel\',3)"><option value="">全部价格带</option>{tier_opts}<option value="未披露客单价">仅看 未披露客单价</option></select>'
        + f'<span class="cnt-pill" id="mktStoreBody_cnt">当前显示 {min(len(stores), st_limit)} / {len(stores)} 条</span></div>'
        + '<table id="mktStoreTable"><thead><tr><th>门店名称</th><th>识别品牌</th><th>所在商圈</th><th>客单价档位</th><th>人均价格</th><th>联系方式可用</th><th>细分品类</th><th>店铺排名</th></tr></thead>'
        + f'<tbody id="mktStoreBody">{st_tr}</tbody></table>'
        + '</section>'
    )

    # 06 Glossary
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head("06", "指标口径与专业术语注释", "统一解释全市场价格带、在营口径与样本品牌集中度定义", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["market"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-strat", "价格带与图表"),
        ("#sec-hubs", "商圈与品牌"),
        ("#sec-stores", "拓客台账"),
        ("#sec-glossary", "术语注释"),
    ]
    return _html_shell(
        title="城市业态市场格局看板",
        subject_name=display_name,
        hero_sub=f"生成时间：{gen_date} ｜ 数据模式：{'样例演练' if ds.get('dry_run') else '公开在营数据实采'} ｜ 目标范围：{city} · {kw}",
        hero_pill="城市价格带分层与商圈格局",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_supply_chain_scenario_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("supply_chain_audit") or {}
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    ent = str(m.get("subject_name") or (payload.get("subject") or {}).get("enterprise") or "目标企业")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    probes: List[Dict[str, Any]] = list(m.get("compliance_probes") or [])
    suppliers: List[Dict[str, Any]] = list(m.get("suppliers") or [])
    brands: List[Dict[str, Any]] = list(m.get("brands") or [])
    city_stats: List[Dict[str, Any]] = list(m.get("city_stats") or [])
    prov_stats: List[Dict[str, Any]] = list(m.get("province_stats") or [])
    investments: List[Dict[str, Any]] = list(m.get("ent_investments") or [])
    branches: List[Dict[str, Any]] = list(m.get("ent_branches") or [])
    target_dual = m.get("target_risk_dual") or payload.get("risk_dual_track") or {}

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "供应链生态与合规审计核心研判"))

    # 01 Caliber
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head("01", "口径与边界", "明确供应链全量图谱、风险记录的时间范围及门店/工商独立口径", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Issues & Hygiene
    hyg = m.get("data_hygiene") or {}
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head("02", "数据问题发现以及处理方式", str(hyg.get("summary_text") or ""), "透明披露 · 按发生时间归类")
        + _hygiene_html(hyg)
        + '</section>'
    )

    # 03 KPI Strip + Target Dual-Track Risk Card + Target & Top 6 Suppliers Compliance Screening Table
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">旗下品牌 / 门店规模</div><div class="val">{kpis.get("brand_count", 0)} 品牌 / {int(kpis.get("total_brand_stores") or 0):,} 店</div><div class="hint">商场店合计 {int(kpis.get("total_mall_stores") or 0):,} 家</div></div>'
        f'<div class="kpi"><div class="label">合作餐饮供应商规模</div><div class="val">{int(kpis.get("supplier_total") or 0):,} 家</div><div class="hint">覆盖 {kpis.get("supplier_cat_count", 0)} 类供应品类 · 共享 {kpis.get("peer_brand_count", 0)} 个同行品牌</div></div>'
        f'<div class="kpi"><div class="label">主要供应商当前高风险记录</div><div class="val" style="color:{"#dc2626" if kpis.get("redline_suppliers") else "var(--navy)"};">{kpis.get("redline_suppliers", 0)} / {kpis.get("screened_suppliers", 0)} 家</div><div class="hint">当前限高/失信或近12月高危预警 · 一般动态 {kpis.get("cur_watch_suppliers", 0)} 家</div></div>'
        f'<div class="kpi"><div class="label">母体分支 / 对外投资</div><div class="val">{kpis.get("ent_branch_total", 0)} 分支 / {kpis.get("ent_invest_total", 0)} 投资</div><div class="hint">含 {kpis.get("vertical_supply_subs", 0)} 家食品加工/供应链配套主体</div></div>'
        '</div>'
    )
    dual_card_html = risk_time_split.render_risk_dual_track_html(target_dual) if target_dual else ""

    def _vbadge(p: Mapping[str, Any]) -> str:
        v = str(p.get("dual_verdict") or "低风险清洁")
        short_v = v.split("（")[0]
        if p.get("current_high_risk") or "高风险" in v:
            return f'<span class="pill-risk">{_esc(short_v)}</span>'
        if int(p.get("current_risk_count") or 0) > 0 or "中度" in v:
            return f'<span class="pill-warn">{_esc(short_v)}</span>'
        return f'<span class="pill-ok">{_esc(short_v)}</span>'

    probe_tr = "".join(
        f'<tr><td><strong>{_esc(p["name"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(p.get("role"))} · {_esc(p.get("category", "-"))}</div></td>'
        f'<td>{_vbadge(p)}</td>'
        f'<td><strong>{int(p.get("current_risk_count") or 0)} 项</strong><div style="font-size:11.5px;color:var(--ink);">{_esc(p.get("current_risk_summary"))}</div></td>'
        f'<td><strong>{int(p.get("historical_risk_count") or 0)} 项</strong><div style="font-size:11.5px;color:var(--muted);">{_esc(p.get("historical_risk_summary"))}</div></td>'
        f'<td>处罚 {int(p.get("penalty_count") or 0)} 次（近12月 {int(p.get("penalties_current") or 0)} / 历史 {int(p.get("penalties_historical") or 0)}）<div style="font-size:11px;color:var(--muted);">{_esc(p.get("litigation_summary"))}</div></td></tr>'
        for p in probes
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无风控筛查记录。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-compliance">'
        + _sec_head("03", "目标主体与头部供应商处罚与司法记录核查", "严格切分当前存续/近12个月新增记录与更早的记录", "当前与历史记录")
        + kpi_html
        + dual_card_html
        + '<div class="card-head-row" style="margin-top:14px;"><div class="panel-title" style="margin:0;border:0;padding:0;">'
        + f'<span>目标母体与前 {kpis.get("screened_suppliers", 0)} 家核心供应商风险记录核查矩阵</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'compProbeTable\',\'供应链风险记录核查_{_esc(ent)}.csv\')">导出 CSV</button></div>'
        + '<table id="compProbeTable"><thead><tr><th>核查主体与供应角色</th><th>记录核查结果</th><th>当前存续 / 近12月风险（优先核验）</th><th>历史（12月前）风险（背景参考）</th><th>行政处罚与司法画像摘要</th></tr></thead>'
        + f'<tbody>{probe_tr}</tbody></table>'
        + '</section>'
    )

    # 04 4 Charts
    charts_html = (
        '<div class="chart-grid">'
        + _chart_card("合作供应商细分品类分布 TOP 10", f"基于已披露全部 {kpis.get('supplier_total', 0)} 家合作供应商拆分统计", charts.get("supplier_category_hbar") or {})
        + _chart_card("共用供应商最多的前 12 个品牌", "按合作供应商同时服务的其他品牌，统计每个品牌与目标企业共用的供应商家数。", charts.get("peer_brand_hbar") or {})
        + _chart_card("主力品牌门店省份分布 TOP 10", "省份独立口径，与城市统计互不混算", charts.get("province_store_hbar") or {})
        + _chart_card("主体与头部供应商近期与历史风险事项对照", "红柱：当前存续/近12月风险项 ｜ 灰柱：历史已结风险项", charts.get("compliance_dual_bar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-charts">'
        + _sec_head("04", "供应品类、共用供应商与风险记录", "并列展示供应品类、门店省份分布以及近期与历史记录。", "四维可视化")
        + charts_html
        + '</section>'
    )

    # 05 Full Supplier Ecosystem Directory (filterable + foldable + CSV)
    sup_limit = 20
    sup_parts: List[str] = []
    for idx, s in enumerate(suppliers):
        ec = ' class="row-extra"' if idx >= sup_limit else ""
        sup_parts.append(
            f'<tr{ec}><td>{s["rank"]}</td>'
            f'<td><strong>{_esc(s["supplier_name"])}</strong></td>'
            f'<td><span class="badge">{_esc(s["category"])}</span></td>'
            f'<td>{_esc(s["region"])}</td>'
            f'<td class="num-col">{s["peer_brand_count"]} 个</td>'
            f'<td>{_esc(s["peer_brands_preview"])}</td></tr>'
        )
    sup_tr = "".join(sup_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">当前暂未披露合作餐饮供应商记录。</td></tr>'
    cat_opts = "".join(f'<option value="{_esc(c["name"])}">仅看 {_esc(c["name"])}</option>' for c in (m.get("top_supplier_categories") or []))
    sup_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(suppliers)}" data-limit="{sup_limit}" '
        f'onclick="toggleFoldRows(\'supBody\',this)">展开全部 {len(suppliers)} 条</button>'
        if len(suppliers) > sup_limit else ""
    )
    blocks.append(
        '<section class="card" id="sec-suppliers">'
        + _sec_head("05", "合作餐饮供应商名录", "可按品类与关键词筛选，或导出供应商名录 CSV", f"共 {len(suppliers)} 家合作供应商")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{sup_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'supTable\',\'合作供应商全量名录_{_esc(ent)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="supFilter" type="search" placeholder="筛选供应商名称、品类、属地或同行品牌..." oninput="filterTableRows(\'supFilter\',\'supBody\',\'supCatSel\',2)">'
        + f'<select id="supCatSel" onchange="filterTableRows(\'supFilter\',\'supBody\',\'supCatSel\',2)"><option value="">全部供应品类</option>{cat_opts}</select>'
        + f'<span class="cnt-pill" id="supBody_cnt">当前显示 {min(len(suppliers), sup_limit)} / {len(suppliers)} 条</span></div>'
        + '<table id="supTable"><thead><tr><th>#</th><th>供应商企业全称</th><th>供应品类</th><th>属地线索</th><th>同供品牌数</th><th>主要同供连锁品牌</th></tr></thead>'
        + f'<tbody id="supBody">{sup_tr}</tbody></table>'
        + '</section>'
    )

    # 06 Brand Footprint + Corporate Vertical Integration (Investments & Branches)
    br_tr = "".join(
        f'<tr><td><strong>{_esc(b["brand_name"])}</strong></td><td>{_esc(b["category"])}</td><td>{_esc(b["origin"])}</td>'
        f'<td class="num-col">{b["stores"]:,}</td><td class="num-col">{b["mall_stores"]:,}</td><td><span class="badge">{_esc(b["mall_ratio_display"])}</span></td></tr>'
        for b in brands
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无品牌门店记录。</td></tr>'

    inv_tr = "".join(
        f'<tr><td><strong>{_esc(iv["name"])}</strong></td>'
        f'<td><span class="{"pill-ok" if "产业链" in iv["role_tag"] else "badge"}">{_esc(iv["role_tag"])}</span></td>'
        f'<td class="num-col">{_esc(iv["ratio"])}</td>'
        f'<td>{_esc(iv["status"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(iv["found_time"])}</td>'
        f'<td>{_esc(iv["business"])}</td></tr>'
        for iv in investments
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无对外投资披露记录。</td></tr>'

    top_cities_txt = "、".join(f"{c['name']}({c['value']}家)" for c in city_stats[:8]) or "-"
    blocks.append(
        '<section class="card" id="sec-footprint">'
        + _sec_head("06", "旗下品牌门店与对外投资", f"主力品牌核心城市（独立口径）：{top_cities_txt}", f"对外投资 {len(investments)} 家 · 工商分支 {kpis.get('ent_branch_total', 0)} 家")
        + '<div class="panel-title"><span>旗下餐饮品牌矩阵与商场店占比</span></div>'
        + '<table><thead><tr><th>品牌名称</th><th>行业类别</th><th>起源地</th><th>门店总数</th><th>商场店数</th><th>商场店占比(推算)</th></tr></thead>'
        + f'<tbody>{br_tr}</tbody></table>'
        + '<div class="card-head-row" style="margin-top:18px;"><div class="panel-title" style="margin:0;border:0;padding:0;">'
        + f'<span>目标企业对外投资（共 {len(investments)} 家 · 持股比例保留原始精度）</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'invTable\',\'对外投资穿透_{_esc(ent)}.csv\')">导出 CSV</button></div>'
        + '<table id="invTable"><thead><tr><th>被投资企业名称</th><th>投资属性分类</th><th>持股比例</th><th>经营状态</th><th>成立日期</th><th>经营范围摘要</th></tr></thead>'
        + f'<tbody>{inv_tr}</tbody></table>'
        + f'<div style="margin-top:12px;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:8px;font-size:12px;color:var(--muted);">'
        + f'<strong>目标企业登记分支机构：</strong>登记分支机构共 <strong>{kpis.get("ent_branch_total", 0)}</strong> 家（已返回 {len(branches)} 条明细中存续/在营 {kpis.get("branch_active", 0)} 家、注销/关闭 {kpis.get("branch_closed", 0)} 家，完整分支明细详见结构化数据包 data.json）。</div>'
        + '</section>'
    )

    # 07 Glossary
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head("07", "指标口径与专业术语注释", "便于供应链风控、采购准入与投资尽调团队统一口径解读", "术语注释")
        + _glossary_html([
            ("共用供应商", "按公开合作记录统计目标企业与其他餐饮品牌共用的供应商家数。品控和合规情况需查验对应记录。")
            if term == "共享供应链同行背书" else (term, definition)
            for term, definition in _SCENARIO_GLOSSARY["supply_chain"]
        ])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-compliance", "风险记录核查"),
        ("#sec-charts", "生态图表"),
        ("#sec-suppliers", "供应商名录"),
        ("#sec-footprint", "门店与投资"),
        ("#sec-glossary", "术语注释"),
    ]
    return _html_shell(
        title="连锁餐饮供应链与合规审计看板",
        subject_name=ent,
        hero_sub=f"生成时间：{gen_date} ｜ 数据模式：{'样例演练' if ds.get('dry_run') else '公开数据实采'} ｜ 审计范围：{kpis.get('supplier_total', 0)} 家合作供应商 + {kpis.get('screened_entities', 0)} 家风险记录核查主体",
        hero_pill="供应链生态与食安合规审计",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 2. Multi-Sheet Excel Workbooks (`market` & `supply_chain`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_SUB_FILL = PatternFill("solid", fgColor="FF1E4E79")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _xl_banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, sanitize_scope_copy(title)).font = _TITLE_FONT
    ws.cell(2, 1, sanitize_scope_copy(subtitle)).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 22
    return 4


def _xl_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    fill: PatternFill = _NAVY_FILL,
    wrap_cols: Optional[set[int]] = None,
    center_cols: Optional[set[int]] = None,
    empty_msg: str = "当前未返回对应维度记录。",
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 25
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = fill
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, empty_msg)
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 22
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            clean_v = sanitize_scope_copy(val) if isinstance(val, str) else val
            cell = ws.cell(cur, c_i, clean_v if clean_v not in (None, "") else "-")
            cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(str(cell.value), widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(21, min(110, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def _append_caliber_sheet(wb: openpyxl.Workbook, subject_name: str, cf: Mapping[str, Any], hyg: Mapping[str, Any], glossary: Sequence[Tuple[str, str]]) -> None:
    _ = hyg
    attention = re.sub(
        r"(?:在营状态边界：)?(?:公开门店检索稳定覆盖|当前公开门店检索仅稳定返回)"
        r"[^。]*不推算或虚构闭店率与门店存活率。",
        "公开门店资料覆盖在营门店。计算闭店率或门店存活率需要历史停业及闭店明细。",
        str(cf.get("attention_text") or "-"),
    )
    scope = (
        str(cf.get("data_scope") or "-").replace("手机/固话触达总量", "有公开手机号或固话的门店数")
        .replace("全市场聚合维度覆盖在营总量", "按全市在营门店统计门店数")
        .replace("单店明细与商圈/品牌结构基于多页入样", "门店明细、商圈和品牌分布取自")
        .replace("家在营门店及各价格带代表门店汇总", "家在营门店及各价格区间的代表门店")
    )
    basis = str(cf.get("reference_basis") or "-").replace(
        "公开线下门店 POI 在营状态检索、人均消费区间聚合统计、商圈分布与联系方式可用性标识",
        "公开门店名录中的营业状态、人均消费区间、商圈和联系方式",
    )
    attention = (
        attention.replace("手机/固话可触达量", "有公开手机号或固话的门店数")
        .replace("商圈聚集度、品牌 CR3/CR5 及拓客明细表基于多页入样", "商圈分布、品牌 CR3/CR5 和门店明细按样本")
        .replace("家）建模", "家）统计")
        .replace("统计口径分层：", "")
        .replace("为全市场聚合口径", "按全市统计")
        .replace("不强行分摊入四档价格带", "未计入四档价格区间")
        .replace("外呼与拓展合规", "联系方式的使用")
    )
    ws = wb.create_sheet("数据口径与术语注释")
    r = _xl_banner(ws, 3, f"{subject_name} · 数据口径与专业术语注释", "统计范围、资料来源和指标含义")
    ws.cell(r, 1, "一、口径与边界").font = _SEC_FONT
    r = _xl_table(
        ws, r + 1,
        ["口径项", "详细说明", "阅读提示"],
        [
            ["数据范围", sanitize_scope_copy(scope).replace("接口原始精度", "原始披露精度"), "市场总量和明细样本分别统计"],
            ["参考依据", sanitize_scope_copy(basis).replace("接口原始精度", "原始披露精度"), "公开记录"],
            ["需要注意的点", sanitize_scope_copy(attention).replace("接口原始精度", "原始披露精度"), "适用范围"],
        ],
        [20, 56, 30], wrap_cols={2, 3},
    )
    ws.cell(r, 1, "二、指标口径与专业术语注释").font = _SEC_FONT
    glossary_copy = {
        "全市场客单价四档分层": (
            "在营门店价格带",
            "按人均消费分组：不超过20元、超过20元且不超过40元、超过40元且不超过80元、超过80元。未披露人均消费的门店另列。",
        ),
        "在营门店活跃口径": (
            "在营门店统计范围",
            "公开资料覆盖在营门店。计算闭店率或门店存活率需要历史停业及闭店明细。",
        ),
        "联系方式可触达率": (
            "公开联系方式比例",
            "市场总量分别统计有公开手机号和有固话的门店。明细样本区分两类号码均有、仅有一种号码及无公开联系方式。",
        ),
        "核心商圈聚集度": (
            "各商圈样本门店数",
            "按有商圈记录的在营门店样本统计各商圈门店数。缺少商圈记录的门店不计入排名。",
        ),
        "样本品牌集中度（CR3/CR5）": (
            "品牌集中度（CR3/CR5）",
            "根据公开品牌字段和店名识别品牌，计算排名前3及前5品牌的门店数占入样门店总数的比例。",
        ),
    }
    _xl_table(
        ws, r + 1, ["专业术语 / 指标", "统计说明", "分类"],
        [[*glossary_copy.get(t, (t, d)), "术语注释"] for t, d in glossary],
        [26, 62, 16], wrap_cols={2},
    )
    ws.freeze_panes = "A5"


def _market_highlight_row(highlight: Mapping[str, Any]) -> list[str]:
    tag = str(highlight.get("tag") or "-")
    title = str(highlight.get("title") or "-")
    body = str(highlight.get("body") or "-")
    if tag == "选址与口径提示":
        tag = "统计范围"
        title = "价格带用市场总量，商圈与品牌用样本"
        body = body.replace("基于多页入样", "按").replace("家在营门店建模", "家在营门店样本统计")
        body = body.split("因公开渠道仅稳定披露", 1)[0] + "现有资料覆盖在营门店。闭店率和存活率需要历史停业记录。"
    elif tag == "全市场价格带重心":
        tag = "价格带分布"
        title = title.replace("第一主流带", "门店最多的价格带")
        body = body.replace("40元以上精品及高端", "人均消费超过40元的门店").replace("，与平价/大众带（", "。平价及大众门店共 ").replace("）形成清晰双峰分层", "")
    elif tag == "B2B 线索触达效率":
        tag = "联系方式公开情况"
        title = title.replace("手机可触达", "公开手机号")
        body = body.replace("有效联系方式覆盖", "有公开联系方式的门店为").replace("客单价不低于 40 元", "人均消费超过 40 元")
    elif tag == "核心商圈与品牌格局":
        tag = "商圈与品牌分布"
        title = title.replace("，商圈呈现多核集聚", "")
        body = body.replace("头部商圈包括", "样本门店较多的商圈有").replace("头部识别品牌包括", "样本门店较多的品牌有")
    return [tag, title, body]


def build_market_scenario_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("market_stratification") or {}
    ds = payload.get("data_source") or {}
    city = str(m.get("city") or "")
    kw = str(m.get("keyword") or m.get("category") or "门店")
    dname = str(m.get("display_name") or f"{city} · {kw}")
    kpis = m.get("kpis") or {}

    wb = openpyxl.Workbook()
    # Sheet 1: 市场总览与价格带分层
    ws1 = wb.active
    ws1.title = "市场总览与价格带分层"
    r = _xl_banner(ws1, 6, f"{dname} · 门店价格带与样本范围", f"全市场在营门店 {int(kpis.get('total_operating') or 0):,} 家 ｜ 生成时间：{str(ds.get('generated_at') or '')[:10]}")
    ws1.cell(r, 1, "一、在营门店按人均消费分组").font = _SEC_FONT
    tier_rows = [
        [t["label"], t["range_desc"], int(t["count"]), t["share_priced_display"], t["share_all_display"], t["rep_preview"]]
        for t in (m.get("price_tiers") or [])
    ]
    unp = int(m.get("unpriced_count") or 0)
    if unp > 0:
        tier_rows.append(["未披露人均消费", "未标注人均消费", unp, "-（不计入已披露分母）", f"约 {unp / max(1, int(kpis.get('total_operating') or 1)) * 100:.1f}%（推算）", "—"])
    r = _xl_table(ws1, r + 1, ["价格带档位", "人均消费区间", "全市场在营门店数", "占已披露价格门店", "占全部在营门店", "代表门店示例"], tier_rows, [20, 18, 18, 22, 20, 44], wrap_cols={6}, center_cols={2, 4, 5})
    ws1.cell(r, 1, "二、门店价格、商圈及联系方式").font = _SEC_FONT
    _xl_table(ws1, r + 1, ["事项", "主要发现", "统计说明"], [_market_highlight_row(c) for c in (m.get("executive_highlights") or [])], [22, 30, 66], fill=_SUB_FILL, wrap_cols={2, 3})
    ws1.freeze_panes = "A6"

    # Sheet 2: 商圈聚集与品牌集中度
    ws2 = wb.create_sheet("商圈聚集与品牌集中度")
    r2 = _xl_banner(ws2, 7, f"{dname} · 商圈分布与品牌集中度", f"样本包含{kpis.get('sample_count', 0)} 家在营门店（CR3 约 {kpis.get('sample_cr3_pct', 0):.1f}%）")
    ws2.cell(r2, 1, "一、入样门店最多的15个商圈").font = _SEC_FONT
    r2 = _xl_table(
        ws2, r2 + 1,
        ["排名", "商圈名称", "入样门店数", "占样本比例(%)", "样本均价", "公开联系方式占比", "代表品牌"],
        [[i, h["hub"], h["count"], h["share_sample_pct"], h["avg_price_display"], h["contact_rate_display"], h["top_brands"]] for i, h in enumerate(m.get("top_hubs") or [], start=1)],
        [8, 22, 14, 15, 14, 22, 42], wrap_cols={7}, center_cols={1, 5},
    )
    ws2.cell(r2, 1, "二、入样门店最多的12个品牌").font = _SEC_FONT
    _xl_table(
        ws2, r2 + 1,
        ["排名", "品牌名称", "品牌形态", "入样门店数", "样本份额(推算)", "样本均价", "核心入驻商圈"],
        [
            [
                i, b["brand"], "主要连锁品牌" if b["type_label"] == "头部/知名连锁" else b["type_label"],
                b["count"], b["share_display"], b["avg_price_display"], b["top_hubs"],
            ]
            for i, b in enumerate(m.get("top_brands") or [], start=1)
        ],
        [8, 24, 16, 14, 18, 14, 42], fill=_SUB_FILL, wrap_cols={7}, center_cols={1, 3, 6},
    )
    ws2.freeze_panes = "A5"

    # Sheet 3: 各价格带代表门店
    ws3 = wb.create_sheet("各价格带代表门店")
    r3 = _xl_banner(ws3, 7, f"{dname} · 各价格带代表门店", "按人均消费分组，列出在营门店样本")
    _xl_table(
        ws3, r3,
        ["价格带档位", "门店名称", "识别品牌", "所在商圈", "人均价格", "联系方式可用", "细分品类"],
        [[x.get("tier_label"), x.get("store_name"), x.get("brand_inferred"), x.get("trading_area"), x.get("price_display"), x.get("contact_label"), x.get("category")] for x in (m.get("tier_rep_rows") or [])],
        [18, 34, 18, 16, 12, 16, 20], wrap_cols={2}, center_cols={1, 5, 6},
    )
    ws3.freeze_panes = "A5"

    # Sheet 4: 在营门店明细 (Full multi-page rows)
    ws4 = wb.create_sheet("在营门店明细")
    stores = list(m.get("store_rows") or [])
    r4 = _xl_banner(ws4, 8, f"{dname} · 在营门店明细", f"共 {len(stores)} 家入样门店，列出商圈、人均消费和联系方式是否公开")
    _xl_table(
        ws4, r4,
        ["门店名称", "识别品牌", "所在商圈", "客单价档位", "人均价格", "联系方式可用", "细分品类", "店铺排名"],
        [[x["store_name"], x["brand_inferred"], x["trading_area"], x["price_tier"], x["price_display"], x["contact_label"], x["category"], x["rank_display"]] for x in stores],
        [34, 18, 16, 18, 12, 16, 20, 12], wrap_cols={1}, center_cols={4, 5, 6, 8},
    )
    ws4.freeze_panes = "A5"

    # Sheet 5: 数据口径与清洗说明
    _append_caliber_sheet(wb, dname, m.get("caliber_formal") or {}, m.get("data_hygiene") or {}, _SCENARIO_GLOSSARY["market"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_supply_chain_scenario_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("supply_chain_audit") or {}
    ds = payload.get("data_source") or {}
    ent = str(m.get("subject_name") or "目标企业")
    kpis = m.get("kpis") or {}

    wb = openpyxl.Workbook()
    # Sheet 1: 供应商与食品安全记录概况
    ws1 = wb.active
    ws1.title = "供应商与食品安全记录概况"
    r = _xl_banner(ws1, 3, f"{ent} · 连锁餐饮供应商与食品安全记录概况", f"合作供应商 {kpis.get('supplier_total', 0)} 家 ｜ 抽检风险记录核查主体 {kpis.get('screened_entities', 0)} 家 ｜ 生成时间：{str(ds.get('generated_at') or '')[:10]}")
    ws1.cell(r, 1, "一、主要指标").font = _SEC_FONT
    r = _xl_table(ws1, r + 1, ["指标名称", "数值", "口径说明"], [[x.get("label"), x.get("value"), x.get("hint")] for x in (payload.get("metrics") or [])], [24, 28, 56], wrap_cols={2, 3})
    ws1.cell(r, 1, "二、供应关系与食品安全记录").font = _SEC_FONT
    _xl_table(ws1, r + 1, ["事项", "主要发现", "相关记录与建议"], [[c.get("tag"), c.get("title"), c.get("body")] for c in (m.get("executive_highlights") or [])], [22, 32, 64], fill=_SUB_FILL, wrap_cols={2, 3})
    ws1.freeze_panes = "A6"

    # Sheet 2: 主体与核心供应商风险记录核查
    ws2 = wb.create_sheet("主体与核心供应商风险记录核查")
    r2 = _xl_banner(ws2, 8, f"{ent} · 目标主体与头部供应商近期和历史记录核查", "分别列出当前存续、近12个月新增及较早已结记录")
    _xl_table(
        ws2, r2,
        ["核查主体", "角色定位", "供应品类", "记录核查结果", "当前存续/近12月风险", "历史(12月前)风险", "行政处罚(近12月/累计)", "司法记录摘要"],
        [
            [
                p["name"], p.get("role"), p.get("category", "-"), p.get("dual_verdict"),
                p.get("current_risk_summary"), p.get("historical_risk_summary"),
                f"{p.get('penalties_current', 0)} / {p.get('penalty_count', 0)}", p.get("litigation_summary"),
            ]
            for p in (m.get("compliance_probes") or [])
        ],
        [30, 16, 20, 24, 34, 34, 18, 30], wrap_cols={1, 4, 5, 6, 8}, center_cols={2, 7},
    )
    ws2.freeze_panes = "A5"

    # Sheet 3: 合作供应商名录
    ws3 = wb.create_sheet("合作供应商名录")
    sups = list(m.get("suppliers") or [])
    r3 = _xl_banner(ws3, 6, f"{ent} · 餐饮合作供应商名录（共 {len(sups)} 家）", "列出供应品类、地区及供应商同时服务的品牌")
    _xl_table(
        ws3, r3,
        ["序号", "供应商企业全称", "供应品类", "所在地区", "同供品牌数", "同时服务的连锁品牌"],
        [[s["rank"], s["supplier_name"], s["category"], s["region"], s["peer_brand_count"], s["peer_brands_preview"]] for s in sups],
        [8, 34, 24, 16, 12, 52], wrap_cols={2, 3, 6}, center_cols={1, 4, 5},
    )
    ws3.freeze_panes = "A5"

    # Sheet 4: 品牌门店与省市分布
    ws4 = wb.create_sheet("品牌门店与省市分布")
    r4 = _xl_banner(ws4, 6, f"{ent} · 旗下品牌及门店省市分布", "城市和省份的集中度按各自的门店数计算")
    ws4.cell(r4, 1, "一、旗下品牌与商场店占比").font = _SEC_FONT
    r4 = _xl_table(
        ws4, r4 + 1,
        ["品牌名称", "行业类别", "起源地", "门店总数", "商场店数", "商场店占比(推算)"],
        [[b["brand_name"], b["category"], b["origin"], b["stores"], b["mall_stores"], b["mall_ratio_display"]] for b in (m.get("brands") or [])],
        [24, 20, 14, 14, 14, 20], center_cols={3, 6},
    )
    ws4.cell(r4, 1, "二、主力品牌省份分布（独立口径）").font = _SEC_FONT
    r4 = _xl_table(ws4, r4 + 1, ["省份", "门店数量", "统计口径"], [[p["name"], p["value"], "省份独立统计样本"] for p in (m.get("province_stats") or [])], [22, 14, 30], fill=_SUB_FILL)
    ws4.cell(r4, 1, "三、主力品牌城市分布（独立口径）").font = _SEC_FONT
    _xl_table(ws4, r4 + 1, ["城市", "门店数量", "统计口径"], [[c["name"], c["value"], "城市独立统计样本"] for c in (m.get("city_stats") or [])], [22, 14, 30], fill=_SUB_FILL)
    ws4.freeze_panes = "A5"

    # Sheet 5: 分支机构与对外投资
    ws5 = wb.create_sheet("分支机构与对外投资")
    r5 = _xl_banner(ws5, 6, f"{ent} · 母公司对外投资及登记分支机构", f"登记分支 {kpis.get('ent_branch_total', 0)} 家 ｜ 对外投资 {kpis.get('ent_invest_total', 0)} 家")
    ws5.cell(r5, 1, "一、对外投资企业").font = _SEC_FONT
    r5 = _xl_table(
        ws5, r5 + 1,
        ["被投资企业名称", "投资属性", "持股比例", "经营状态", "成立日期", "经营范围摘要"],
        [[iv["name"], iv["role_tag"], iv["ratio"], iv["status"], iv["found_time"], iv["business"]] for iv in (m.get("ent_investments") or [])],
        [32, 18, 16, 20, 14, 48], wrap_cols={1, 4, 6}, center_cols={2, 3, 5},
    )
    ws5.cell(r5, 1, "二、母体工商分支机构明细（非终端门店闭店率口径）").font = _SEC_FONT
    _xl_table(
        ws5, r5 + 1,
        ["分支机构名称", "登记状态", "成立日期", "城市", "登记地址", "登记机关"],
        [[b["name"], b["status"], b["found_time"], b["city"], b["address"], b["authority"]] for b in (m.get("ent_branches") or [])],
        [34, 14, 14, 14, 38, 24], fill=_SUB_FILL, wrap_cols={1, 5, 6}, center_cols={2, 3, 4},
    )
    ws5.freeze_panes = "A5"

    # Sheet 6: 数据口径与清洗说明
    _append_caliber_sheet(wb, ent, m.get("caliber_formal") or {}, m.get("data_hygiene") or {}, _SCENARIO_GLOSSARY["supply_chain"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word Report (.docx) with Institutional Cover & 2x Retina Charts
# --------------------------------------------------------------------------- #

_D_NAVY = "0B3768"
_D_ACCENT = "0369A1"
_D_INK = "0F172A"
_D_MUTED = "64748B"
_D_RISK = "B91C1C"
_D_WARN = "B45309"
_D_UP = "047857"
_D_TONES = {
    "navy": (_D_NAVY, "E8F1FA"),
    "accent": (_D_ACCENT, "E8F1FA"),
    "warn": (_D_WARN, "FEF3C7"),
    "risk": (_D_RISK, "FEE2E2"),
    "ok": (_D_UP, "ECFDF5"),
}


def _d_style_run(run, *, size: float = 9.0, bold: bool = False, color: str = _D_INK) -> None:
    run.font.name = "PingFang SC"
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), "PingFang SC")
    r_fonts.set(qn("w:hAnsi"), "PingFang SC")
    r_fonts.set(qn("w:eastAsia"), "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _d_shade(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    tc_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'))


def _d_margins(cell, *, top: int = 70, bottom: int = 70, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        n = OxmlElement(f"w:{side}")
        n.set(qn("w:w"), str(val))
        n.set(qn("w:type"), "dxa")
        tc_mar.append(n)
    tc_pr.append(tc_mar)


def _d_borders(table, border_hex: str = "CBD5E1", top_bot_hex: str = _D_NAVY) -> None:
    tbl_pr = table._tbl.tblPr
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    tbl_pr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{top_bot_hex}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{top_bot_hex}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_hex}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{border_hex}"/>'
        '</w:tblBorders>'
    ))


def _d_section_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _d_style_run(p.add_run(sanitize_scope_copy(title)), size=11.5, bold=True, color=_D_NAVY)
    p._p.get_or_add_pPr().append(parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_D_NAVY}"/></w:pBdr>'
    ))
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        sp.paragraph_format.keep_with_next = True
        _d_style_run(sp.add_run(sanitize_scope_copy(subtitle)), size=8.5, color=_D_MUTED)


def _d_sub_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    _d_style_run(p.add_run(sanitize_scope_copy(title).replace("［", "【").replace("］", "】")), size=10.0, bold=True, color=_D_NAVY)
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(3)
        sp.paragraph_format.keep_with_next = True
        _d_style_run(sp.add_run(sanitize_scope_copy(subtitle).replace("［", "【").replace("］", "】")), size=8.2, color=_D_MUTED)


def _d_callout(doc: docx.Document, title: str, body: str, tone: str = "navy") -> None:
    bd, bg = _D_TONES.get(tone, _D_TONES["navy"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.0)
    _d_shade(cell, bg)
    _d_margins(cell, top=85, bottom=85, left=130, right=110)
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_pr.append(parse_xml(
        f'<w:tcBorders {nsdecls("w")}>'
        f'<w:left w:val="single" w:sz="20" w:space="0" w:color="{bd}"/>'
        '<w:top w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/>'
        '</w:tcBorders>'
    ))
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    _d_style_run(p.add_run(sanitize_scope_copy(title)), size=9.5, bold=True, color=bd)
    bp = cell.add_paragraph()
    bp.paragraph_format.space_before = Pt(1)
    bp.paragraph_format.space_after = Pt(0)
    _d_style_run(bp.add_run(sanitize_scope_copy(body)), size=8.8, color=_D_INK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _d_table(doc: docx.Document, headers: Sequence[str], rows: Sequence[Sequence[Any]], widths_cm: Sequence[float]) -> None:
    tbl = doc.add_table(rows=1 + max(1, len(rows)), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _d_borders(tbl)
    for c_i, (h, w) in enumerate(zip(headers, widths_cm)):
        cell = tbl.cell(0, c_i)
        cell.width = Cm(w)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _d_shade(cell, _D_NAVY)
        _d_margins(cell, top=65, bottom=65, left=80, right=80)
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _d_style_run(p.add_run(str(h)), size=8.5, bold=True, color="FFFFFF")
    data_rows = list(rows) if rows else [["暂无对应维度数据"] + ["-"] * (len(headers) - 1)]
    for r_i, row in enumerate(data_rows, start=1):
        bg = "F8FBFF" if r_i % 2 == 0 else "FFFFFF"
        for c_i, (val, w) in enumerate(zip(row, widths_cm)):
            cell = tbl.cell(r_i, c_i)
            cell.width = Cm(w)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            _d_shade(cell, bg)
            _d_margins(cell, top=55, bottom=55, left=80, right=80)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            txt = sanitize_scope_copy(val if val not in (None, "") else "-").replace("［", "【").replace("］", "】")
            _d_style_run(p.add_run(txt), size=8.3, bold=(c_i == 0), color=_D_INK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _extract_echarts_svgs(cockpit_html: str) -> List[Tuple[str, str, str]]:
    """Extract (id, title, svg_string) tuples from embedded static ECharts chart cards."""
    out: List[Tuple[str, str, str]] = []
    pattern = re.compile(
        r'<div class="chart-card">\s*<div class="panel-title"><span>([^<]+)</span>.*?<div class="chart-static">(<svg\b.*?</svg>)</div>',
        flags=re.S | re.I,
    )
    for idx, m in enumerate(pattern.finditer(cockpit_html), start=1):
        title = html.unescape(m.group(1)).strip()
        svg = m.group(2)
        out.append((f"fig_{idx}", title, svg))
    return out


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs_to_png(items: Sequence[Tuple[str, str, str]]) -> Dict[str, bytes]:
    """Rasterize SVGs to crisp 2x Retina PNG bytes in one headless Chromium pass."""
    if not items:
        return {}
    blocks = "".join(
        f'<div class="shot" id="{cid}" style="width:984px;height:310px;background:#ffffff;padding:6px;">{svg}</div>'
        for cid, _t, svg in items
    )
    page_html = f'<!doctype html><html><head><meta charset="utf-8"><style>body{{margin:0;background:#fff;}}.shot svg{{width:100%;height:100%;display:block;}}</style></head><body>{blocks}</body></html>'
    png_map: Dict[str, bytes] = {}
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(page_html)
        tmp_path = pathlib.Path(tf.name)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            ctx = browser.new_context(viewport={"width": 1060, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            page.goto(f"file://{tmp_path.resolve()}", wait_until="load")
            page.wait_for_timeout(200)
            for cid, _t, _s in items:
                el = page.query_selector(f"#{cid}")
                if el:
                    png_map[cid] = el.screenshot(type="png")
            browser.close()
    except Exception:
        return {}
    finally:
        tmp_path.unlink(missing_ok=True)
    return png_map


def _add_cover(doc: docx.Document, *, subject_name: str, report_title: str, cover_tag: str, gen_date: str, is_dry: bool, kpi_summary: Sequence[Tuple[str, str]]) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    c = tbl.cell(0, 0)
    c.width = Cm(17.0)
    _d_shade(c, "0B2545")
    _d_margins(c, top=360, bottom=360, left=260, right=260)
    p0 = c.paragraphs[0]
    p0.paragraph_format.space_after = Pt(10)
    _d_style_run(p0.add_run(f"{cover_tag}  ｜  {'样例演练' if is_dry else '公开数据实采'}"), size=9.5, bold=True, color="E2C17A")
    p1 = c.add_paragraph()
    p1.paragraph_format.space_after = Pt(8)
    _d_style_run(p1.add_run(subject_name), size=20.0, bold=True, color="FFFFFF")
    p2 = c.add_paragraph()
    p2.paragraph_format.space_after = Pt(14)
    _d_style_run(p2.add_run(report_title), size=13.5, bold=True, color="93C5FD")
    p3 = c.add_paragraph()
    p3.paragraph_format.space_after = Pt(0)
    _d_style_run(p3.add_run(f"生成日期：{gen_date}  ｜  多维量化核验  ｜  专项决策报告"), size=9.0, color="CBD5E1")

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(12)
    sp.paragraph_format.space_after = Pt(6)
    _d_style_run(sp.add_run("核心量化指标一览"), size=10.5, bold=True, color=_D_NAVY)
    _d_table(doc, ["核心指标", "实测结果"], list(kpi_summary), [6.0, 11.0])
    doc.add_page_break()


def build_store_scenario_docx(payload: Mapping[str, Any], output_path: pathlib.Path, *, cockpit_html: str) -> pathlib.Path:
    mode = resolve_store_scenario_mode(payload)
    meta = get_store_scenario_meta(mode)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    is_dry = bool(ds.get("dry_run"))

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)
    sec0.different_first_page_header_footer = True

    svg_items = _extract_echarts_svgs(cockpit_html)
    png_map = _rasterize_svgs_to_png(svg_items)

    kpi_pairs = [(str(x.get("label") or "-"), f"{x.get('value', '-')}（{x.get('hint', '')}）") for x in (payload.get("metrics") or [])[:6]]

    if mode == "market":
        m = core.get("market_stratification") or {}
        dname = str(m.get("display_name") or "城市业态在营市场")
        cf = m.get("caliber_formal") or {}
        kpis = m.get("kpis") or {}
        hubs = list(m.get("top_hubs") or [])
        brands = list(m.get("top_brands") or [])
        stores = list(m.get("store_rows") or [])
        _add_cover(doc, subject_name=dname, report_title=meta["docx_prefix"], cover_tag=meta["cover_tag"], gen_date=gen_date, is_dry=is_dry, kpi_summary=kpi_pairs)
        _d_style_run(sec0.header.paragraphs[0].add_run(f"{dname} · {meta['docx_prefix']}"), size=8.0, color=_D_MUTED)

        # Ch1: 全市场客单价四档价格带分层与四维可视化图谱
        _d_section_heading(doc, "一、全市场客单价四档价格带分层与四维可视化图谱", "全市场在营口径聚合四档价格带，未披露客单价池单独对账并配套四维图表")
        _d_sub_heading(doc, "1.1 客单价四档价格带与未披露池完整对账表")
        t_rows = [
            [
                t["label"],
                t["range_desc"],
                f"{int(t['count']):,} 家",
                t["share_priced_display"],
                t.get("share_all_display", "-"),
                t["rep_preview"],
            ]
            for t in (m.get("price_tiers") or [])
        ]
        if int(m.get("unpriced_count") or 0) > 0:
            unp_cnt = int(m["unpriced_count"])
            unp_pct = round(unp_cnt / max(1, int(kpis.get("total_operating") or 1)) * 100.0, 1)
            t_rows.append(["未披露客单价池", "未标注", f"{unp_cnt:,} 家", "-（单独列示）", f"约 {unp_pct:.1f}%（推算）", "单独列示对账，不强行分摊入价格带"])
        _d_table(doc, ["价格带档位", "消费区间", "全市场在营门店", "占已披露价格门店", "占全量在营门店", "代表门店"], t_rows, [2.5, 1.9, 2.2, 2.6, 2.5, 5.3])

        for idx, (cid, ctitle, _svg) in enumerate(svg_items, start=1):
            if png_map.get(cid):
                p_fig = doc.add_paragraph()
                p_fig.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_fig.paragraph_format.keep_with_next = True
                p_fig.add_run().add_picture(io.BytesIO(png_map[cid]), width=Cm(15.6))
                cap = doc.add_paragraph()
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cap.paragraph_format.space_after = Pt(6)
                _d_style_run(cap.add_run(f"图 {idx}：{ctitle}"), size=8.5, color=_D_MUTED)

        # Ch2: 核心商圈聚集度（Top 15）与样本品牌竞争格局（Top 12）
        hub_n = min(15, len(hubs))
        br_n = min(12, len(brands))
        _d_section_heading(doc, f"二、核心商圈聚集度（Top {hub_n or 15}）与样本品牌竞争格局（Top {br_n or 12}）", f"基于多页入样在营门店汇总｜样本 CR3 约 {float(kpis.get('sample_cr3_pct') or 0):.1f}% · CR5 约 {float(kpis.get('sample_cr5_pct') or 0):.1f}%")
        _d_sub_heading(doc, f"2.1 核心商圈在营门店聚集度排行（Top {hub_n} · 样本口径）")
        _d_table(
            doc,
            ["#", "商圈名称", "入样门店", "占样本比例", "样本均价", "联系方式可触达", "代表品牌"],
            [
                [
                    str(i),
                    h["hub"],
                    f"{h['count']} 家",
                    f"约 {float(h.get('share_sample_pct') or 0):.1f}%",
                    h["avg_price_display"],
                    h["contact_rate_display"],
                    h["top_brands"],
                ]
                for i, h in enumerate(hubs[:15], start=1)
            ],
            [0.9, 2.5, 1.6, 1.8, 1.8, 2.7, 5.7],
        )
        _d_sub_heading(doc, f"2.2 样本识别品牌集中度排行（Top {br_n}）")
        _d_table(
            doc,
            ["#", "品牌名称", "品牌形态", "入样门店", "样本份额", "样本均价", "联系方式可触达", "核心入驻商圈"],
            [
                [
                    str(i),
                    b["brand"],
                    b["type_label"],
                    f"{b['count']} 家",
                    b["share_display"],
                    b.get("avg_price_display", "-"),
                    b.get("contact_rate_display", "-"),
                    b["top_hubs"],
                ]
                for i, b in enumerate(brands[:12], start=1)
            ],
            [0.8, 2.6, 2.0, 1.4, 2.2, 1.6, 2.4, 4.0],
        )

        # Ch3: 在营门店拓客代表明细名录（精选前 40 / 共 265 家）
        if stores:
            show_n = min(40, len(stores))
            scope_lbl = f"精选前 {show_n} / 共 {len(stores)} 家" if len(stores) > show_n else f"全量 {len(stores)} 家"
            _d_section_heading(doc, f"三、在营门店拓客代表明细名录（{scope_lbl}，含电话可触达标记与客单价）", "展示代表性在营门店的品牌归属、商圈分布、价格带与联系方式触达状态")
            _d_table(
                doc,
                ["#", "门店名称", "识别品牌", "所在商圈", "客单价档位", "人均价格", "联系方式可用", "细分品类"],
                [
                    [
                        str(idx),
                        r.get("store_name", "-"),
                        r.get("brand_inferred", "-"),
                        r.get("trading_area", "-"),
                        r.get("price_tier", "-"),
                        r.get("price_display", "-"),
                        r.get("contact_label", "-"),
                        r.get("category", "-"),
                    ]
                    for idx, r in enumerate(stores[:show_n], start=1)
                ],
                [0.8, 4.2, 2.3, 1.8, 2.2, 1.4, 2.1, 2.2],
            )

        _d_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _d_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope")], ["参考依据", cf.get("reference_basis")], ["需要注意的点", cf.get("attention_text")]], [3.4, 13.6])

        _d_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _d_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in _SCENARIO_GLOSSARY["market"]], [4.2, 12.8])

    else:  # supply_chain
        m = core.get("supply_chain_audit") or {}
        ent = str(m.get("subject_name") or "目标企业")
        cf = m.get("caliber_formal") or {}
        kpis = m.get("kpis") or {}
        suppliers = list(m.get("suppliers") or [])
        brands = list(m.get("brands") or [])
        investments = list(m.get("ent_investments") or [])
        branches = list(m.get("ent_branches") or [])
        cat_stats = list(m.get("top_supplier_categories") or [])
        _add_cover(doc, subject_name=ent, report_title=meta["docx_prefix"], cover_tag=meta["cover_tag"], gen_date=gen_date, is_dry=is_dry, kpi_summary=kpi_pairs)
        _d_style_run(sec0.header.paragraphs[0].add_run(f"{ent} · {meta['docx_prefix']}"), size=8.0, color=_D_MUTED)

        # Ch1: 目标主体与头部供应商近期和历史记录核查
        _d_section_heading(doc, "一、目标主体与头部供应商近期和历史记录核查", "严格区分当前存续/近12个月新增记录与更早的记录")
        _d_table(
            doc,
            ["核查主体", "角色 / 品类", "记录核查结果", "当前存续 / 近12月风险", "历史(12月前)风险", "行政处罚与司法摘要"],
            [
                [
                    p["name"],
                    f"{p.get('role')} · {p.get('category', '-')}",
                    str(p.get("dual_verdict") or "-").split("（")[0],
                    p.get("current_risk_summary"),
                    p.get("historical_risk_summary"),
                    f"处罚 {int(p.get('penalty_count') or 0)} 次（近12月 {int(p.get('penalties_current') or 0)} / 历史 {int(p.get('penalties_historical') or 0)}）；{p.get('litigation_summary') or '-'}",
                ]
                for p in (m.get("compliance_probes") or [])
            ],
            [3.2, 2.3, 2.0, 3.3, 3.0, 3.2],
        )

        # Ch2: 供应链品类、同行背书与风控可视化
        _d_section_heading(doc, "二、供应链品类、同行背书与风控可视化", "穿透合作供应商生态分布、全国门店省域重心与近期与历史合规记录对照")
        for idx, (cid, ctitle, _svg) in enumerate(svg_items, start=1):
            if png_map.get(cid):
                p_fig = doc.add_paragraph()
                p_fig.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_fig.paragraph_format.keep_with_next = True
                p_fig.add_run().add_picture(io.BytesIO(png_map[cid]), width=Cm(15.6))
                cap = doc.add_paragraph()
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cap.paragraph_format.space_after = Pt(6)
                _d_style_run(cap.add_run(f"图 {idx}：{ctitle}"), size=8.5, color=_D_MUTED)

        # Ch3: 合作餐饮供应商生态精选名录（精选前 35 / 共 66 家）
        sup_n = min(35, len(suppliers))
        sup_scope = f"精选前 {sup_n} / 共 {len(suppliers)} 家" if len(suppliers) > sup_n else f"全量 {len(suppliers)} 家"
        _d_section_heading(doc, f"三、合作餐饮供应商生态精选名录（{sup_scope}）", "涵盖品类分布统计与头部合作供应商同行背书明细，全量名录详见配套看板")
        if cat_stats:
            _d_sub_heading(doc, f"3.1 合作供应商核心供应品类统计摘要（TOP {min(10, len(cat_stats))}）")
            cat_rows = []
            tot_sup = max(1, len(suppliers))
            for rk, c_it in enumerate(cat_stats[:10], start=1):
                cnt = int(c_it.get("count") or 0)
                pct = f"约 {cnt / tot_sup * 100:.1f}%（推算）"
                rep_sups = "、".join(
                    str(s.get("supplier_name") or "")
                    for s in suppliers
                    if c_it.get("name") and str(c_it["name"]) in str(s.get("category") or "")
                ) or "-"
                if len(rep_sups) > 60:
                    from docx_report_kit import _fit_complete_clauses

                    rep_sups = _fit_complete_clauses(rep_sups, max_chars=64, end_period=False)
                cat_rows.append([str(rk), c_it.get("name", "-"), f"{cnt} 家", pct, rep_sups])
            _d_table(doc, ["#", "供应品类", "涉及供应商数", "占全部供应商比例", "代表合作供应商"], cat_rows, [1.0, 3.2, 2.2, 3.0, 7.6])

        _d_sub_heading(doc, f"3.2 合作餐饮供应商精选名录（{sup_scope}）")
        _d_table(
            doc,
            ["#", "供应商企业全称", "供应品类", "属地线索", "同供品牌数", "代表同供连锁品牌"],
            [
                [
                    str(s["rank"]),
                    s["supplier_name"],
                    s["category"],
                    s.get("region", "-"),
                    f"{s['peer_brand_count']} 个",
                    s["peer_brands_preview"],
                ]
                for s in suppliers[:sup_n]
            ],
            [0.8, 4.2, 2.8, 1.8, 1.7, 5.7],
        )

        # Ch4: 品牌门店布局矩阵与母体纵向投资穿透
        city_stats = list(m.get("city_stats") or [])
        top_cities_txt = "、".join(f"{c['name']}({c['value']}家)" for c in city_stats[:8]) or "-"
        _d_section_heading(doc, "四、品牌门店布局矩阵与母体纵向投资穿透", f"主力品牌核心城市（独立口径）：{top_cities_txt}")
        if brands:
            _d_sub_heading(doc, f"4.1 旗下餐饮品牌门店布局矩阵（共 {len(brands)} 个品牌）")
            _d_table(
                doc,
                ["品牌名称", "行业类别", "起源地", "门店总数", "商场店数", "商场店占比(推算)"],
                [
                    [
                        b.get("brand_name", "-"),
                        b.get("category", "-"),
                        b.get("origin", "-"),
                        f"{int(b.get('stores') or 0):,} 家",
                        f"{int(b.get('mall_stores') or 0):,} 家",
                        b.get("mall_ratio_display", "-"),
                    ]
                    for b in brands
                ],
                [3.2, 3.0, 2.2, 2.4, 2.4, 3.8],
            )
        _d_sub_heading(doc, f"4.2 母体对外投资与产业链纵向布局（全量 {len(investments)} 家 · 持股比例保留原始精度）")
        _d_table(
            doc,
            ["被投资企业名称", "属性分类", "持股比例", "经营状态", "成立日期", "经营范围摘要"],
            [
                [
                    iv.get("name", "-"),
                    iv.get("role_tag", "-"),
                    iv.get("ratio", "-"),
                    iv.get("status", "-"),
                    iv.get("found_time", "-"),
                    __import__("docx_report_kit")._fit_complete_clauses(re.sub(r"[…\.]+$", "", str(iv.get("business") or "-").strip()), max_chars=140, end_period=False),
                ]
                for iv in investments
            ],
            [4.0, 2.3, 1.8, 2.5, 2.0, 4.4],
        )
        p_br = doc.add_paragraph()
        p_br.paragraph_format.space_before = Pt(2)
        p_br.paragraph_format.space_after = Pt(6)
        _d_style_run(
            p_br.add_run(
                f"母体工商登记分支概览：登记分支机构共 {int(kpis.get('ent_branch_total') or 0)} 家"
                f"（已返回 {len(branches)} 条明细中存续/在营 {int(kpis.get('branch_active') or 0)} 家、注销/关闭 {int(kpis.get('branch_closed') or 0)} 家）。"
            ),
            size=8.5,
            color=_D_MUTED,
        )

        _d_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _d_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope")], ["参考依据", cf.get("reference_basis")], ["需要注意的点", cf.get("attention_text")]], [3.4, 13.6])

        _d_section_heading(doc, "附录二：指标口径与专业术语注释", "")
        _d_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in _SCENARIO_GLOSSARY["supply_chain"]], [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 4. IM Markdown Brief Renderer (`market` & `supply_chain`)
# --------------------------------------------------------------------------- #

def render_store_scenario_brief_md(payload: Mapping[str, Any]) -> str:
    mode = resolve_store_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    if mode == "market":
        m = core.get("market_stratification") or {}
        dname = str(m.get("display_name") or "城市业态在营市场")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        kpis = m.get("kpis") or {}
        lines: List[str] = [
            f"# 城市业态市场格局速报 · {dname}",
            "",
            f"> {sanitize_scope_copy(payload.get('abstract') or '')}",
            "",
            "## 一、核心研判与拓客建议",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "",
            "## 二、口径与边界",
            "",
            f"- **数据范围**：{sanitize_scope_copy(cf.get('data_scope') or '-')}",
            f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis') or '-')}",
            f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text') or '-')}",
            "",
            "## 三、核心量化指标与全市场四档价格带",
            "",
            "| 指标 | 数值 | 口径说明 |",
            "| --- | --- | --- |",
        ])
        for met in (payload.get("metrics") or [])[:8]:
            lines.append(f"| **{met.get('label', '-')}** | `{met.get('value', '-')}` | {sanitize_scope_copy(met.get('hint', '-'))} |")
        lines.extend([
            "",
            "### 四档客单价价格带结构（全市场在营口径）",
            "",
            "| 价格带档位 | 人均消费区间 | 全市场在营门店数 | 占已披露价格门店 | 占全量在营门店 |",
            "| --- | --- | ---: | --- | --- |",
        ])
        for t in (m.get("price_tiers") or []):
            lines.append(f"| **{t['label']}** | {t['range_desc']} | `{int(t['count']):,} 家` | {t['share_priced_display']} | {t['share_all_display']} |")
        if int(m.get("unpriced_count") or 0) > 0:
            lines.append(f"| **未披露客单价池** | 未标注 | `{int(m['unpriced_count']):,} 家` | - | 约 {int(m['unpriced_count']) / max(1, int(kpis.get('total_operating') or 1)) * 100:.1f}%（推算） |")
        lines.extend(["", "## 四、核心商圈与品牌集中度（样本口径）", ""])
        for h in (m.get("top_hubs") or [])[:8]:
            lines.append(f"- **商圈 `{h['hub']}`**：入样 {h['count']} 家（约 {h['share_sample_pct']:.1f}%）｜均价 {h['avg_price_display']}｜可触达 {h['contact_rate_display']}")
        lines.append("")
        for b in (m.get("top_brands") or [])[:6]:
            lines.append(f"- **品牌 `{b['brand']}`**（{b['type_label']}）：入样 {b['count']} 家（{b['share_display']}）｜均价 {b['avg_price_display']}")
        lines.extend(["", "## 五、数据问题发现以及处理方式", "", f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}"])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型', '-')}**：{sanitize_scope_copy(fa.get('发现情况', '-'))} → 处理方式：{sanitize_scope_copy(fa.get('处理方式', '-'))}")
        lines.extend(["", "## 六、指标口径与专业术语注释", ""])
        for t, d in _SCENARIO_GLOSSARY["market"]:
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式价格带看板、矢量图表、A4 PDF 与可编辑 Excel/Word 台账请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    # supply_chain
    m = core.get("supply_chain_audit") or {}
    ent = str(m.get("subject_name") or "目标企业")
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    dual = m.get("target_risk_dual") or payload.get("risk_dual_track") or {}
    lines = [
        f"# 连锁餐饮供应链与合规审计速报 · {ent}",
        "",
        f"> {sanitize_scope_copy(payload.get('abstract') or '')}",
        "",
        "## 一、核心审计研判",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
    lines.extend([
        "",
        "## 二、口径与边界",
        "",
        f"- **数据范围**：{sanitize_scope_copy(cf.get('data_scope') or '-')}",
        f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis') or '-')}",
        f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text') or '-')}",
        "",
        "## 三、近期和历史记录核查（目标母体 + 头部供应商）",
        "",
        f"- **品牌主体司法记录摘要**：{dual.get('verdict', '-')}（切分点：{dual.get('cutoff_date', '-')}）",
        "",
        "| 核查主体 | 角色 | 记录核查结果 | 当前存续 / 近12月风险 | 历史(12月前)风险 |",
        "| --- | --- | --- | --- | --- |",
    ])
    for p in (m.get("compliance_probes") or []):
        v_short = str(p.get("dual_verdict") or "-").split("（")[0]
        lines.append(f"| **{p['name']}** | {p.get('role', '-')} | `{v_short}` | {sanitize_scope_copy(p.get('current_risk_summary', '-'))} | {sanitize_scope_copy(p.get('historical_risk_summary', '-'))} |")
    lines.extend(["", "## 四、核心量化指标与供应链生态", "", "| 指标 | 数值 | 口径说明 |", "| --- | --- | --- |"])
    for met in (payload.get("metrics") or [])[:8]:
        lines.append(f"| **{met.get('label', '-')}** | `{met.get('value', '-')}` | {sanitize_scope_copy(met.get('hint', '-'))} |")
    lines.extend(["", "### 头部供应品类与共享同行品牌", ""])
    lines.append("- **核心供应品类 TOP 6**：" + "、".join(f"`{c['name']}`({c['count']}家)" for c in (m.get("top_supplier_categories") or [])[:6]))
    lines.append("- **共享供应链同行品牌 TOP 8**：" + "、".join(f"`{b['name']}`({b['count']}家共享)" for b in (m.get("top_peer_brands") or [])[:8]))
    lines.extend(["", "## 五、数据问题发现以及处理方式", "", f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}"])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{sanitize_scope_copy(fa.get('发现情况', '-'))} → 处理方式：{sanitize_scope_copy(fa.get('处理方式', '-'))}")
    lines.extend(["", "## 六、指标口径与专业术语注释", ""])
    for t, d in _SCENARIO_GLOSSARY["supply_chain"]:
        lines.append(f"- **{t}**：{d}")
    lines.extend(["", "---", f"注：完整交互式供应链审计看板、矢量图表、A4 PDF 与可编辑 Excel/Word 台账请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------- #
# 5. Unified Scenario Deliverable Generator
# --------------------------------------------------------------------------- #

def generate_scenario_deliverables(payload: Dict[str, Any], out_dir: pathlib.Path) -> List[Dict[str, str]]:
    """Generate mode-specific V3 deliverable suite for `market` (HTML+Word+Excel) / `supply_chain` (HTML+Word)."""
    mode = resolve_store_scenario_mode(payload)
    meta = get_store_scenario_meta(mode)
    out_dir = pathlib.Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    subj = payload.get("subject") or {}
    safe_name = _safe_filename(str(subj.get("enterprise") or subj.get("matchKeyword") or subj.get("match_raw") or "门店分析"))

    html_path = out_dir / f"{meta['html_prefix']}_{safe_name}.html"
    xlsx_path = out_dir / f"{meta['xlsx_prefix']}_{safe_name}.xlsx"
    docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"

    deliverables: List[Dict[str, str]] = []
    if mode == "market":
        cockpit_html = render_market_scenario_html(payload)
        html_path.write_text(cockpit_html, encoding="utf-8")
        build_market_scenario_workbook(payload, xlsx_path)
        build_store_scenario_docx(payload, docx_path, cockpit_html=cockpit_html)
        deliverables = [
            {"kind": "flagship_html", "title": f"{meta['html_prefix']}（双态交互与打印 HTML）", "path": str(html_path)},
            {"kind": "docx", "title": f"{meta['docx_prefix']}（可编辑 Word 专报）", "path": str(docx_path)},
            {"kind": "xlsx", "title": f"{meta['xlsx_prefix']}（多工作表 Excel）", "path": str(xlsx_path)},
        ]
    else:
        cockpit_html = render_supply_chain_scenario_html(payload)
        html_path.write_text(cockpit_html, encoding="utf-8")
        build_store_scenario_docx(payload, docx_path, cockpit_html=cockpit_html)
        deliverables = [
            {"kind": "flagship_html", "title": f"{meta['html_prefix']}（双态交互与打印 HTML）", "path": str(html_path)},
            {"kind": "docx", "title": f"{meta['docx_prefix']}（可编辑 Word 专报）", "path": str(docx_path)},
        ]

    payload["deliverables"] = deliverables
    return deliverables
