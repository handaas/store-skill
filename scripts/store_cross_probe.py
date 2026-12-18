#!/usr/bin/env python3
"""Cross-MCP brand parent branch/subsidiary footprint & food-safety/franchise risk probe for store-skill."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from common import format_source_ratio
import risk_time_split

from mcp_server_wrapper import local_stdio_env


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（store-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'STORE'
OWN_SERVER_DIR = 'store-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['store_bigdata_catering_suppliers', 'store_bigdata_company_restaurant_branches', 'store_bigdata_enterprise_branch_info', 'store_bigdata_enterprise_invest_info', 'store_bigdata_fuzzy_search', 'store_bigdata_litigation_risk_profile', 'store_bigdata_offline_store_search', 'store_bigdata_penalties', 'store_bigdata_restaurant_branch_stats'])
PRUNED_TOOLS = frozenset(['enterprise_risk_insight_score'])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py"

def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _pick_int(d: Mapping[str, Any], *keys: str) -> Optional[int]:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            iv = _int_val(d[k])
            if iv is not None:
                return iv
    return None


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        for k in ("resultList", "branchList", "investList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _total_of(raw: Any, fallback_len: int) -> int:
    obj = _as_result(raw)
    if isinstance(obj, dict):
        for k in ("total", "totalCount", "count"):
            iv = _int_val(obj.get(k))
            if iv is not None:
                return iv
    return fallback_len


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "store_bigdata_enterprise_branch_info": ("669fa757c629692bdb8d80b7",),
    "store_bigdata_enterprise_invest_info": ("669e5ee54efb02e6f96c7c9c",),
    "store_bigdata_litigation_risk_profile": ("66bb1aa834d3cd3e43928163",),
    "store_bigdata_penalties": ("66a24a59515324c521d6610d",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Persistent multi-server client scoped strictly to enterprise and enterprise-risk."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                from mcp_client import _make_sse_safe_http_client
                hc = await self._stack.enter_async_context(
                    _make_sse_safe_http_client(httpx, headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=local_stdio_env(), cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


def _build_entity_dual_record(
    name: str,
    role: str,
    ratio: str,
    pen_res: Any,
    lt_res: Any,
    *,
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute a single entity's dual-track (Current/12m vs Historical) compliance & food-safety summary."""
    lt = _as_result(lt_res) if not _is_err(lt_res) else {}
    lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
    pen_obj = _as_result(pen_res) if not _is_err(pen_res) else {}
    pen_rows = _first_list(pen_obj) if isinstance(pen_obj, (dict, list)) else []
    pen_cnt = 0
    if isinstance(pen_obj, dict):
        pen_cnt = _pick_int(pen_obj, "punishmentCount", "total", "totalCount", "count") or len(pen_rows)
    elif isinstance(pen_obj, list):
        pen_cnt = len(pen_rows)

    dual = risk_time_split.analyze_risk_bundle_dual(
        litigation_profile=lp if isinstance(lp, Mapping) else None,
        penalties=pen_obj if isinstance(pen_obj, (Mapping, list)) else None,
    )
    dims = dual.get("dimensions") or {}
    pen_dim = dims.get("penalties") or {}
    pen_cur = int(pen_dim.get("current") or 0)
    pen_hist = int(pen_dim.get("historical") or 0)

    ex_cnt = _pick_int(lp, "enforcementTotal", "executedCount", "bzxrCount") or 0
    sx_cnt = _pick_int(lp, "edTotal", "dishonestCount", "sxCount") or 0
    xg_cnt = _pick_int(lp, "limitedTotal", "limitHighCount", "xgCount") or 0
    kt_cnt = _pick_int(lp, "caKaitingTotal", "courtCount", "ktggCount") or 0
    jd_cnt = _pick_int(lp, "jdTotal") or 0
    ca_cnt = _pick_int(lp, "caTotal") or 0

    food_hits = sum(
        1 for r in pen_rows
        if any(k in json.dumps(r, ensure_ascii=False) for k in ("食品", "餐饮", "卫生", "食药", "市场监管", "消防", "卫生许可"))
    )

    cur_items = list(dual.get("current_items") or [])
    hist_items = list(dual.get("historical_items") or [])
    has_high_cur = any(it.get("severity") == "high" for it in cur_items)
    has_cur = len(cur_items) > 0

    cur_summary = "；".join(str(x.get("label") or "") for x in cur_items[:3]) if cur_items else "当前存续及近12月未见新增实质风险"
    hist_summary = "；".join(str(x.get("label") or "") for x in hist_items[:3]) if hist_items else "未检出12个月前历史记录"

    flags: List[str] = []
    if sx_cnt > 0 or xg_cnt > 0:
        flags.append(f"当前记录：失信 {sx_cnt} / 限高 {xg_cnt}")
    if food_hits > 0:
        flags.append(f"食安/市场监管处罚({food_hits}，近12月 {pen_cur} / 历史 {pen_hist})")
    elif pen_cnt > 0:
        flags.append(f"行政处罚({pen_cnt}，近12月 {pen_cur} / 历史 {pen_hist})")
    enf_dim = dims.get("enforcement") or {}
    if ex_cnt > 0:
        flags.append(f"被执行 {ex_cnt}（近12月 {enf_dim.get('current', 0)} / 历史 {enf_dim.get('historical', 0)}）")
    if kt_cnt > 0:
        kt_dim = dims.get("court_hearings") or {}
        flags.append(f"开庭 {kt_cnt}（近期 {kt_dim.get('current', 0)} / 历史 {kt_dim.get('historical', 0)}）")

    rec: Dict[str, Any] = {
        "name": name,
        "role": role,
        "ratio": ratio,
        "dual_verdict": str(dual.get("verdict") or "低风险清洁"),
        "current_risk_count": len(cur_items),
        "historical_risk_count": len(hist_items),
        "current_high_risk": has_high_cur,
        "current_risk_summary": cur_summary,
        "historical_risk_summary": hist_summary,
        "penalty_count": pen_cnt,
        "penalties_current": pen_cur,
        "penalties_historical": pen_hist,
        "food_safety_penalties": food_hits,
        "enforcement_total": ex_cnt,
        "dishonest_total": sx_cnt,
        "limited_total": xg_cnt,
        "kaiting_total": kt_cnt,
        "judgment_total": jd_cnt,
        "court_annc_total": ca_cnt,
        "litigation_summary": f"被执行 {ex_cnt} / 失信 {sx_cnt} / 限高 {xg_cnt} / 裁判 {jd_cnt} / 开庭 {kt_cnt}",
        "risk_flags": "；".join(flags) or "在已查公开记录中未发现行政处罚或高风险司法事项",
        "has_current_alert": has_high_cur or pen_cur > 0,
        "has_alert": bool(has_high_cur or pen_cnt > 0 or sx_cnt > 0 or xg_cnt > 0 or ex_cnt > 0),
        "risk_dual_track": dual,
    }
    if extra:
        rec.update(extra)
    return rec


async def _probe_async(enterprise: str, max_entities: int) -> Dict[str, Any]:
    errors: List[str] = []
    if not enterprise or enterprise == "-":
        return {
            "parent_summary": {},
            "entity_probes": [],
            "branch_rows": [],
            "invest_rows": [],
            "target_risk_dual": {},
            "probed_count": 0,
            "alert_count": 0,
            "current_alert_count": 0,
            "errors": [],
        }

    async with _SiblingClient(["own"]) as cli:
        br_res, inv_res = await asyncio.gather(
            cli.call("enterprise", "store_bigdata_enterprise_branch_info", {"keyword": enterprise}),
            cli.call("enterprise", "store_bigdata_enterprise_invest_info", {"keyword": enterprise}),
        )
        if _is_err(br_res) and _is_err(inv_res):
            errors.append("品牌母体分支/对外投资获取失败")

        br_rows = _first_list(br_res) if not _is_err(br_res) else []
        inv_rows = _first_list(inv_res) if not _is_err(inv_res) else []
        branch_total = _total_of(br_res, len(br_rows)) if not _is_err(br_res) else 0
        invest_total = _total_of(inv_res, len(inv_rows)) if not _is_err(inv_res) else 0

        # Select brand parent + top active operating subsidiaries (e.g., 餐饮/食品/供应链/区域管理)
        queue: List[Dict[str, str]] = [{"name": enterprise, "role": "品牌母体", "ratio": "100%"}]
        seen = {enterprise}
        for item in inv_rows:
            if len(queue) >= max_entities:
                break
            nm = _text(item.get("name") or item.get("entName") or item.get("investEnterprise"))
            if not nm or nm == "-" or nm in seen:
                continue
            st_raw = item.get("operStatus") or item.get("status")
            st = _text(st_raw.get("value") if isinstance(st_raw, Mapping) else st_raw) or "-"
            if any(bad in st for bad in ("注销", "吊销")):
                continue
            seen.add(nm)
            raw_ratio = item.get("ratio")
            if raw_ratio in (None, ""):
                raw_ratio = item.get("fundedRatio")
            if raw_ratio in (None, ""):
                raw_ratio = item.get("investmentRatio")
            queue.append({
                "name": nm,
                "role": "区域运营/供应链子公司",
                "ratio": format_source_ratio(raw_ratio),
            })

        async def _one(t: Dict[str, str]) -> Dict[str, Any]:
            nm = t["name"]
            pen_res, lt_res = await asyncio.gather(
                cli.call("enterprise-risk", "store_bigdata_penalties", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("enterprise-risk", "store_bigdata_litigation_risk_profile", {"matchKeyword": nm, "keywordType": "name"}),
            )
            if _is_err(pen_res) and _is_err(lt_res):
                errors.append(f"{nm}: 公开风控记录核查失败")
            return _build_entity_dual_record(nm, t["role"], t["ratio"], pen_res, lt_res)

        results = list(await asyncio.gather(*(_one(t) for t in queue[:max_entities])))

    target_dual = results[0].get("risk_dual_track") if results else {}
    return {
        "parent_summary": {
            "enterprise": enterprise,
            "branch_total": branch_total,
            "invest_total": invest_total,
        },
        "branch_rows": br_rows,
        "invest_rows": inv_rows,
        "target_risk_dual": target_dual or {},
        "entity_probes": results,
        "probed_count": len(results),
        "alert_count": sum(1 for x in results if x.get("has_alert")),
        "current_alert_count": sum(1 for x in results if x.get("has_current_alert")),
        "errors": errors[:10],
    }


async def _probe_entities_dual_async(entities: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    errors: List[str] = []
    clean_ents = [dict(e) for e in entities if isinstance(e, Mapping) and str(e.get("name") or "").strip()]
    if not clean_ents:
        return {"entity_probes": [], "probed_count": 0, "alert_count": 0, "current_alert_count": 0, "errors": []}

    async with _SiblingClient(["own"]) as cli:
        async def _one(e: Mapping[str, Any]) -> Dict[str, Any]:
            nm = str(e.get("name") or "").strip()
            role = str(e.get("role") or "核查主体").strip()
            ratio = str(e.get("ratio") or "-").strip()
            pen_res, lt_res = await asyncio.gather(
                cli.call("enterprise-risk", "store_bigdata_penalties", {"matchKeyword": nm, "keywordType": "name"}),
                cli.call("enterprise-risk", "store_bigdata_litigation_risk_profile", {"matchKeyword": nm, "keywordType": "name"}),
            )
            if _is_err(pen_res) and _is_err(lt_res):
                errors.append(f"{nm}: 公开风控核查失败")
            extra = {k: v for k, v in e.items() if k not in ("name", "role", "ratio")}
            return _build_entity_dual_record(nm, role, ratio, pen_res, lt_res, extra=extra)

        results = list(await asyncio.gather(*(_one(e) for e in clean_ents)))

    return {
        "entity_probes": results,
        "probed_count": len(results),
        "alert_count": sum(1 for x in results if x.get("has_alert")),
        "current_alert_count": sum(1 for x in results if x.get("has_current_alert")),
        "errors": errors[:10],
    }


def probe_entities_risk_dual(entities: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Synchronously screen an ordered list of entities (e.g. target + Top 6 catering suppliers) with dual-track risk split."""
    try:
        return asyncio.run(_probe_entities_dual_async(entities))
    except Exception as exc:
        return {
            "entity_probes": [],
            "probed_count": 0,
            "alert_count": 0,
            "current_alert_count": 0,
            "errors": [f"主体风险记录核查筛查异常: {exc}"],
        }


def probe_brand_parent_store(enterprise: str, *, max_entities: int = 10) -> Dict[str, Any]:
    """Synchronously probe brand parent branch/investment layout & dual-track compliance via own store MCP."""
    if not enterprise or enterprise == "-" or max_entities <= 0:
        return {
            "parent_summary": {},
            "branch_rows": [],
            "invest_rows": [],
            "target_risk_dual": {},
            "entity_probes": [],
            "probed_count": 0,
            "alert_count": 0,
            "current_alert_count": 0,
            "errors": [],
        }
    try:
        return asyncio.run(_probe_async(enterprise, max_entities=max_entities))
    except Exception as exc:
        return {
            "parent_summary": {},
            "branch_rows": [],
            "invest_rows": [],
            "target_risk_dual": {},
            "entity_probes": [],
            "probed_count": 0,
            "alert_count": 0,
            "current_alert_count": 0,
            "errors": [f"品牌母体分支与食安风控穿透异常: {exc}"],
        }
