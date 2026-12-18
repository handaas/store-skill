#!/usr/bin/env python3
"""Offline China Store Footprint Map & Supply Chain Explorer HTML generator for store-skill."""
from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any, Dict, List, Mapping, Tuple

from store_footprint_model import _CITY_TO_PROVINCE, build_store_footprint_model
from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _norm_prov(name: str) -> str:
    return re.sub(r"(省|市|壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区)$", "", str(name or "").strip())


def _project_lon_lat(lon: float, lat: float) -> Tuple[float, float]:
    x = (lon - 73.0) / (136.0 - 73.0) * 620.0 + 20.0
    y = 450.0 - (lat - 17.5) / (54.0 - 17.5) * 420.0
    return round(x, 1), round(y, 1)


def _render_china_map_svg(model: Mapping[str, Any], geo_path: pathlib.Path) -> str:
    """Project bundled china-geo.json into an offline deterministic SVG map."""
    if not geo_path.exists():
        return '<div class="notice">暂未加载离线地图底图，请查看下方省市分布统计图表。</div>'
    geo_data = json.loads(geo_path.read_text(encoding="utf-8"))
    features = ((geo_data.get("china") or {}).get("features")) or []

    prov_values: Dict[str, int] = {}
    for row in model.get("province_stats") or []:
        pk = _norm_prov(row.get("name", ""))
        if pk:
            prov_values[pk] = prov_values.get(pk, 0) + int(row.get("value") or 0)
    city_notes: Dict[str, List[str]] = {}
    for row in model.get("city_stats") or []:
        cname = str(row.get("name") or "")
        val = int(row.get("value") or 0)
        matched = next((p for cp, p in _CITY_TO_PROVINCE.items() if cname.startswith(cp)), "")
        if matched:
            pk = _norm_prov(matched)
            city_notes.setdefault(pk, []).append(f"{cname}({val})")

    mapped: dict[str, int] = {}
    paths_svg: List[str] = []
    markers_svg: List[str] = []
    max_val = max(prov_values.values(), default=1) or 1

    for feat in features:
        props = feat.get("properties") or {}
        pname = str(props.get("name") or "")
        pk = _norm_prov(pname)
        val = prov_values.get(pk, 0)
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
        d_parts: List[str] = []
        for poly in polys:
            for ring in poly:
                pts = []
                for pt in ring:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        try:
                            if float(pt[1]) < 16.5:
                                continue
                            px, py = _project_lon_lat(float(pt[0]), float(pt[1]))
                            pts.append(f"{px},{py}")
                        except (TypeError, ValueError):
                            continue
                if len(pts) >= 3:
                    d_parts.append("M" + "L".join(pts) + "Z")
        if not d_parts:
            continue
        if val > 0:
            mapped[pk] = val
        fill = "rgba(14,165,233,0.48)" if val > 0 else "rgba(30,58,108,0.22)"
        stroke = "#38bdf8" if val > 0 else "#475569"
        quantity = f"{val} 家（已返回口径）" if pk in prov_values else "省级数量未披露"
        paths_svg.append(
            f'<path d="{"".join(d_parts)}" fill="{fill}" stroke="{stroke}" stroke-width="0.9">'
            f'<title>{_esc(pname)}: {quantity}</title></path>'
        )
        cp = props.get("cp")
        if val > 0 and isinstance(cp, (list, tuple)) and len(cp) >= 2:
            cx, cy = _project_lon_lat(float(cp[0]), float(cp[1]))
            r = round(5.5 + (val / max_val) * 9.5, 1)
            note = "、".join(city_notes.get(pk, [])) or f"{pname}({val})"
            markers_svg.append(
                f'<circle cx="{cx}" cy="{cy}" r="{r + 4}" fill="rgba(56,189,248,0.24)" />'
                f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#0ea5e9" stroke="#e0f2fe" stroke-width="1.4">'
                f'<title>{_esc(note)}</title></circle>'
                f'<text x="{cx}" y="{cy - r - 3}" text-anchor="middle" font-size="10" font-weight="600" fill="#e0f2fe" stroke="#0b172a" stroke-width="2" paint-order="stroke">{_esc(pk)} {val}</text>'
            )

    svg = (
        '<svg viewBox="0 0 660 470" width="100%" height="360" xmlns="http://www.w3.org/2000/svg" '
        'style="background:radial-gradient(circle at 50% 45%,#112647,#071122);border-radius:10px;border:1px solid #1e3a5f;">'
        + "".join(paths_svg)
        + "".join(markers_svg)
        + '<text x="16" y="454" font-size="10" fill="#94a3b8">注：区域高亮基于本次已返回省份/城市分布绘制；城市与省份口径严格独立，未披露地区不补点</text>'
        + "</svg>"
    )
    from chart_evidence import describe_reading, interpret
    observation = "".join(interpret({"type": "bar", "names": list(mapped), "values": list(mapped.values()), "unit": "家"}))
    reading = "图示已披露门店中，" + observation if observation else "暂无可比较的省级已披露门店数量。"
    return describe_reading(svg, reading + "省级数量与城市明细分别统计。")


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_store_map_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline Store Footprint Regional Map, L3 Penetration & Optional L4 Parent Probe HTML."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    region_sample = bool(ds.get("store_region_sample"))
    ds_enabled = ds.get("enabled_modules") or {}
    forensics = core.get("store_forensics") if isinstance(core.get("store_forensics"), Mapping) else {}
    hygiene = ds.get("data_hygiene") if isinstance(ds.get("data_hygiene"), Mapping) else {}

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

    model = core.get("store_footprint") or build_store_footprint_model(
        payload, dry_run=bool(ds.get("dry_run"))
    )
    fkpis = forensics.get("summary_kpis") if isinstance(forensics.get("summary_kpis"), Mapping) else {}
    skill_root = pathlib.Path(__file__).resolve().parents[1]
    vendor_path = skill_root / "assets" / "vendor" / "echarts.min.js"
    geo_path = skill_root / "assets" / "china-geo.json"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    map_svg = _render_china_map_svg(model, geo_path)
    brand_comp = [x for x in (model.get("brand_comparison") or []) if isinstance(x, Mapping)]
    charts: List[str] = []
    if brand_comp:
        charts.append(
            _chart_block(
                "各品牌地区来源样本对比（家）" if region_sample else "多品牌线下门店规模对比（家）",
                "bar",
                {
                    "type": "bar",
                    "orient": "v",
                    "names": [str(x.get("品牌名称") or "-") for x in brand_comp],
                    "values": [int(x.get("样本门店数" if region_sample else "线下检索门店数") or 0) for x in brand_comp],
                },
            )
        )
        spend_items = [x for x in brand_comp if x.get("avg_spend_num") is not None]
        if spend_items:
            charts.append(
                _chart_block(
                    "各品牌样本平均人均消费对比（元）",
                    "bar",
                    {
                        "type": "bar",
                        "orient": "v",
                        "names": [str(x.get("品牌名称") or "-") for x in spend_items],
                        "values": [float(x.get("avg_spend_num") or 0) for x in spend_items],
                    },
                )
            )
    if model.get("city_stats"):
        top_c = model["city_stats"][:10][::-1]
        charts.append(
            _chart_block(
                "城市门店独立统计 TOP10",
                "bar",
                {"type": "bar", "orient": "h", "names": [c["name"] for c in top_c], "values": [c["value"] for c in top_c]},
            )
        )
    if model.get("province_stats"):
        top_p = model["province_stats"][:10][::-1]
        charts.append(
            _chart_block(
                "省份门店独立统计 TOP10",
                "bar",
                {"type": "bar", "orient": "h", "names": [p["name"] for p in top_p], "values": [p["value"] for p in top_p]},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(charts)}</div>' if charts else ""

    kpi_cards: List[str] = []
    for k in model.get("kpis") or []:
        lbl, val, hint = k["label"], k["value"], k["hint"]
        if not extended_enabled and "供应链" in lbl:
            lbl = "线下检索门店样本"
            val = str(len(model.get("offline_records") or []))
            hint = "本次分页返还门店明细"
        kpi_cards.append(
            f'<div class="kpi"><div class="kl">{_esc(lbl)}</div>'
            f'<div class="kv">{_esc(val)}</div>'
            f'<div class="kh">{_esc(hint)}</div></div>'
        )
    if deep_probe_enabled and forensics:
        cur_alerts = fkpis.get("current_compliance_alerts", 0)
        tot_alerts = fkpis.get("compliance_alerts", 0)
        kpi_cards.append(
            f'<div class="kpi"><div class="kl">母体分支与处罚及司法记录核查</div>'
            f'<div class="kv">{_esc(fkpis.get("parent_branch_total", 0))} 分支 / {_esc(fkpis.get("probed_entities", 0))} 主体</div>'
            f'<div class="kh">近12月高危预警 {_esc(cur_alerts)} 家 · 累计风险提示 {_esc(tot_alerts)} 家</div></div>'
        )
    existing_labels = {str(k.get("label") or "") for k in (model.get("kpis") or [])}
    for m in payload.get("metrics") or []:
        if isinstance(m, Mapping) and str(m.get("label") or "") == "线下门店检索结果" and "线下门店检索结果" not in existing_labels:
            kpi_cards.append(
                f'<div class="kpi"><div class="kl">{_esc(m.get("label"))}</div>'
                f'<div class="kv">{_esc(m.get("value"))}</div>'
                f'<div class="kh">{_esc(m.get("hint") or "")}</div></div>'
            )
            existing_labels.add("线下门店检索结果")
    kpi_html = "".join(kpi_cards)

    brand_comp_html = ""
    if brand_comp:
        total_label = "线下检索总量" if region_sample else "线下检索门店数"
        bc_tr = "".join(
            f'<tr><td><strong>{_esc(x.get("品牌名称"))}</strong></td>'
            f'<td><strong>{"-" if region_sample else format(int(x.get("线下检索门店数") or 0), ",")}</strong></td>'
            f'<td>{_esc(x.get("官方连锁门店数", "-"))}</td>'
            f'<td>{_esc(x.get("样本门店数", "-"))}</td>'
            f'<td>{_esc(x.get("覆盖城市数", "-"))} / {_esc(x.get("覆盖省份数", "-"))}</td>'
            f'<td><span class="badge">{_esc(x.get("平均人均消费", "-"))}</span></td>'
            f'<td>{_esc(x.get("含联系方式门店", "-"))}</td>'
            f'<td>{_esc(x.get("核心城市样本", "-"))}</td></tr>'
            for x in brand_comp
        )
        brand_comp_html = (
            '<div class="card">'
            '<div class="panel-title">多品牌线下门店横向对比矩阵</div>'
            f'<table><thead><tr><th>品牌名称</th><th>{total_label}</th><th>官方连锁门店数</th><th>入样门店</th><th>覆盖城/省</th><th>样本平均人均消费</th><th>含联系方式比例</th><th>核心城市样本</th></tr></thead>'
            f'<tbody>{bc_tr}</tbody></table></div>'
        )

    disc_items = list(model.get("disclosures") or [])
    abs_txt = str(payload.get("abstract") or "").strip()
    if abs_txt and abs_txt not in disc_items:
        disc_items.insert(0, abs_txt)
    disc_html = (
        '<div class="notice">'
        + "".join(f'<div>• {_esc(d)}</div>' for d in disc_items)
        + "</div>"
    )
    hygiene_html = (
        f'<div class="hygiene-bar"><strong>首步数据核查：</strong>{_esc(hygiene.get("summary_text"))}</div>'
        if hygiene.get("summary_text") else ""
    )

    # L3 Forensics panels
    l3_panels: List[str] = []
    ct_rows = list(forensics.get("city_tier_penetration") or [])
    if ct_rows:
        tr = "".join(
            f'<tr><td><strong>{_esc(x["tier"])}</strong></td><td>{_esc(x["city_count"])} 城</td>'
            f'<td>{_esc(x["store_count"])} 店</td><td><span class="badge">{_esc(x["share_text"])}</span></td><td>{_esc(x["note"])}</td></tr>'
            for x in ct_rows
        )
        l3_panels.append(
            f'<div class="card"><div class="panel-title">各城市等级的门店分布（城市样本 CR3：{_esc(fkpis.get("city_cr3_text", "-"))}）</div>'
            '<table><thead><tr><th>城市线级</th><th>城市数</th><th>样本门店数</th><th>占比推算</th><th>口径说明</th></tr></thead>'
            f'<tbody>{tr}</tbody></table></div>'
        )
    ws_rows = list(forensics.get("whitespace_and_density") or [])
    if ws_rows:
        tr = "".join(
            f'<tr><td><strong>{_esc(x["dimension"])}</strong></td><td>{_esc(x["detail"])}</td><td>{_esc(x["note"])}</td></tr>'
            for x in ws_rows
        )
        l3_panels.append(
            '<div class="card"><div class="panel-title">同城密度与未入榜省份拓展空白提示</div>'
            '<table><thead><tr><th>分析维度</th><th>观测事实</th><th>核验提示</th></tr></thead>'
            f'<tbody>{tr}</tbody></table></div>'
        )

    # Brand Parent Branch & Risk Penetration (STRICTLY hidden when deep_probe_enabled=False)
    l4_panel = ""
    if deep_probe_enabled and forensics:
        ps = forensics.get("parent_summary") if isinstance(forensics.get("parent_summary"), Mapping) else {}
        e_probes = list(forensics.get("entity_probes") or [])
        if e_probes:
            def _verdict_badge(v: str) -> str:
                if "高风险" in v:
                    return f'<span class="pill-risk">{_esc(v)}</span>'
                if "中度" in v:
                    return f'<span class="pill-warn">{_esc(v)}</span>'
                return f'<span class="pill-ok">{_esc(v)}</span>'

            ep_tr = "".join(
                f'<tr><td><strong>{_esc(x.get("name"))}</strong></td>'
                f'<td>{_esc(x.get("role"))}（{_esc(x.get("ratio") or "-")}）</td>'
                f'<td>{_verdict_badge(str(x.get("dual_verdict") or "低风险清洁"))}</td>'
                f'<td>{_esc(x.get("current_risk_summary") or "当前存续及近12月未见新增实质风险")}</td>'
                f'<td>{_esc(x.get("historical_risk_summary") or "未检出12个月前历史记录")}</td>'
                f'<td>处罚 {_esc(x.get("penalty_count", 0))} 次（近12月 {_esc(x.get("penalties_current", 0))} / 历史 {_esc(x.get("penalties_historical", 0))}）<br><span style="font-size:11.5px;color:var(--muted);">{_esc(x.get("litigation_summary"))}</span></td></tr>'
                for x in e_probes
            )
            l4_panel = (
                f'<div class="card"><div class="panel-title">品牌母体分支结构与食安/涉诉风险记录核查穿透（登记分支 {ps.get("branch_total", 0)} 家 · 对外投资 {ps.get("invest_total", 0)} 家）</div>'
                '<table><thead><tr><th>穿透主体</th><th>股权角色与持股</th><th>记录核查结果</th><th>当前存续 / 近12月风险</th><th>历史（12月前）风险</th><th>行政处罚与诉讼摘要</th></tr></thead>'
                f'<tbody>{ep_tr}</tbody></table></div>'
            )
        else:
            l4_panel = (
                '<div class="card"><div class="panel-title">品牌母体分支结构与食安/涉诉风险记录核查穿透</div>'
                f'<p style="font-size:12.5px;color:var(--muted);margin:0;">已穿透核查工商与风控记录 {_esc(fkpis.get("probed_entities", 0))} 家主体，在已查范围内未发现行政处罚或高风险司法事项。</p></div>'
            )

    brand_rows_html = "".join(
        f'<tr><td><strong>{_esc(b.get("品牌名称"))}</strong></td>'
        f'<td>{_esc(b.get("一级类别"))} / {_esc(b.get("二级类别"))}</td>'
        f'<td>{_esc(b.get("起源地"))}</td>'
        f'<td>{_esc(b.get("门店数"))}</td>'
        f'<td>{_esc(b.get("商场店数"))}</td></tr>'
        for b in model.get("brands") or []
    ) or '<tr><td colspan="5" style="color:#64748b;">当前未返回品牌矩阵记录。</td></tr>'

    brand_opts = list(dict.fromkeys(str(o.get("所属品牌") or o.get("实际品牌") or "") for o in (model.get("offline_records") or []) if str(o.get("所属品牌") or o.get("实际品牌") or "") not in ("", "-")))
    brand_sel_html = (
        '<select id="brandSel" onchange="filterStores()" style="padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:13px;"><option value="">全部品牌</option>'
        + "".join(f'<option value="{_esc(b)}">{_esc(b)}</option>' for b in brand_opts)
        + '</select>'
    ) if len(brand_opts) >= 2 else ""

    offline_list = list(model.get("offline_records") or [])
    store_fold_limit = 30
    brand_header = "查询品牌" if region_sample else "所属品牌"
    region_headers = "<th>查询地区条件</th><th>地区核对情况</th><th>品牌核对情况</th>" if region_sample else ""
    offline_row_parts: List[str] = []
    for idx, o in enumerate(offline_list):
        extra_cls = ' class="row-extra"' if idx >= store_fold_limit else ""
        region_cells = (
            (f'<td>{_esc(o.get("查询地区条件"))}</td><td>{_esc(o.get("地址匹配验证"))}</td>'
             f'<td>{_esc(o.get("品牌匹配验证"))}</td>') if region_sample else ""
        )
        offline_row_parts.append(
            f'<tr{extra_cls} data-brand="{_esc(o.get("所属品牌") or o.get("实际品牌") or "-")}">'
            f'<td><span class="badge">{_esc(o.get("所属品牌") or o.get("实际品牌") or "-")}</span></td>'
            f'<td><strong>{_esc(o.get("店铺名称"))}</strong></td>'
            f'<td>{_esc(o.get("店铺状态"))}</td>'
            f'<td>{_esc(o.get("联系方式可用", "-"))}</td>'
            f'<td>{_esc(o.get("实际地区"))}</td>'
            f'<td>{_esc(o.get("实际地址"))}</td>'
            f'{region_cells}'
            f'<td>{_esc(o.get("人均价格"))}</td></tr>'
        )
    offline_rows_html = "".join(offline_row_parts) or f'<tr class="empty-row"><td colspan="{10 if region_sample else 7}" style="color:#64748b;">当前模式未检索线下单店明细。</td></tr>'
    fold_btn_html = (
        f'<button class="btn-mini" data-open="0" data-total="{len(offline_list)}" data-limit="{store_fold_limit}" '
        f'onclick="toggleStoreRows(this)">展开全部 {len(offline_list)} 条</button>'
        if len(offline_list) > store_fold_limit else ""
    )
    csv_btn_html = (
        f'<button class="btn-mini" onclick="exportStoreCsv(\'storeTable\',\'线下门店明细_{_esc(model.get("subject_name"))}.csv\')">导出 CSV</button>'
        if offline_list else ""
    )

    # Extended Catering Suppliers card STRICTLY hidden when extended_enabled=False (--basic-only)
    sup_card_html = ""
    if extended_enabled:
        sup_rows_html = "".join(
            f'<tr><td><strong>{_esc(s["supplier_name"])}</strong></td>'
            f'<td>{_esc(s["category"])}</td><td>{_esc(s["brand"])}</td><td>{_esc(s["region"])}</td></tr>'
            for s in model.get("catering_suppliers") or []
        ) or '<tr><td colspan="4" style="color:#64748b;">当前查询暂未命中餐饮合作供应商线索。</td></tr>'
        sup_card_html = (
            '<div class="card">'
            '<div class="panel-title">餐饮合作供应商扩展线索</div>'
            '<table><thead><tr><th>供应商名称</th><th>供应品类 / 范围</th><th>服务品牌</th><th>地区</th></tr></thead>'
            f'<tbody>{sup_rows_html}</tbody></table></div>'
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 门店全国布局地图与扩张看板</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}}.topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;}}.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.hygiene-bar{{background:var(--card);border:1px solid var(--border);border-left:4px solid var(--accent);padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.kl{{font-size:12px;color:var(--muted);}}.kv{{font-size:22px;font-weight:700;color:var(--navy);margin:4px 0;}}body.theme-dark .kv{{color:var(--accent);}}.kh{{font-size:11.5px;color:var(--muted);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:16px;}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:15px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-canvas{{width:100%;height:280px;}}
.filter-bar{{display:flex;gap:10px;margin-bottom:10px;}}
.filter-bar input{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:13px;min-width:260px;}}
table{{width:100%;border-collapse:collapse;font-size:13px;}}th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11.5px;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;}}
.pill-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;}}
.pill-risk{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:5px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;align-self:center;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
@media print{{.actions,.filter-bar,.btn-mini{{display:none !important;}}}}
</style>
</head>
<body>
<div class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 门店全国布局地图与扩张看板</h1>
    <div class="sub">分析对象：{_esc(model.get('subject_name'))} | 生成时间：{_esc(model.get('generated_at'))}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">切换显示主题</button>
    <button class="btn" onclick="window.print()">打印/导出 PDF</button>
  </div>
</div>
<div class="wrap">
  {disc_html}
  {hygiene_html}
  <div class="kpi-grid">{kpi_html}</div>
  {brand_comp_html}
  <div class="card">
    <div class="panel-title">中国省级门店分布热力图</div>
    {map_svg}
  </div>
  {charts_html}
  {"".join(l3_panels)}
  {l4_panel}
  {"" if brand_comp else f'<div class="card"><div class="panel-title">品牌矩阵与商场店分布</div><table><thead><tr><th>品牌名称</th><th>行业类别</th><th>起源地</th><th>门店数</th><th>商场店数</th></tr></thead><tbody>{brand_rows_html}</tbody></table></div>'}
  <div class="card">
    <div class="panel-title">线下门店检索明细样本（共 {len(offline_list)} 条）</div>
    <div class="filter-bar"><input id="storeFilter" type="search" placeholder="筛选品牌 / 店名 / 地区 / 商圈..." oninput="filterStores()">{brand_sel_html}{fold_btn_html}{csv_btn_html}<span class="cnt-pill" id="storeCountPill">当前显示 {min(len(offline_list), store_fold_limit)} / {len(offline_list)} 条</span></div>
    <table id="storeTable"><thead><tr><th>{brand_header}</th><th>店铺名称</th><th>状态</th><th>联系方式</th><th>实际地区</th><th>实际地址</th>{region_headers}<th>人均价格</th></tr></thead><tbody id="storeBody">{offline_rows_html}</tbody></table>
  </div>
  {sup_card_html}
</div>
<script>{vendor_js}</script>
<script>
function filterStores(){{
  var q=(document.getElementById('storeFilter').value||'').trim().toLowerCase();
  var bSel=document.getElementById('brandSel');
  var bVal=bSel?(bSel.value||''):'';
  var filtering=!!(q||bVal);
  var shown=0, total=0;
  document.querySelectorAll('#storeBody tr').forEach(function(tr){{
    if(tr.classList.contains('empty-row'))return;
    total++;
    var ok=(!q||tr.textContent.toLowerCase().indexOf(q)>=0)&&(!bVal||(tr.getAttribute('data-brand')||'')===bVal);
    var foldOk=filtering||tr.getAttribute('data-expanded')==='1'||!tr.classList.contains('row-extra');
    var vis=ok&&foldOk;
    tr.style.display=vis?'table-row':'none';
    if(vis)shown++;
  }});
  var pill=document.getElementById('storeCountPill');
  if(pill)pill.textContent='当前显示 '+shown+' / '+total+' 条';
}}
function toggleStoreRows(btn){{
  var open=btn.getAttribute('data-open')!=='1';
  btn.setAttribute('data-open',open?'1':'0');
  document.querySelectorAll('#storeBody tr.row-extra').forEach(function(tr){{
    tr.setAttribute('data-expanded',open?'1':'0');
    tr.style.display=open?'table-row':'none';
  }});
  var tot=btn.getAttribute('data-total')||'';
  var lim=btn.getAttribute('data-limit')||'30';
  btn.textContent=open?('收起至前 '+lim+' 条'):('展开全部 '+tot+' 条');
  filterStores();
}}
function exportStoreCsv(tableId,filename){{
  var tbl=document.getElementById(tableId);
  if(!tbl)return;
  var rows=[];
  tbl.querySelectorAll('tr').forEach(function(tr){{
    if(tr.classList.contains('empty-row'))return;
    var cols=[];
    tr.querySelectorAll('th,td').forEach(function(cell){{
      var t=(cell.textContent||'').replace(/\\s+/g,' ').trim().replace(/"/g,'""');
      cols.push('"'+t+'"');
    }});
    if(cols.length)rows.push(cols.join(','));
  }});
  var blob=new Blob(['\uFEFF'+rows.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
  var a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download=filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){{URL.revokeObjectURL(a.href);a.remove();}},300);
}}
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function')return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var c=frame.querySelector('.chart-canvas');
    if(!c)return;
    try{{
      var spec=JSON.parse(c.getAttribute('data-spec')||'null');
      var opt=handaasChartOption(spec);
      if(!opt)return;
      c.style.display='block';
      var chart=echarts.init(c);
      chart.setOption(opt);
      frame.setAttribute('data-chart-state','ready');
    }}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    if 'class="chart-canvas"' in html_doc:
        return embed_static_charts(html_doc, vendor_path)
    return html_doc


def write_store_map_html(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_store_map_html(payload), encoding="utf-8")
    return out
