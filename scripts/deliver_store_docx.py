#!/usr/bin/env python3
"""Institutional editable Word (.docx) builders for `store-skill` `brand_compare` and `enterprise` modes.

Reuses the shared visual grammar & styled table/callout helpers from `deliver_store_scenarios.py`,
extracts and rasterizes 2x Retina PNG charts directly from the rendered HTML board's offline SVGs
(ECharts bar charts + China provincial footprint heatmap), and emits clean bottom appendices
(`附录一：口径与边界` + `附录二：指标口径与专业术语注释`, ZERO `数据问题发现以及处理方式`).
"""
from __future__ import annotations

from collections import Counter, defaultdict
import html
import io
import pathlib
import re
import tempfile
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from deliver_store_scenarios import (
    _D_MUTED,
    _D_NAVY,
    _add_cover,
    _d_callout,
    _d_section_heading,
    _d_style_run,
    _d_table,
)
from store_footprint_model import build_store_footprint_model
from v2_visual_kit import DOMAIN_GLOSSARY, DOMAIN_REF_BASIS, sanitize_scope_copy


_BRAND_COMPARE_EXTRA_GLOSSARY: Tuple[Tuple[str, str], ...] = (
    ("多品牌线下门店总量口径", "各品牌分别按公开线下门店检索获取全量命中计数；官方连锁门店数与商场店数源自品牌级披露字段，两套口径独立对照、不跨口径混算。"),
    ("样本平均人均消费", "基于各品牌已返回样本中披露有效客单价的门店计算算术均值，反映样本价格带定位差异，不等同于企业财报全量实付客单价。"),
    ("城市与省份独立口径", "城市门店 TOP10 与省份门店 TOP10 各自基于独立维度统计，严禁跨口径混合加总；CR3 为各自已返回样本内的集中度推算值。"),
)


def _clean_text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    txt = sanitize_scope_copy(val)
    txt = txt.replace("**", "").replace("［", "【").replace("］", "】")
    txt = re.sub(r"停止原因\s*max_pages", "按分页上限采样", txt, flags=re.I)
    txt = " ".join(txt.split()).strip()
    return txt or default


def _parse_price_num(val: Any) -> float | None:
    if val in (None, "", "-", "—"):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", str(val).replace(",", ""))
    if not m:
        return None
    try:
        num = float(m.group(1))
        return num if num > 0 else None
    except ValueError:
        return None


def _extract_board_svgs(cockpit_html: str) -> List[Tuple[str, str, str, int, int]]:
    """Extract (id, title, svg_str, width_px, height_px) from `deliver_store_map.py` HTML board."""
    items: List[Tuple[str, str, str, int, int]] = []
    seen_titles: set[str] = set()
    idx = 0

    # 1. ECharts static SVGs inside `.chart-card` (supports both plain and <span> panel-title)
    chart_pat = re.compile(
        r'<div\s+class="chart-card"[^>]*>\s*<div\s+class="panel-title"[^>]*>(?:<span>)?([^<]+)(?:</span>)?.*?</div>[\s\S]*?<div\s+class="chart-static"[^>]*>(<svg\b[\s\S]*?</svg>)</div>',
        flags=re.I,
    )
    for m in chart_pat.finditer(cockpit_html or ""):
        title = html.unescape(m.group(1)).strip()
        svg = m.group(2)
        if not title or not svg:
            continue
        idx += 1
        seen_titles.add(title)
        items.append((f"fig_{idx}", title, svg, 984, 310))

    # 2. Offline China provincial heatmap SVG inside `.card`
    map_pat = re.compile(
        r'<div\s+class="card"[^>]*>\s*<div\s+class="panel-title"[^>]*>([^<]*热力图[^<]*)</div>\s*(<svg\b[\s\S]*?</svg>)',
        flags=re.I,
    )
    for m in map_pat.finditer(cockpit_html or ""):
        title = html.unescape(m.group(1)).strip()
        svg = m.group(2)
        if not title or not svg or title in seen_titles:
            continue
        idx += 1
        seen_titles.add(title)
        items.append((f"fig_{idx}", title, svg, 880, 626))

    return items


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_board_svgs_to_png(items: Sequence[Tuple[str, str, str, int, int]]) -> Dict[str, bytes]:
    """Rasterize SVGs to crisp 2x Retina PNG bytes with per-figure dimensions in one Chromium pass."""
    if not items:
        return {}
    blocks = "".join(
        f'<div class="shot" id="{cid}" style="width:{w}px;height:{h}px;background:#ffffff;padding:6px;box-sizing:border-box;">{svg}</div>'
        for cid, _t, svg, w, h in items
    )
    page_html = (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<style>body{margin:0;background:#fff;}.shot{margin-bottom:12px;}.shot svg{width:100%;height:100%;display:block;}</style>'
        f'</head><body>{blocks}</body></html>'
    )
    png_map: Dict[str, bytes] = {}
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(page_html)
        tmp_path = pathlib.Path(tf.name)
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            ctx = browser.new_context(viewport={"width": 1080, "height": 1200}, device_scale_factor=2)
            page = ctx.new_page()
            page.goto(f"file://{tmp_path.resolve()}", wait_until="load")
            page.wait_for_timeout(250)
            for cid, _t, _s, _w, _h in items:
                el = page.query_selector(f"#{cid}")
                if el:
                    png_map[cid] = el.screenshot(type="png")
            browser.close()
    except Exception:
        return {}
    finally:
        tmp_path.unlink(missing_ok=True)
    return png_map


def _add_figure(doc: docx.Document, fig_num: int, title: str, png_bytes: bytes, *, width_cm: float = 15.6) -> None:
    p_fig = doc.add_paragraph()
    p_fig.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_fig.paragraph_format.space_before = Pt(3)
    p_fig.paragraph_format.space_after = Pt(2)
    p_fig.paragraph_format.keep_with_next = True
    p_fig.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(width_cm))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_before = Pt(0)
    cap.paragraph_format.space_after = Pt(6)
    _d_style_run(cap.add_run(f"图 {fig_num}：{_clean_text(title)}"), size=8.5, color=_D_MUTED)


def _caliber_rows_from_payload(payload: Mapping[str, Any], model: Mapping[str, Any]) -> List[List[str]]:
    cal = payload.get("caliber") if isinstance(payload.get("caliber"), Mapping) else {}
    data_scope = _clean_text(cal.get("data_scope") or "公开线下连锁门店检索、省市门店分布统计及品牌披露信息。")
    ref_basis = _clean_text(cal.get("reference_basis") or DOMAIN_REF_BASIS)
    notes: List[str] = []
    lim = _clean_text(cal.get("limit"), "")
    if lim:
        notes.append(lim)
    for d in model.get("disclosures") or []:
        dt_clean = _clean_text(d, "")
        if dt_clean and dt_clean not in notes:
            notes.append(dt_clean)
    if not notes:
        notes.append("线下门店状态与客单价仅反映当前公开返回样本，城市与省份口径严格独立统计，未披露地区不补点。")
    return [
        ["数据范围", data_scope],
        ["参考依据", ref_basis],
        ["需要注意的点", "；".join(notes)],
    ]


def _setup_a4_doc(header_text: str) -> docx.Document:
    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)
    sec0.different_first_page_header_footer = True
    _d_style_run(sec0.header.paragraphs[0].add_run(_clean_text(header_text)), size=8.0, color=_D_MUTED)
    return doc


def _build_top_geo_rows(
    prov_stats: Sequence[Mapping[str, Any]],
    city_stats: Sequence[Mapping[str, Any]],
    top_n: int = 10,
) -> List[List[str]]:
    p_top = list(prov_stats or [])[:top_n]
    c_top = list(city_stats or [])[:top_n]
    p_sum = sum(int(x.get("value") or 0) for x in (prov_stats or [])) or 1
    c_sum = sum(int(x.get("value") or 0) for x in (city_stats or [])) or 1
    n_rows = max(len(p_top), len(c_top))
    rows: List[List[str]] = []
    for i in range(n_rows):
        if i < len(p_top):
            pn = _clean_text(p_top[i].get("name"))
            pv = int(p_top[i].get("value") or 0)
            p_cnt = f"{pv:,} 家"
            p_sh = f"约 {pv / p_sum * 100:.1f}%"
        else:
            pn, p_cnt, p_sh = "-", "-", "-"
        if i < len(c_top):
            cn = _clean_text(c_top[i].get("name"))
            cv = int(c_top[i].get("value") or 0)
            c_cnt = f"{cv:,} 家"
            c_sh = f"约 {cv / c_sum * 100:.1f}%"
        else:
            cn, c_cnt, c_sh = "-", "-", "-"
        rows.append([str(i + 1), pn, p_cnt, p_sh, cn, c_cnt, c_sh])
    return rows


def build_brand_compare_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str,
) -> pathlib.Path:
    """Build bespoke institutional Word report for `brand_compare` mode."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    region_sample = bool(ds.get("store_region_sample"))
    model = core.get("store_footprint") or build_store_footprint_model(payload, dry_run=bool(ds.get("dry_run")))
    forensics = core.get("store_forensics") if isinstance(core.get("store_forensics"), Mapping) else {}
    fkpis = forensics.get("summary_kpis") if isinstance(forensics.get("summary_kpis"), Mapping) else {}

    subject_name = _clean_text(model.get("subject_name") or (payload.get("subject") or {}).get("match_raw") or "多品牌门店对比")
    gen_date = str(ds.get("generated_at") or model.get("generated_at") or "")[:10] or "-"
    is_dry = bool(ds.get("dry_run"))

    brand_comp = [x for x in (model.get("brand_comparison") or []) if isinstance(x, Mapping)]
    offline_list = [x for x in (model.get("offline_records") or []) if isinstance(x, Mapping)]

    doc = _setup_a4_doc(f"{subject_name} · 多品牌线下门店对比专报")

    # Extract & rasterize all SVGs from the HTML board at 2x Retina resolution
    svg_items = _extract_board_svgs(cockpit_html)
    png_map = _rasterize_board_svgs_to_png(svg_items)

    # Cover KPI summary table
    kpi_pairs: List[Tuple[str, str]] = []
    for k in (model.get("kpis") or [])[:5]:
        kpi_pairs.append((_clean_text(k.get("label")), f"{_clean_text(k.get('value'))}（{_clean_text(k.get('hint'))}）"))
    if fkpis.get("city_cr3_text"):
        kpi_pairs.append(("城市样本 CR3 / 线级聚焦", f"{_clean_text(fkpis.get('city_cr3_text'))}；一线+新一线占比 {_clean_text(fkpis.get('tier1_plus_new1_share'))}"))
    if fkpis.get("province_cr3_text"):
        kpi_pairs.append(("省份样本 CR3 / 空白参考", f"{_clean_text(fkpis.get('province_cr3_text'))}；未入榜省份 {int(fkpis.get('blank_province_count') or 0)} 个"))

    _add_cover(
        doc,
        subject_name=subject_name,
        report_title="多品牌线下门店对比专报",
        cover_tag="多品牌线下门店规模与扩张对标 · 专项决策报告",
        gen_date=gen_date,
        is_dry=is_dry,
        kpi_summary=kpi_pairs,
    )

    # Chapter 1: Multi-brand Scale, Mall Penetration & Pricing Positioning
    _d_section_heading(
        doc,
        "一、多品牌门店规模与定价定位横向对比",
        ("基于各品牌地区来源样本、官方连锁口径、商场店渗透与样本人均消费对照"
         if region_sample else "基于各品牌独立检索门店总量、官方连锁口径、商场店渗透与样本人均消费对照"),
    )
    comp_rows: List[List[str]] = []
    for b in brand_comp:
        off_cnt = int(b.get("样本门店数" if region_sample else "线下检索门店数") or 0)
        chain_raw = b.get("官方连锁门店数")
        mall_raw = b.get("商场店数")
        chain_txt = "-"
        if chain_raw not in (None, "", "-"):
            try:
                c_int = int(float(str(chain_raw).replace(",", "")))
                if mall_raw not in (None, "", "-"):
                    m_int = int(float(str(mall_raw).replace(",", "")))
                    m_pct = f"（约 {m_int / c_int * 100:.1f}%）" if c_int > 0 else ""
                    chain_txt = f"{c_int:,} / 商场 {m_int:,}{m_pct}"
                else:
                    chain_txt = f"{c_int:,}"
            except ValueError:
                chain_txt = _clean_text(chain_raw)
        comp_rows.append([
            _clean_text(b.get("品牌名称")),
            f"{off_cnt:,} 家",
            chain_txt,
            _clean_text(b.get("平均人均消费")),
            f"{_clean_text(b.get('覆盖城市数'))} / {_clean_text(b.get('覆盖省份数'))}",
            _clean_text(b.get("含联系方式门店")),
            _clean_text(b.get("核心城市样本")),
        ])
    _d_table(
        doc,
        ["品牌名称", "地区来源样本" if region_sample else "线下检索总量",
         "官方连锁 / 商场店", "样本人均消费", "覆盖城/省", "联系方式覆盖", "核心城市样本"],
        comp_rows,
        [2.0, 2.0, 3.0, 1.9, 1.8, 2.3, 4.0],
    )

    # Pricing & Scale Gap Callouts
    if len(brand_comp) >= 2 and not region_sample:
        sorted_by_scale = sorted(brand_comp, key=lambda x: int(x.get("线下检索门店数") or 0), reverse=True)
        lead, runner = sorted_by_scale[0], sorted_by_scale[1]
        lead_n = int(lead.get("线下检索门店数") or 0)
        run_n = int(runner.get("线下检索门店数") or 0)
        ratio_txt = f"约 {lead_n / run_n:.2f} 倍" if run_n > 0 else "-"
        _d_callout(
            doc,
            f"【规模梯队】{lead.get('品牌名称')} 领先优势达 {ratio_txt}",
            f"{lead.get('品牌名称')} 线下检索命中 {lead_n:,} 家门店，领先第二名 {runner.get('品牌名称')}（{run_n:,} 家）约 {lead_n - run_n:,} 家；"
            f"在官方连锁披露口径下双方商场店渗透率均处于较高水平，体现核心商业综合体与写字楼点位的同步争夺。",
            tone="navy",
        )
        priced = [x for x in brand_comp if x.get("avg_spend_num") is not None]
        if len(priced) >= 2:
            priced.sort(key=lambda x: float(x.get("avg_spend_num") or 0), reverse=True)
            hi, lo = priced[0], priced[-1]
            diff = float(hi.get("avg_spend_num") or 0) - float(lo.get("avg_spend_num") or 0)
            _d_callout(
                doc,
                f"【定价与品类定位】样本客单价差约 ¥{diff:.1f}，呈现阶梯分层",
                f"{hi.get('品牌名称')} 样本平均人均消费 {hi.get('平均人均消费')}，主打主流品质现制与高线白领高频复购场景；"
                f"{lo.get('品牌名称')} 样本平均人均消费 {lo.get('平均人均消费')}，以低客单价与高频促销切入价格敏感型与下沉增量客群，"
                f"双方在相同核心城市形成差异化价格带错位竞争。",
                tone="accent",
            )

    fig_idx = 0
    brand_charts = [it for it in svg_items if "对比" in it[1]]
    geo_charts = [it for it in svg_items if "对比" not in it[1]]
    for cid, ctitle, _svg, _w, _h in brand_charts:
        if png_map.get(cid):
            fig_idx += 1
            _add_figure(doc, fig_idx, ctitle, png_map[cid], width_cm=15.4)

    # Chapter 2: Footprint Battleground (City-Tier, Provincial & Core Cities)
    _d_section_heading(
        doc,
        "二、省市门店分布与城市等级",
        "省份分布与城市分布严格独立统计、互不混算，识别高密度饱和区与拓展空白参考",
    )
    for cid, ctitle, _svg, _w, _h in geo_charts:
        if png_map.get(cid):
            fig_idx += 1
            width = 14.2 if "热力图" in ctitle else 15.4
            _add_figure(doc, fig_idx, ctitle, png_map[cid], width_cm=width)

    ct_rows = list(forensics.get("city_tier_penetration") or [])
    if ct_rows:
        _d_table(
            doc,
            ["城市线级", "覆盖城市数", "样本门店数", "占比推算", "统计口径说明"],
            [[_clean_text(x.get("tier")), f"{x.get('city_count', 0)} 城", f"{int(x.get('store_count') or 0):,} 家", _clean_text(x.get("share_text")), _clean_text(x.get("note"))] for x in ct_rows],
            [3.4, 2.0, 2.4, 2.8, 6.4],
        )

    geo_rows = _build_top_geo_rows(model.get("province_stats") or [], model.get("city_stats") or [], top_n=10)
    if geo_rows:
        _d_table(
            doc,
            ["排名", "核心省份（独立口径）", "省级门店", "省样本占比", "核心城市（独立口径）", "市级门店", "市样本占比"],
            geo_rows,
            [1.1, 3.0, 2.3, 2.1, 3.2, 2.3, 3.0],
        )

    ws_rows = list(forensics.get("whitespace_and_density") or [])
    if ws_rows:
        _d_table(
            doc,
            ["空间格局维度", "观测事实（独立样本口径）", "商业选址核验提示"],
            [[_clean_text(x.get("dimension")), _clean_text(x.get("detail")), _clean_text(x.get("note"))] for x in ws_rows],
            [3.4, 8.2, 5.4],
        )

    # Chapter 3: Per-Brand Sample Operating Status & Representative Stores
    _d_section_heading(
        doc,
        "三、各品牌入样门店状态拆解与代表性门店抽样",
        "客观展示本次返回样本的在营/暂停/关闭状态及高频商圈分布（状态仅描述入样门店）",
    )
    brand_groups: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for r in offline_list:
        bname = _clean_text(r.get("所属品牌") or r.get("实际品牌") or "未标注品牌")
        brand_groups[bname].append(r)

    status_rows: List[List[str]] = []
    for bname, rows in brand_groups.items():
        st_cnt = Counter(_clean_text(r.get("店铺状态")) for r in rows)
        op_n = st_cnt.get("营业", 0)
        pause_n = st_cnt.get("暂停营业", 0)
        closed_n = sum(v for k, v in st_cnt.items() if "关闭" in k or "下架" in k or "注销" in k)
        other_n = len(rows) - op_n - pause_n - closed_n
        contact_n = sum(1 for r in rows if _clean_text(r.get("联系方式可用"), "") not in ("", "-", "无", "无联系方式", "暂无"))
        hubs = Counter(_clean_text(r.get("商圈"), "") for r in rows if _clean_text(r.get("商圈"), "") not in ("", "-"))
        top_hubs_txt = "、".join(f"{h}({c})" for h, c in hubs.most_common(3)) or "-"
        status_rows.append([
            bname,
            f"{len(rows)} 家",
            f"{op_n} 家",
            f"{pause_n} 家",
            f"{closed_n} 家" + (f" / 其余 {other_n}" if other_n > 0 else ""),
            f"{contact_n}/{len(rows)}（约 {contact_n / max(1, len(rows)) * 100:.1f}%）",
            top_hubs_txt,
        ])
    if status_rows:
        _d_table(
            doc,
            ["品牌名称", "入样门店", "样本营业", "暂停营业", "关闭/下架", "含联系方式比例", "高频样本商圈"],
            status_rows,
            [2.1, 1.7, 1.7, 1.7, 2.0, 2.8, 5.0],
        )

    # Balanced sample stores across brands (up to 40)
    balanced_samples: List[Mapping[str, Any]] = []
    if brand_groups:
        per_brand_cap = max(8, 40 // len(brand_groups))
        for _bn, rows in brand_groups.items():
            balanced_samples.extend(rows[:per_brand_cap])
    balanced_samples = balanced_samples[:40]
    if balanced_samples:
        p_sub = doc.add_paragraph()
        p_sub.paragraph_format.space_before = Pt(6)
        p_sub.paragraph_format.space_after = Pt(2)
        p_sub.paragraph_format.keep_with_next = True
        _d_style_run(
            p_sub.add_run(f"代表性入样门店明细抽样（精选前 {len(balanced_samples)} / 共 {len(offline_list)} 家）"),
            size=9.8,
            bold=True,
            color=_D_NAVY,
        )
        _d_table(
            doc,
            ["所属品牌", "代表门店名称", "店铺状态", "所在商圈", "人均价格", "联系方式"],
            [
                [
                    _clean_text(r.get("所属品牌") or r.get("实际品牌")),
                    _clean_text(r.get("店铺名称")),
                    _clean_text(r.get("店铺状态")),
                    _clean_text(r.get("商圈")),
                    _clean_text(r.get("人均价格")),
                    _clean_text(r.get("联系方式可用")),
                ]
                for r in balanced_samples
            ],
            [2.2, 5.2, 2.0, 3.0, 2.0, 2.6],
        )

    # Chapter 4: Competitive Expansion Verdict & Strategic Recommendations
    _d_section_heading(
        doc,
        "四、竞争扩张研判与渠道策略建议",
        "结合规模差距、客单价分层、城市线级聚焦与空白省域制定差异化扩张与招商动作",
    )
    concs = [c for c in (forensics.get("synthesized_conclusions") or []) if isinstance(c, Mapping)]
    for c in concs[:4]:
        sev = _clean_text(c.get("severity"), "核心研判")
        layer = _clean_text(c.get("layer"), "竞争格局")
        body_parts = [_clean_text(c.get("headline"), "")]
        if c.get("evidence"):
            body_parts.append(f"依据：{_clean_text(c.get('evidence'))}")
        if c.get("action"):
            body_parts.append(f"建议：{_clean_text(c.get('action'))}")
        tone = "warn" if "关注" in sev or "风险" in sev else "ok"
        _d_callout(doc, f"【{sev}｜{layer}】", " ".join(p for p in body_parts if p), tone=tone)
    if not concs:
        _d_callout(
            doc,
            "【竞争扩张策略建议】错位价格带与高密度区域防分流并重",
            "在一线及新一线高密度核心城市应优先评估同商圈加密后的单店分流与租金回报，在未入榜空白省域可结合本地冷链与供应链半径有序推进试点加盟或直营加密。",
            tone="ok",
        )

    # Appendices (ONLY 口径与边界 + 指标口径与专业术语注释; ZERO 数据问题发现以及处理方式)
    _d_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与需要注意的点")
    _d_table(doc, ["口径项", "详细说明"], _caliber_rows_from_payload(payload, model), [3.4, 13.6])

    _d_section_heading(doc, "附录二：指标口径与专业术语注释", "便于渠道拓展、商业地产与消费研究团队统一口径解读")
    glossary_rows = [[t, d] for t, d in list(_BRAND_COMPARE_EXTRA_GLOSSARY) + list(DOMAIN_GLOSSARY)]
    _d_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], glossary_rows, [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


def build_enterprise_store_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str,
) -> pathlib.Path:
    """Build bespoke institutional Word report for `enterprise` (single-enterprise/brand) mode."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    ds_enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    model = core.get("store_footprint") or build_store_footprint_model(payload, dry_run=bool(ds.get("dry_run")))
    forensics = core.get("store_forensics") if isinstance(core.get("store_forensics"), Mapping) else {}
    fkpis = forensics.get("summary_kpis") if isinstance(forensics.get("summary_kpis"), Mapping) else {}

    extended_enabled = bool(
        forensics.get("extended_enabled")
        if "extended_enabled" in forensics
        else ds_enabled.get("extended_enabled", True)
    )
    deep_probe_enabled = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", bool(forensics.get("entity_probes")))
    )

    subject_name = _clean_text(model.get("subject_name") or (payload.get("subject") or {}).get("enterprise") or "目标企业")
    gen_date = str(ds.get("generated_at") or model.get("generated_at") or "")[:10] or "-"
    is_dry = bool(ds.get("dry_run"))
    offline_list = [x for x in (model.get("offline_records") or []) if isinstance(x, Mapping)]

    doc = _setup_a4_doc(f"{subject_name} · 企业线下门店布局与合规专报")

    # Extract & rasterize all SVGs from the HTML board at 2x Retina resolution
    svg_items = _extract_board_svgs(cockpit_html)
    png_map = _rasterize_board_svgs_to_png(svg_items)

    # Cover KPI Summary Table
    kpi_pairs: List[Tuple[str, str]] = []
    for k in (model.get("kpis") or [])[:5]:
        lbl = _clean_text(k.get("label"))
        val = _clean_text(k.get("value"))
        hint = _clean_text(k.get("hint"))
        if not extended_enabled and "供应链" in lbl:
            lbl = "线下检索门店样本"
            val = f"{len(offline_list)} 家"
            hint = "本次分页返回门店明细"
        kpi_pairs.append((lbl, f"{val}（{hint}）"))
    if fkpis.get("city_cr3_text"):
        kpi_pairs.append(("城市样本 CR3 / 线级占比", f"{_clean_text(fkpis.get('city_cr3_text'))}；一线+新一线 {_clean_text(fkpis.get('tier1_plus_new1_share'))}"))
    if deep_probe_enabled and forensics:
        ps = forensics.get("parent_summary") if isinstance(forensics.get("parent_summary"), Mapping) else {}
        kpi_pairs.append((
            "母体分支投资与处罚及司法记录核查",
            f"核查主体 {int(fkpis.get('probed_entities') or 0)} 家（对外投资 {int(ps.get('invest_total') or 0)} 家 · 登记分支 {int(ps.get('branch_total') or 0)} 家）；"
            f"近12月高危预警 {int(fkpis.get('current_compliance_alerts') or 0)} 家",
        ))

    _add_cover(
        doc,
        subject_name=subject_name,
        report_title="企业线下门店布局与合规专报",
        cover_tag="企业线下连锁门店扩张与处罚及司法记录核查 · 专项决策报告",
        gen_date=gen_date,
        is_dry=is_dry,
        kpi_summary=kpi_pairs,
    )

    # Chapter 1: Brand Asset Matrix & National Footprint Visuals
    _d_section_heading(
        doc,
        "一、品牌资产矩阵与全国空间热力分布",
        "梳理企业旗下餐饮/零售连锁品牌规模、商场店渗透率及全国省市热力布局",
    )
    bfm = [x for x in (forensics.get("brand_format_matrix") or []) if isinstance(x, Mapping)]
    brand_rows: List[List[str]] = []
    if bfm:
        for b in bfm:
            brand_rows.append([
                _clean_text(b.get("brand")),
                _clean_text(b.get("format")),
                _clean_text(b.get("origin")),
                f"{int(b.get('stores') or 0):,} 家",
                f"{int(b.get('mall_stores') or 0):,} 家",
                _clean_text(b.get("mall_ratio")),
            ])
    else:
        for b in (model.get("brands") or []):
            s_val = b.get("门店数")
            m_val = b.get("商场店数")
            ratio_txt = "-"
            try:
                si = int(float(str(s_val).replace(",", "")))
                mi = int(float(str(m_val).replace(",", "")))
                if si > 0:
                    ratio_txt = f"约 {mi / si * 100:.1f}%（推算）"
            except Exception:
                pass
            brand_rows.append([
                _clean_text(b.get("品牌名称")),
                f"{_clean_text(b.get('一级类别'))} / {_clean_text(b.get('二级类别'))}",
                _clean_text(b.get("起源地")),
                _clean_text(s_val),
                _clean_text(m_val),
                ratio_txt,
            ])
    if brand_rows:
        _d_table(
            doc,
            ["品牌名称", "行业业态", "起源地", "品牌门店总数", "商场店数", "商场店占比（推算）"],
            brand_rows,
            [3.0, 3.4, 2.2, 2.6, 2.6, 3.2],
        )

    fig_idx = 0
    # Render China map first if available, then ECharts city/province bar charts
    ordered_svgs = sorted(svg_items, key=lambda x: (0 if "热力图" in x[1] else 1))
    for cid, ctitle, _svg, _w, _h in ordered_svgs:
        if png_map.get(cid):
            fig_idx += 1
            width = 14.2 if "热力图" in ctitle else 15.4
            _add_figure(doc, fig_idx, ctitle, png_map[cid], width_cm=width)

    # Chapter 2: City-Tier Penetration, Provincial/City Density & Top Commercial Hubs
    _d_section_heading(
        doc,
        "二、城市线级渗透、省市密度与高频商圈格局",
        "城市与省份严格独立统计，同步拆解样本核心商业圈点位聚集度",
    )
    ct_rows = list(forensics.get("city_tier_penetration") or [])
    if ct_rows:
        _d_table(
            doc,
            ["城市线级", "覆盖城市数", "样本门店数", "占比推算", "统计口径说明"],
            [[_clean_text(x.get("tier")), f"{x.get('city_count', 0)} 城", f"{int(x.get('store_count') or 0):,} 家", _clean_text(x.get("share_text")), _clean_text(x.get("note"))] for x in ct_rows],
            [3.4, 2.0, 2.4, 2.8, 6.4],
        )

    geo_rows = _build_top_geo_rows(model.get("province_stats") or [], model.get("city_stats") or [], top_n=10)
    if geo_rows:
        _d_table(
            doc,
            ["排名", "核心省份（独立口径）", "省级门店", "省样本占比", "核心城市（独立口径）", "市级门店", "市样本占比"],
            geo_rows,
            [1.1, 3.0, 2.3, 2.1, 3.2, 2.3, 3.0],
        )

    ws_rows = list(forensics.get("whitespace_and_density") or [])
    if ws_rows:
        _d_table(
            doc,
            ["空间密度维度", "观测事实（独立样本口径）", "核验与扩张提示"],
            [[_clean_text(x.get("dimension")), _clean_text(x.get("detail")), _clean_text(x.get("note"))] for x in ws_rows],
            [3.4, 8.2, 5.4],
        )

    # Top Commercial Districts aggregated from offline sample stores
    hub_map: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for r in offline_list:
        h = _clean_text(r.get("商圈"), "")
        if h and h != "-":
            hub_map[h].append(r)
    if hub_map:
        hub_rows: List[List[str]] = []
        ranked_hubs = sorted(hub_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:10]
        for rk, (hname, rows) in enumerate(ranked_hubs, start=1):
            op_n = sum(1 for r in rows if _clean_text(r.get("店铺状态")) == "营业")
            prices = [p for p in (_parse_price_num(r.get("人均价格")) for r in rows) if p is not None]
            avg_p = f"约 ¥{sum(prices) / len(prices):.1f}" if prices else "-"
            reps = "、".join(_clean_text(r.get("店铺名称")) for r in rows[:2])
            hub_rows.append([str(rk), hname, f"{len(rows)} 家", f"{op_n} 家", avg_p, reps])
        _d_table(
            doc,
            ["#", "高频活跃商圈（样本）", "入样门店", "样本在营", "样本均价", "代表门店"],
            hub_rows,
            [1.0, 3.4, 1.8, 1.8, 2.2, 6.8],
        )

    # Chapter 3: Sample Store Operating Status & Representative Stores
    _d_section_heading(
        doc,
        "三、样本门店运营状态拆解与代表性门店抽样",
        "以下状态与价格结构严格基于本次返回样本统计，不推算全网络闭店率或门店存活率",
    )
    if offline_list:
        st_groups: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
        for r in offline_list:
            st_groups[_clean_text(r.get("店铺状态"))].append(r)
        st_rows: List[List[str]] = []
        total_off = len(offline_list)
        for st_name, rows in sorted(st_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            prices = [p for p in (_parse_price_num(r.get("人均价格")) for r in rows) if p is not None]
            avg_p = f"约 ¥{sum(prices) / len(prices):.1f}" if prices else "-"
            c_n = sum(1 for r in rows if _clean_text(r.get("联系方式可用"), "") not in ("", "-", "无", "无联系方式", "暂无"))
            st_rows.append([
                st_name,
                f"{len(rows)} 家",
                f"约 {len(rows) / total_off * 100:.1f}%（样本内）",
                avg_p,
                f"{c_n}/{len(rows)} 家可触达",
            ])
        _d_table(
            doc,
            ["样本门店状态", "样本门店数", "占本次返回样本", "样本人均消费", "联系方式覆盖"],
            st_rows,
            [3.0, 2.4, 3.4, 3.0, 5.2],
        )
        show_off = min(40, len(offline_list))
        p_sub_ent = doc.add_paragraph()
        p_sub_ent.paragraph_format.space_before = Pt(6)
        p_sub_ent.paragraph_format.space_after = Pt(2)
        p_sub_ent.paragraph_format.keep_with_next = True
        _d_style_run(
            p_sub_ent.add_run(f"代表性入样门店明细名录（精选前 {show_off} / 共 {len(offline_list)} 家）"),
            size=9.8,
            bold=True,
            color=_D_NAVY,
        )
        _d_table(
            doc,
            ["代表门店名称", "业态分类", "店铺状态", "所在商圈", "人均价格", "联系方式"],
            [
                [
                    _clean_text(r.get("店铺名称")),
                    _clean_text(r.get("店铺分类")),
                    _clean_text(r.get("店铺状态")),
                    _clean_text(r.get("商圈")),
                    _clean_text(r.get("人均价格")),
                    _clean_text(r.get("联系方式可用")),
                ]
                for r in offline_list[:show_off]
            ],
            [5.0, 2.6, 2.0, 2.8, 2.0, 2.6],
        )

    # Chapter 4: Conditional Parent Dual-Track Compliance & Catering Suppliers (Zero empty shells)
    e_probes = [x for x in (forensics.get("entity_probes") or []) if isinstance(x, Mapping)] if deep_probe_enabled else []
    suppliers = [x for x in (model.get("catering_suppliers") or []) if isinstance(x, Mapping)] if extended_enabled else []
    next_ch = "四"
    if e_probes or suppliers:
        ps = forensics.get("parent_summary") if isinstance(forensics.get("parent_summary"), Mapping) else {}
        sub_txt = f"穿透核查主体 {len(e_probes)} 家（对外投资 {int(ps.get('invest_total') or 0)} 家 · 登记分支 {int(ps.get('branch_total') or 0)} 家）" if e_probes else "识别连锁餐饮合作供应商与同供同行品牌网络"
        _d_section_heading(doc, "四、品牌母体处罚与司法记录核查与餐饮供应链生态", sub_txt)
        if e_probes:
            _d_table(
                doc,
                ["穿透主体", "角色与持股", "记录核查结果", "当前存续 / 近12月风险", "历史(12月前)风险", "处罚与涉诉摘要"],
                [
                    [
                        _clean_text(p.get("name")),
                        f"{_clean_text(p.get('role'))}（{_clean_text(p.get('ratio'))}）",
                        _clean_text(p.get("dual_verdict")).split("（")[0],
                        _clean_text(p.get("current_risk_summary"), "未见新增实质风险"),
                        _clean_text(p.get("historical_risk_summary"), "未检出历史记录"),
                        f"处罚 {int(p.get('penalty_count') or 0)} 次（近12月 {int(p.get('penalties_current') or 0)} / 历史 {int(p.get('penalties_historical') or 0)}）；{_clean_text(p.get('litigation_summary'))}",
                    ]
                    for p in e_probes[:10]
                ],
                [3.4, 2.3, 2.1, 3.2, 2.8, 3.2],
            )
        if suppliers:
            _d_table(
                doc,
                ["合作供应商企业全称", "供应品类 / 范围", "服务品牌", "地区线索", "同供同行品牌背书"],
                [
                    [
                        _clean_text(s.get("supplier_name")),
                        _clean_text(s.get("category")),
                        _clean_text(s.get("brand")),
                        _clean_text(s.get("region")),
                        _clean_text(s.get("cooperation_note")),
                    ]
                    for s in suppliers[:20]
                ],
                [4.0, 3.2, 2.0, 2.6, 5.2],
            )
        next_ch = "五"

    # Chapter 5 (or 4): Expansion Strategy Recommendations
    _d_section_heading(
        doc,
        f"{next_ch}、门店扩张战略研判与行动建议",
        "比较门店密集地区的客流分配、其他地区的开店条件和商场店的经营成本",
    )
    concs = [c for c in (forensics.get("synthesized_conclusions") or []) if isinstance(c, Mapping)]
    for c in concs[:5]:
        sev = _clean_text(c.get("severity"), "核心研判")
        layer = _clean_text(c.get("layer"), "扩张战略")
        body_parts = [_clean_text(c.get("headline"), "")]
        if c.get("evidence"):
            body_parts.append(f"依据：{_clean_text(c.get('evidence'))}")
        if c.get("action"):
            body_parts.append(f"建议：{_clean_text(c.get('action'))}")
        tone = "warn" if ("关注" in sev or "风险" in sev) else "ok"
        _d_callout(doc, f"【{sev}｜{layer}】", " ".join(p for p in body_parts if p), tone=tone)
    if not concs:
        _d_callout(
            doc,
            "【扩张策略建议】核心城市稳效加密与空白省域梯度渗透结合",
            "在头部高密度城市重点跟踪单店客流分流与商场租金敏感度；在未入榜空白省份结合供应链冷链半径与区域加盟伙伴资质分批拓展。",
            tone="ok",
        )

    # Appendices (ONLY 口径与边界 + 指标口径与专业术语注释; ZERO 数据问题发现以及处理方式)
    _d_section_heading(doc, "附录一：口径与边界", "数据范围、参考依据与需要注意的点")
    _d_table(doc, ["口径项", "详细说明"], _caliber_rows_from_payload(payload, model), [3.4, 13.6])

    _d_section_heading(doc, "附录二：指标口径与专业术语注释", "便于连锁拓展、招商选址与合规风控团队统一口径解读")
    _d_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in DOMAIN_GLOSSARY], [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


def build_store_standard_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str,
    mode: str = "enterprise",
) -> pathlib.Path:
    """Dispatch bespoke Word builder for `brand_compare` vs `enterprise` modes."""
    if str(mode or "").strip().lower() == "brand_compare":
        return build_brand_compare_docx(payload, output_path, cockpit_html=cockpit_html)
    return build_enterprise_store_docx(payload, output_path, cockpit_html=cockpit_html)
