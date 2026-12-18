#!/usr/bin/env python3
"""Generate 4-Sheet Store Expansion Footprint & Supply Chain Workbook (.xlsx) for store-skill."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from store_footprint_model import build_store_footprint_model


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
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


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, title).font = _TITLE_FONT
    ws.cell(2, 1, subtitle).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _table(ws, start_row: int, headers: Sequence[str], rows: Sequence[Sequence[Any]], widths: Sequence[float], *, wrap_cols: set[int] | None = None, center_cols: set[int] | None = None, empty_msg: str = "当前未返回对应维度明细。") -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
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
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(cur, c_i, val if val not in (None, "") else "-")
            cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(str(cell.value), widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(110, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_store_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write Store Expansion, L3 Penetration Forensics & Optional L4 Brand-Parent Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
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
    wb = openpyxl.Workbook()

    # Sheet 1: 门店扩张总览
    ws1 = wb.active
    ws1.title = "门店扩张总览"
    sub1 = f"模式：{model['mode']} | 生成时间：{model['generated_at']}"
    if hygiene.get("summary_text"):
        sub1 += f" | 样本整理：{hygiene['summary_text']}"
    r = _banner(ws1, 3, f"{model['subject_name']} · 门店规模及省市分布", sub1)
    ws1.cell(r, 1, "一、关键指标与运营口径").font = _SEC_FONT
    kpi_rows = []
    for k in model["kpis"]:
        lbl, val, hint = k["label"], k["value"], k["hint"]
        if not extended_enabled and "供应链" in lbl:
            lbl = "线下检索门店样本"
            val = str(len(model["offline_records"]))
            hint = "本次取得的门店明细"
        kpi_rows.append([lbl, val, hint])
    if forensics:
        kpi_rows.append([
            "城市线级分布及集中度",
            f"一线+新一线 {fkpis.get('tier1_plus_new1_share', '-')}",
            f"城市样本 CR3：{fkpis.get('city_cr3_text', '-')} ｜ 省份样本 CR3：{fkpis.get('province_cr3_text', '-')}",
        ])
    if deep_probe_enabled and forensics:
        kpi_rows.append([
            "品牌运营企业的分支机构与相关记录",
            f"分支 {fkpis.get('parent_branch_total', 0)} / 投资 {fkpis.get('parent_invest_total', 0)} ｜ 核查 {fkpis.get('probed_entities', 0)} 家",
            f"近12个月有待核实事项 {fkpis.get('current_compliance_alerts', 0)} 家 · 历史及近期有相关记录 {fkpis.get('compliance_alerts', 0)} 家（详见 分支机构与相关记录 Sheet）",
        ])
    r = _table(
        ws1,
        r + 1,
        ["指标名称", "数值", "口径说明"],
        kpi_rows,
        [26, 28, 54],
        wrap_cols={2, 3},
    )

    if forensics.get("city_tier_penetration"):
        ws1.cell(r, 1, "二、各城市线级的门店数和占比").font = _SEC_FONT
        ct_rows = [[x["tier"], f"{x['city_count']} 城 / {x['store_count']} 店（{x['share_text']}）", x["note"]] for x in (forensics.get("city_tier_penetration") or [])]
        r = _table(ws1, r + 1, ["城市线级", "样本城市与门店占比", "口径说明"], ct_rows, [24, 34, 48], wrap_cols={2, 3})

    if forensics.get("whitespace_and_density"):
        ws1.cell(r, 1, "三、城市门店密度与样本省份").font = _SEC_FONT
        ws_rows = [[x["dimension"], x["detail"], x["note"]] for x in (forensics.get("whitespace_and_density") or [])]
        r = _table(ws1, r + 1, ["分析维度", "观测事实", "核验提示"], ws_rows, [26, 44, 44], wrap_cols={2, 3})

    ws1.cell(r, 1, "门店分布与样本说明").font = _SEC_FONT
    disc_rows = [["统计范围", d, "城市和省份分别统计"] for d in model["disclosures"]]
    ins_rows = [[i.get("feature", "-"), i.get("evidence", "-"), i.get("interpretation", "-")] for i in model["insights"]]
    _table(ws1, r + 1, ["洞察主题", "事实依据 / 口径提示", "说明"], disc_rows + ins_rows, [22, 44, 50], wrap_cols={2, 3})
    ws1.freeze_panes = "A6"

    # Optional Multi-Brand Comparison Sheet
    brand_comp = [x for x in (model.get("brand_comparison") or []) if isinstance(x, Mapping)]
    if brand_comp:
        region_sample = bool(ds.get("store_region_sample"))
        ws_bc = wb.create_sheet("多品牌对比分析")
        note = ("对比各品牌地区来源样本、人均消费与联系方式可用性" if region_sample
                else "各品牌独立检索线下门店，对比门店总量、区域覆盖、样本人均消费与联系方式可用性")
        rbc = _banner(ws_bc, 9, f"{model['subject_name']} · 多品牌线下门店横向对比", note)
        _table(
            ws_bc,
            rbc,
            ["品牌名称", "线下检索门店数", "官方连锁门店数", "入样门店数", "覆盖城市数", "覆盖省份数", "样本平均人均消费", "含联系方式比例", "核心城市样本"],
            [
                [
                    x.get("品牌名称"), "-" if region_sample else int(x.get("线下检索门店数") or 0),
                    x.get("官方连锁门店数", "-"),
                    x.get("样本门店数", "-"), x.get("覆盖城市数", "-"), x.get("覆盖省份数", "-"),
                    x.get("平均人均消费", "-"), x.get("含联系方式门店", "-"), x.get("核心城市样本", "-"),
                ]
                for x in brand_comp
            ],
            [20, 16, 16, 14, 16, 16, 18, 22, 30],
            wrap_cols={8, 9},
            center_cols={2, 3, 4, 5, 6, 7},
        )
        ws_bc.freeze_panes = "A5"

    # Sheet 2: 品牌与省市分布
    ws2 = wb.create_sheet("品牌与省市分布")
    r2 = _banner(ws2, 6, f"{model['subject_name']} · 餐饮品牌及门店分布", "城市和省份分别统计门店数")
    ws2.cell(r2, 1, "餐饮品牌及商场店占比").font = _SEC_FONT
    bf_map = {x["brand"]: x.get("mall_ratio", "-") for x in (forensics.get("brand_format_matrix") or []) if isinstance(x, Mapping)}
    r2 = _table(
        ws2,
        r2 + 1,
        ["品牌名称", "行业业态", "起源地", "门店数", "商场店数", "商场店占比(推算)"],
        [
            [
                b.get("品牌名称"),
                f"{b.get('一级类别') or '-'} / {b.get('二级类别') or '-'}",
                b.get("起源地"),
                b.get("门店数"),
                b.get("商场店数"),
                bf_map.get(str(b.get("品牌名称") or ""), "-"),
            ]
            for b in model["brands"]
        ],
        [24, 20, 14, 14, 14, 20],
        center_cols={3, 4, 5, 6},
        empty_msg="本次查询暂无该企业旗下餐饮品牌记录。",
    )
    ws2.cell(r2, 1, "城市分布独立统计").font = _SEC_FONT
    r2 = _table(
        ws2,
        r2 + 1,
        ["城市名称", "门店数量", "统计口径"],
        [[c["name"], c["value"], "城市口径独立统计"] for c in model["city_stats"]],
        [24, 14, 34],
        empty_msg="当前未返回城市维度分布。",
    )
    ws2.cell(r2, 1, "省份分布独立统计").font = _SEC_FONT
    _table(
        ws2,
        r2 + 1,
        ["省份名称", "门店数量", "统计口径"],
        [[p["name"], p["value"], "省份口径独立统计"] for p in model["province_stats"]],
        [24, 14, 34],
        empty_msg="当前未返回省份维度分布。",
    )
    ws2.freeze_panes = "A5"

    # Sheet 3: 线下门店明细
    ws3 = wb.create_sheet("线下门店明细")
    r3 = _banner(ws3, 10, f"{model['subject_name']} · 线下门店明细", f"共 {len(model['offline_records'])} 条门店记录，含品牌及联系方式是否公开")
    _table(
        ws3,
        r3,
        ["所属品牌", "店铺名称", "实际品牌", "店铺分类", "店铺状态", "联系方式可用", "实际地区", "实际地址", "商圈", "人均价格"],
        [
            [
                o.get("所属品牌") or o.get("实际品牌") or "-", o.get("店铺名称"), o.get("实际品牌"), o.get("店铺分类"), o.get("店铺状态"),
                o.get("联系方式可用", "-"), o.get("实际地区"), o.get("实际地址"), o.get("商圈"), o.get("人均价格"),
            ]
            for o in model["offline_records"]
        ],
        [16, 26, 16, 18, 12, 16, 18, 34, 18, 12],
        wrap_cols={2, 8},
        center_cols={1, 5, 6, 10},
        empty_msg="本次查询未取得单店明细。",
    )
    ws3.freeze_panes = "A5"

    # Sheet 4: 餐饮供应链线索 (STRICTLY omitted when extended_enabled=False / --basic-only)
    if extended_enabled:
        ws4 = wb.create_sheet("餐饮供应链线索")
        r4 = _banner(ws4, 5, f"{model['subject_name']} · 餐饮合作供应商", f"本表列出 {len(model['catering_suppliers'])} 条合作供应商记录")
        _table(
            ws4,
            r4,
            ["供应商名称", "供应品类 / 业务范围", "服务品牌", "所在地区", "关系备注"],
            [[s["supplier_name"], s["category"], s["brand"], s["region"], s["cooperation_note"]] for s in model["catering_suppliers"]],
            [32, 34, 18, 16, 30],
            wrap_cols={2, 5},
            empty_msg="本次查询暂无餐饮合作供应商记录。",
        )
        ws4.freeze_panes = "A5"

    # Sheet 5: Brand Parent Branch & Risk Penetration (STRICTLY omitted when deep_probe_enabled=False)
    if deep_probe_enabled and forensics:
        ws5 = wb.create_sheet("分支机构与相关记录")
        ps = forensics.get("parent_summary") if isinstance(forensics.get("parent_summary"), Mapping) else {}
        r5 = _banner(
            ws5, 8,
            f"{model['subject_name']} · 分支机构、对外投资及食品安全相关记录",
            f"母公司登记分支机构 {ps.get('branch_total', 0)} 家 ｜ 对外投资 {ps.get('invest_total', 0)} 家。当前存续及近12个月新记录与较早记录分列。",
        )
        e_probes = list(forensics.get("entity_probes") or [])
        if e_probes:
            ep_rows = [
                [
                    x.get("name"), x.get("role"), x.get("ratio"),
                    x.get("dual_verdict") or "未列核查结果",
                    x.get("current_risk_summary") or "未列当前存续或近12个月新增记录",
                    x.get("historical_risk_summary") or "未列12个月前的记录",
                    f"{x.get('penalty_count', 0)}（近12月 {x.get('penalties_current', 0)} / 历史 {x.get('penalties_historical', 0)}）",
                    x.get("litigation_summary"),
                ]
                for x in e_probes
            ]
            _table(
                ws5, r5,
                ["核查企业", "角色定位", "持股比例", "记录核查结果", "当前存续 / 近12月风险", "历史（12月前）风险", "行政处罚", "司法记录摘要"],
                ep_rows,
                [28, 18, 12, 26, 32, 32, 20, 28],
                wrap_cols={1, 4, 5, 6, 8},
                center_cols={2, 3, 7},
            )
        else:
            ws5.cell(r5, 1, f"已核查公开工商资料及司法记录（ {fkpis.get('probed_entities', 0)} 家主体），在已查范围内未发现行政处罚或高风险司法事项。").font = _MUTED_FONT
        ws5.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
