#!/usr/bin/env python3
"""Deterministic Langfuse Trace & Observation Inspector for WorldQuant Brain.

Provides structured trace summary, ASCII hierarchical execution tree,
candidate alpha lifecycle tracking, and deep observation/subgraph inspection
without raw JSON context overflow.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, cast

from dotenv import dotenv_values


def _load_langfuse_credentials() -> tuple[str, str]:
    """Load Langfuse host and basic auth header from project environment."""
    env_vars = dotenv_values(".env")
    raw_host = env_vars.get("LANGFUSE_HOST") or os.getenv("LANGFUSE_HOST") or "http://127.0.0.1:3000"
    host = raw_host.rstrip("/")
    pub_key = env_vars.get("LANGFUSE_PUBLIC_KEY") or os.getenv("LANGFUSE_PUBLIC_KEY")
    sec_key = env_vars.get("LANGFUSE_SECRET_KEY") or os.getenv("LANGFUSE_SECRET_KEY")

    if not pub_key or not sec_key:
        print(
            "Error: LANGFUSE_PUBLIC_KEY or LANGFUSE_SECRET_KEY missing in .env or environment.\n"
            "Langfuse is not configured; inspect runs locally with "
            "`uv run python scripts/observe_run.py runs|summary|candidate|hypothesis|log`.",
            file=sys.stderr,
        )
        sys.exit(1)

    auth = base64.b64encode(f"{pub_key}:{sec_key}".encode()).decode()
    return host, f"Basic {auth}"


def _api_get(url: str, auth_header: str) -> dict[str, Any] | None:
    """Execute authenticated GET request to Langfuse API."""
    req = urllib.request.Request(
        url,
        headers={"Authorization": auth_header, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
            if isinstance(data, dict):
                return cast(dict[str, Any], data)
            return None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        print(f"Langfuse API HTTP {exc.code} for {url}: {exc.reason}", file=sys.stderr)
        return None
    except Exception as exc:
        print(
            f"Network error querying Langfuse API: {exc}\n"
            "If Langfuse is down, use `uv run python scripts/observe_run.py` (local DB and logs).",
            file=sys.stderr,
        )
        return None


def fetch_trace(trace_id: str, host: str, auth: str) -> dict[str, Any] | None:
    """Fetch complete trace object including nested observations."""
    return _api_get(f"{host}/api/public/traces/{trace_id}", auth)


def fetch_observation(obs_id: str, host: str, auth: str) -> dict[str, Any] | None:
    """Fetch single observation object."""
    return _api_get(f"{host}/api/public/observations/{obs_id}", auth)


# Stable observation names (ADR-222) and the id-carrying names of older traces.
_KIND_NAMES: dict[str, tuple[str, str]] = {
    "simulate": ("wq.simulate", "simulate_alpha:"),
    "evaluate": ("eval.candidate", "evaluate_alpha:"),
    "optimizer_step": ("optimizer.step", "optimizer:step:"),
    "optimizer_variant": ("optimizer.variant", "optimizer:variant:"),
    "robustness": ("robustness.test", "robustness:test:"),
}


def _is_kind(obs: dict[str, Any], kind: str) -> bool:
    """True when the observation is of ``kind`` under the current or the legacy name."""
    name = str(obs.get("name", ""))
    stable, legacy_prefix = _KIND_NAMES[kind]
    return name == stable or name.startswith(legacy_prefix)


def _obs_candidate_id(obs: dict[str, Any], kind: str) -> str:
    """Candidate id from metadata/input, falling back to a legacy id-carrying name."""
    for key in ("metadata", "input"):
        raw = obs.get(key)
        if isinstance(raw, dict) and raw.get("candidate_id"):
            return str(raw["candidate_id"])
    name = str(obs.get("name", ""))
    _, legacy_prefix = _KIND_NAMES[kind]
    return name[len(legacy_prefix):] if name.startswith(legacy_prefix) else ""


def _is_iteration(obs: dict[str, Any]) -> bool:
    name = str(obs.get("name", ""))
    return name == "iteration" or name.startswith(("worldquant:iteration-", "worldquant:cycle-"))


def _is_cycle(obs: dict[str, Any]) -> bool:
    name = str(obs.get("name", ""))
    return name.startswith(("cycle-", "generation-"))


def _base_run_id(run_id: str) -> str:
    """Session id of a run: lane run ids ``<base>-laneN`` share the base id."""
    head, sep, tail = run_id.rpartition("-lane")
    return head if sep and tail.isdigit() else run_id


def fetch_session_traces(session_id: str, host: str, auth: str, limit: int = 100) -> list[dict[str, Any]]:
    """Traces of one run session, oldest first."""
    data = _api_get(
        f"{host}/api/public/traces?sessionId={urllib.parse.quote(session_id)}&limit={limit}&orderBy=timestamp.asc",
        auth,
    )
    traces = data.get("data") if data else None
    return [t for t in traces if isinstance(t, dict)] if isinstance(traces, list) else []


def print_session(session_id: str, traces: list[dict[str, Any]]) -> None:
    """One line per cycle trace of a run (all lanes), then the run summary line."""
    print("=" * 84)
    print(f"RUN SESSION: {session_id} ({len(traces)} traces)")
    print("-" * 84)
    if not traces:
        print("  No traces found for this session.")
        print("=" * 84)
        return
    summary_line = None
    for t in traces[:100]:
        raw_out = t.get("output")
        out: dict[str, Any] = cast(dict[str, Any], raw_out) if isinstance(raw_out, dict) else {}
        raw_meta = t.get("metadata")
        meta: dict[str, Any] = cast(dict[str, Any], raw_meta) if isinstance(raw_meta, dict) else {}
        headline = str(out.get("summary") or out.get("status") or "")[:90]
        started = str(t.get("timestamp") or "").replace("T", " ")[:19]
        lane = meta.get("lane")
        lane_str = f"lane{lane}" if lane not in (None, "", "None") else "-"
        line = (
            f"  [{started}] {str(t.get('name', 'unnamed')):<26} {lane_str:<6} "
            f"{str(t.get('id', ''))[:12]:<12} {format_duration(float(t.get('latency') or 0.0)):>9}  {headline}"
        )
        if t.get("name") == "worldquant.run_summary":
            summary_line = line
        else:
            print(line)
    if summary_line:
        print("-" * 84)
        print(summary_line)
    print("=" * 84)


def _smart_truncate(val: Any, max_len: int = 300, full: bool = False) -> Any:
    """Recursively truncate long string fields to avoid context blowup."""
    if full:
        return val
    if isinstance(val, str):
        if len(val) > max_len:
            return val[:max_len] + f"... [truncated {len(val) - max_len} chars]"
        return val
    if isinstance(val, dict):
        return {k: _smart_truncate(v, max_len, full) for k, v in val.items()}
    if isinstance(val, list):
        if len(val) > 20:
            truncated_list = [_smart_truncate(x, max_len, full) for x in val[:20]]
            truncated_list.append(f"... [{len(val) - 20} items omitted]")
            return truncated_list
        return [_smart_truncate(x, max_len, full) for x in val]
    return val


def format_duration(seconds: float | None) -> str:
    """Format duration in seconds into human-readable string."""
    if seconds is None:
        return "N/A"
    if seconds < 60:
        return f"{seconds:.2f}s"
    minutes = int(seconds // 60)
    rem_sec = seconds % 60
    if minutes < 60:
        return f"{minutes}m {rem_sec:.1f}s"
    hours = int(minutes // 60)
    rem_min = minutes % 60
    return f"{hours}h {rem_min}m"


def print_summary(trace: dict[str, Any], obs_list: list[dict[str, Any]]) -> None:
    """Print high-level trace KPIs, timing, token counts, and quantitative metrics."""
    tid = str(trace.get("id", "N/A"))
    name = str(trace.get("name", "N/A"))
    session_id = str(trace.get("sessionId", "N/A"))
    user_id = str(trace.get("userId", "N/A"))
    timestamp = str(trace.get("timestamp", "N/A"))
    latency: float = float(trace.get("latency") or 0.0)
    total_cost: float = float(trace.get("totalCost") or 0.0)

    print("=" * 84)
    print(f"TRACE SUMMARY: {tid}")
    print(f"Name      : {name}")
    print(f"Session   : {session_id} (run_id)")
    print(f"User      : {user_id}")
    print(f"Started   : {timestamp} | Duration: {format_duration(latency)}")
    print(f"Total Cost: ${total_cost:.4f}")
    raw_trace_out = trace.get("output")
    if isinstance(raw_trace_out, dict) and raw_trace_out.get("summary"):
        print(f"Outcome   : {str(raw_trace_out['summary'])[:120]}")
    print("-" * 84)

    types_counter = Counter(str(o.get("type", "UNKNOWN")) for o in obs_list)
    print("OBSERVATION COUNTS:")
    for t, c in sorted(types_counter.items()):
        print(f"  • {t:<12}: {c:3d}")

    prompt_tokens = sum(int(o.get("promptTokens") or 0) for o in obs_list if o.get("type") == "GENERATION")
    completion_tokens = sum(int(o.get("completionTokens") or 0) for o in obs_list if o.get("type") == "GENERATION")
    models_set: set[str] = {str(o.get("model")) for o in obs_list if o.get("model")}
    models = sorted(list(models_set))

    print("-" * 84)
    print("LLM RESOURCE TELEMETRY:")
    print(f"  Prompt Tokens    : {prompt_tokens:,}")
    print(f"  Completion Tokens: {completion_tokens:,}")
    print(f"  Total LLM Tokens : {prompt_tokens + completion_tokens:,}")
    if models:
        print(f"  Models Used      : {', '.join(models)}")

    sims = [o for o in obs_list if _is_kind(o, "simulate")]
    evals = [o for o in obs_list if _is_kind(o, "evaluate")]
    opts = [
        o for o in obs_list
        if _is_kind(o, "optimizer_step") or str(o.get("name", "")) == "optimize_agent"
    ]
    opt_variants = [o for o in obs_list if _is_kind(o, "optimizer_variant")]

    candidates: set[str] = set()
    for o in obs_list:
        raw_meta = o.get("metadata")
        meta: dict[str, Any] = cast(dict[str, Any], raw_meta) if isinstance(raw_meta, dict) else {}
        raw_inp = o.get("input")
        inp: dict[str, Any] = cast(dict[str, Any], raw_inp) if isinstance(raw_inp, dict) else {}
        raw_out = o.get("output")
        out: dict[str, Any] = cast(dict[str, Any], raw_out) if isinstance(raw_out, dict) else {}
        cid = meta.get("candidate_id") or inp.get("candidate_id") or out.get("candidate_id")
        if cid:
            candidates.add(str(cid))

    sim_statuses: Counter[str] = Counter()
    for s in sims:
        raw_s_out = s.get("output")
        out_dict: dict[str, Any] = cast(dict[str, Any], raw_s_out) if isinstance(raw_s_out, dict) else {}
        status = str(out_dict.get("status", "UNKNOWN"))
        sim_statuses[status] += 1

    harvest_cycles = [o for o in obs_list if _is_iteration(o)]
    gen_spans = [o for o in obs_list if _is_cycle(o)]
    if not gen_spans:
        iter_ids = {
            str(o.get("metadata", {}).get("iteration_id"))
            for o in obs_list
            if isinstance(o.get("metadata"), dict) and o.get("metadata", {}).get("iteration_id")
        }
        gen_count = len(iter_ids) if iter_ids else 1
    else:
        gen_count = len(gen_spans)

    print("-" * 84)
    print("QUANTITATIVE DOMAIN METRICS:")
    if harvest_cycles or gen_count > 1:
        print(f"  Harvest Cycles (Outer)    : {len(harvest_cycles) or 1}")
        print(f"  Graph Generations (Inner) : {gen_count}")
    print(f"  Unique Candidates Explored: {len(candidates)}")
    print(f"  Total Simulations Run     : {len(sims)} (Status: {dict(sim_statuses)})")
    print(f"  Total Evaluations Run     : {len(evals)}")
    opts_detail = f" (Variants Tested: {len(opt_variants)})" if opt_variants else ""
    print(f"  Optimizer Steps Run       : {len(opts)}{opts_detail}")

    alpha_ids_by_candidate: dict[str, str] = {}
    for s in sims:
        raw_s_out = s.get("output")
        if isinstance(raw_s_out, dict):
            aid = raw_s_out.get("alpha_id")
            s_name = _obs_candidate_id(s, "simulate")
            if aid and s_name:
                alpha_ids_by_candidate[s_name] = str(aid)

    eval_data: list[tuple[str, bool, float | None, float | None, float | None, float | None, list[str]]] = []
    for ev in evals:
        raw_ev_out = ev.get("output")
        out_eval: dict[str, Any] = cast(dict[str, Any], raw_ev_out) if isinstance(raw_ev_out, dict) else {}
        cid = _obs_candidate_id(ev, "evaluate")
        passed = bool(out_eval.get("passed", False))
        sh_val = out_eval.get("sharpe")
        fit_val = out_eval.get("fitness")
        to_val = out_eval.get("turnover")
        ret_val = out_eval.get("returns")
        reasons_raw = out_eval.get("rejection_reasons")
        reasons: list[str] = [str(r) for r in reasons_raw] if isinstance(reasons_raw, list) else []

        sh_flt = float(sh_val) if sh_val is not None else None
        fit_flt = float(fit_val) if fit_val is not None else None
        to_flt = float(to_val) if to_val is not None else None
        ret_flt = float(ret_val) if ret_val is not None else None

        eval_data.append((cid, passed, sh_flt, fit_flt, to_flt, ret_flt, reasons))

    if eval_data:
        print("\nTOP CANDIDATES EVALUATED (Ranked by Sharpe):")
        sorted_evals = sorted(
            [e for e in eval_data if e[2] is not None],
            key=lambda x: x[2] if x[2] is not None else -999.0,
            reverse=True,
        )
        for cid, passed, sh, fit, to, ret, r in sorted_evals[:8]:
            verdict = "PASS" if passed else "FAIL"
            r_str = f"reasons={r[:2]}" if r else ""
            ret_str = f"{ret*100:.1f}%" if ret is not None else "N/A"
            to_str = f"{to*100:.1f}%" if to is not None else "N/A"
            sh_str = f"{sh:.2f}" if sh is not None else "N/A"
            fit_str = f"{fit:.2f}" if fit is not None else "N/A"
            aid = alpha_ids_by_candidate.get(cid)
            aid_str = f" | Alpha ID: {aid}" if aid else ""
            print(f"  [{verdict:<4}] {cid:<40} Sharpe: {sh_str:<5} | Fitness: {fit_str:<5} | Ret: {ret_str:<6} | TO: {to_str:<6}{aid_str} {r_str}")

    # Aggregate Top Optimizer & Robustness Variants
    variant_data: list[dict[str, Any]] = []
    seen_var_ids: set[str] = set()
    for s in sims:
        s_name = _obs_candidate_id(s, "simulate")
        if "-opt-" in s_name or "robustness:" in s_name:
            s_out = s.get("output")
            if isinstance(s_out, dict):
                m = s_out.get("metrics")
                if isinstance(m, dict) and m.get("sharpe") is not None:
                    seen_var_ids.add(s_name)
                    variant_data.append({
                        "id": s_name,
                        "alpha_id": s_out.get("alpha_id"),
                        "sharpe": float(m.get("sharpe") or 0.0),
                        "fitness": float(m.get("fitness") or 0.0),
                        "turnover": float(m.get("turnover") or 0.0),
                        "returns": float(m.get("returns") or 0.0),
                        "margin": float(m.get("margin") or 0.0),
                        "status": str(s_out.get("status", "SUCCEEDED")),
                    })
    for v in opt_variants:
        v_name = _obs_candidate_id(v, "optimizer_variant")
        if v_name not in seen_var_ids:
            v_out = v.get("output")
            if isinstance(v_out, dict) and v_out.get("sharpe") is not None:
                seen_var_ids.add(v_name)
                variant_data.append({
                    "id": v_name,
                    "alpha_id": alpha_ids_by_candidate.get(v_name),
                    "sharpe": float(v_out.get("sharpe") or 0.0),
                    "fitness": float(v_out.get("fitness") or 0.0),
                    "turnover": float(v_out.get("turnover") or 0.0),
                    "returns": float(v_out.get("returns") or 0.0),
                    "margin": float(v_out.get("margin") or 0.0),
                    "status": str(v_out.get("status", "EVALUATED")),
                })

    if variant_data:
        print("\nTOP OPTIMIZER & ROBUSTNESS VARIANTS (Ranked by Sharpe):")
        sorted_variants = sorted(variant_data, key=lambda x: x["sharpe"], reverse=True)
        for var in sorted_variants[:8]:
            v_sh = f"{var['sharpe']:.2f}"
            v_fit = f"{var['fitness']:.2f}"
            v_ret = f"{var['returns']*100:.1f}%" if var['returns'] else "N/A"
            v_to = f"{var['turnover']*100:.1f}%" if var['turnover'] else "N/A"
            v_mar = f"{var['margin']*10000:.1f} bps" if var['margin'] else "N/A"
            aid = var.get("alpha_id")
            aid_str = f" | Alpha ID: {aid}" if aid else ""
            print(f"  • {var['id']:<46} Sharpe: {v_sh:<5} | Fitness: {v_fit:<5} | Ret: {v_ret:<6} | TO: {v_to:<6} | Margin: {v_mar:<9}{aid_str}")

    print("=" * 84)


def print_tree(
    obs_list: list[dict[str, Any]],
    max_depth: int | None = None,
    filter_type: str | None = None,
    filter_name: str | None = None,
) -> None:
    """Print ASCII tree representation of execution flow."""
    obs_by_id = {str(o["id"]): o for o in obs_list if "id" in o}
    children_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    roots: list[dict[str, Any]] = []

    unresolved_parents: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for o in obs_list:
        pid = o.get("parentObservationId")
        pid_str = str(pid) if pid else None
        if not pid_str:
            roots.append(o)
        elif pid_str not in obs_by_id:
            unresolved_parents[pid_str].append(o)
        else:
            children_map[pid_str].append(o)

    for pid_str, unres_children in unresolved_parents.items():
        if len(unres_children) == 1:
            roots.append(unres_children[0])
            continue
        iter_id = None
        for ch in unres_children:
            meta = ch.get("metadata") or {}
            if isinstance(meta, dict) and meta.get("iteration_id"):
                iter_id = meta["iteration_id"]
                break
        label = f"iteration:{iter_id} (IN_PROGRESS)" if iter_id else f"parent_span:{pid_str[:8]} (IN_PROGRESS)"
        synth_parent = {
            "id": pid_str,
            "type": "CHAIN",
            "name": label,
            "latency": sum(float(ch.get("latency") or 0.0) for ch in unres_children),
            "startTime": min(str(ch.get("startTime") or "") for ch in unres_children),
            "output": {"status": "RUNNING"},
        }
        roots.append(synth_parent)
        children_map[pid_str].extend(unres_children)

    def _render_node(node: dict[str, Any], prefix: str, is_last: bool, depth: int) -> None:
        if max_depth is not None and depth > max_depth:
            return

        connector = "└── " if is_last else "├── "
        n_name = str(node.get("name", "unnamed"))
        n_type = str(node.get("type", "SPAN"))
        n_lat: float = float(node.get("latency") or 0.0)
        oid = str(node.get("id", ""))[:8]
        level = str(node.get("level", "DEFAULT"))
        lvl_str = f" [{level}]" if level != "DEFAULT" else ""

        raw_out = node.get("output")
        out: dict[str, Any] = cast(dict[str, Any], raw_out) if isinstance(raw_out, dict) else {}
        extra: list[str] = []
        if "status" in out:
            extra.append(f"status={out['status']}")
        if "passed" in out:
            extra.append("PASSED" if out["passed"] else "FAILED")
        if "sharpe" in out and out["sharpe"] is not None:
            extra.append(f"Sharpe={out['sharpe']}")
        if "fitness" in out and out["fitness"] is not None:
            extra.append(f"Fit={out['fitness']}")
        if "best_sharpe" in out and out["best_sharpe"] is not None:
            extra.append(f"best_Sharpe={out['best_sharpe']}")
        if "decision" in out and out["decision"]:
            extra.append(f"decision={out['decision']}")
        if "final_inner_generation" in out and out["final_inner_generation"]:
            extra.append(f"generations={out['final_inner_generation']}")
        if "error_code" in out and out["error_code"]:
            extra.append(f"err={out['error_code']}")
        status_message = node.get("statusMessage")
        if status_message:
            extra_str = f" -> {str(status_message)[:140]}"
        else:
            extra_str = f" -> ({', '.join(extra)})" if extra else ""

        matches_filter = True
        if filter_type and filter_type.upper() != n_type.upper():
            matches_filter = False
        if filter_name and filter_name.lower() not in n_name.lower():
            matches_filter = False

        if matches_filter:
            print(f"{prefix}{connector}[{n_type:<10}] {n_name} ({oid}, {format_duration(n_lat)}){lvl_str}{extra_str}")

        child_prefix = prefix + ("    " if is_last else "│   ")
        node_id_str = str(node.get("id", ""))
        children = sorted(children_map[node_id_str], key=lambda x: str(x.get("startTime") or ""))
        for i, child in enumerate(children):
            _render_node(child, child_prefix, i == len(children) - 1, depth + 1)

    print("EXECUTION HIERARCHY TREE:")
    sorted_roots = sorted(roots, key=lambda x: str(x.get("startTime") or ""))
    for i, root in enumerate(sorted_roots):
        _render_node(root, "", i == len(sorted_roots) - 1, depth=1)


def print_candidate_flow(obs_list: list[dict[str, Any]], candidate_id: str) -> None:
    """Print complete chronological lifecycle of a specific alpha candidate."""
    matched = []
    for o in obs_list:
        content_str = (
            str(o.get("name", ""))
            + " "
            + json.dumps(o.get("input", ""))
            + " "
            + json.dumps(o.get("output", ""))
            + " "
            + json.dumps(o.get("metadata", ""))
        )
        if candidate_id in content_str:
            matched.append(o)

    if not matched:
        print(f"No observations found touching candidate '{candidate_id}'.")
        return

    print("=" * 84)
    print(f"CANDIDATE LIFECYCLE: {candidate_id}")
    print(f"Found {len(matched)} observation events:")
    print("-" * 84)

    sorted_matched = sorted(matched, key=lambda x: str(x.get("startTime") or ""))
    for m in sorted_matched:
        oid = str(m.get("id", ""))[:8]
        ntype = str(m.get("type", "SPAN"))
        name = str(m.get("name", "unnamed"))
        lat: float = float(m.get("latency") or 0.0)
        st = str(m.get("startTime") or "").split("T")[-1].replace("Z", "")
        raw_m_out = m.get("output")
        out: dict[str, Any] = cast(dict[str, Any], raw_m_out) if isinstance(raw_m_out, dict) else {}

        details: list[str] = []
        if "status" in out:
            details.append(f"status: {out['status']}")
        if "passed" in out:
            details.append("PASS" if out["passed"] else "FAIL")
        if "sharpe" in out and out["sharpe"] is not None:
            details.append(f"Sharpe: {out['sharpe']}")
        if "fitness" in out and out["fitness"] is not None:
            details.append(f"Fitness: {out['fitness']}")
        if "turnover" in out and out["turnover"] is not None:
            details.append(f"Turnover: {out['turnover']}")
        if "metrics" in out and isinstance(out["metrics"], dict):
            m = out["metrics"]
            if "sharpe" in m and m["sharpe"] is not None:
                details.append(f"Sharpe: {m['sharpe']}")
            if "fitness" in m and m["fitness"] is not None:
                details.append(f"Fitness: {m['fitness']}")
            if "turnover" in m and m["turnover"] is not None:
                details.append(f"Turnover: {m['turnover']}")
            if "returns" in m and m["returns"] is not None:
                details.append(f"Ret: {m['returns']*100:.1f}%")
        if "alpha_id" in out and out["alpha_id"]:
            aid = str(out["alpha_id"])
            details.append(f"alpha_id: {aid} (https://platform.worldquantbrain.com/alphas/{aid})")
        if "rejection_reasons" in out and out["rejection_reasons"]:
            r_list = out["rejection_reasons"] if isinstance(out["rejection_reasons"], list) else [str(out["rejection_reasons"])]
            details.append(f"reasons: {r_list[:2]}")
        if "error_code" in out and out["error_code"]:
            details.append(f"error: {out['error_code']}")
        if "expression" in out and isinstance(out["expression"], str):
            details.append(f"expr: {out['expression'][:60]}...")

        det_str = f" | {', '.join(details)}" if details else ""
        print(f"[{st[:8]}] [{ntype:<10}] {name:<46} ({oid}, {format_duration(lat)}){det_str}")

    print("=" * 84)


def print_recent(obs_list: list[dict[str, Any]], count: int = 10) -> None:
    """Print the N most recent observations sorted by startTime descending."""
    sorted_obs = sorted(
        obs_list,
        key=lambda o: str(o.get("startTime") or o.get("endTime") or ""),
        reverse=True,
    )
    recent = sorted_obs[:count]
    print("=" * 84)
    print(f"MOST RECENT OBSERVATIONS (Showing latest {len(recent)} of {len(obs_list)} total):")
    print("-" * 84)
    for idx, o in enumerate(recent, 1):
        oid = str(o.get("id", ""))[:8]
        ntype = str(o.get("type", "SPAN"))
        name = str(o.get("name", "unnamed"))
        lat = format_duration(float(o.get("latency") or 0.0))
        st = str(o.get("startTime") or "").split("T")[-1].replace("Z", "")[:8]
        raw_out = o.get("output")
        out: dict[str, Any] = cast(dict[str, Any], raw_out) if isinstance(raw_out, dict) else {}
        status = str(out.get("status") or ("COMPLETED" if o.get("endTime") else "RUNNING"))

        detail_items: list[str] = []
        if "alpha_id" in out and out["alpha_id"]:
            detail_items.append(f"alpha_id={out['alpha_id']}")
        if "metrics" in out and isinstance(out["metrics"], dict):
            m = out["metrics"]
            if "sharpe" in m and m["sharpe"] is not None:
                detail_items.append(f"Sharpe={m['sharpe']}")
            if "fitness" in m and m["fitness"] is not None:
                detail_items.append(f"Fit={m['fitness']}")
        elif "sharpe" in out and out["sharpe"] is not None:
            detail_items.append(f"Sharpe={out['sharpe']}")
            if "fitness" in out and out["fitness"] is not None:
                detail_items.append(f"Fit={out['fitness']}")
        if "error_code" in out and out["error_code"]:
            detail_items.append(f"error={str(out['error_code'])[:35]}")

        det_str = f" | {', '.join(detail_items)}" if detail_items else ""
        print(f"[{idx:2d}] [{st}] [{ntype:<10}] {name:<46} ({oid}, {lat}) [{status}]{det_str}")
    print("=" * 84)


def print_errors(obs_list: list[dict[str, Any]]) -> None:
    """Print all errors, warnings, failed simulations, and rejected checks."""
    errors = []
    for o in obs_list:
        lvl = str(o.get("level", "DEFAULT"))
        status_msg = o.get("statusMessage")
        raw_o_out = o.get("output")
        out: dict[str, Any] = cast(dict[str, Any], raw_o_out) if isinstance(raw_o_out, dict) else {}
        status = str(out.get("status", ""))
        error_code = out.get("error_code")
        passed = out.get("passed")

        is_error = False
        reasons: list[str] = []
        if lvl in ("ERROR", "WARNING"):
            is_error = True
            reasons.append(f"level={lvl}")
            if status_msg:
                reasons.append(f"msg={status_msg}")
        if status in ("ERROR", "UNKNOWN_EXTERNAL_RESULT", "FAILED"):
            is_error = True
            reasons.append(f"status={status}")
        if error_code:
            is_error = True
            reasons.append(f"error_code={error_code}")
        if passed is False and out.get("rejection_reasons"):
            reasons_raw = out.get("rejection_reasons")
            r_list = reasons_raw if isinstance(reasons_raw, list) else [str(reasons_raw)]
            is_error = True
            reasons.append(f"rejected={r_list[:2]}")

        if is_error:
            errors.append((o, reasons))

    print("=" * 84)
    print(f"TRACE FAILURE & DIAGNOSTIC AUDIT (Found {len(errors)} issues):")
    print("-" * 84)

    if not errors:
        print("  ✓ No explicit errors, warnings, or failed simulations found in trace observations.")
        print("=" * 84)
        return

    for o, reasons in errors:
        oid = str(o.get("id", ""))[:8]
        ntype = str(o.get("type", "SPAN"))
        name = str(o.get("name", "unnamed"))
        lat: float = float(o.get("latency") or 0.0)
        reason_str = " | ".join(reasons)
        print(f"  • [{ntype:<10}] {name} ({oid}, {format_duration(lat)}) -> {reason_str}")

    print("=" * 84)


def print_llm_generations(obs_list: list[dict[str, Any]], filter_name: str | None = None) -> None:
    """Print chronological summary of all LLM generation calls in the trace."""
    gens = [o for o in obs_list if o.get("type") == "GENERATION"]
    if filter_name:
        gens = [g for g in gens if filter_name.lower() in str(g.get("name", "")).lower()]

    sorted_gens = sorted(gens, key=lambda x: str(x.get("startTime") or ""))

    total_prompt_tok = sum(int(g.get("promptTokens") or 0) for g in gens)
    total_comp_tok = sum(int(g.get("completionTokens") or 0) for g in gens)
    total_cost = sum(float(g.get("calculatedTotalCost") or g.get("totalCost") or 0.0) for g in gens)

    print("=" * 84)
    print(f"LLM GENERATIONS TELEMETRY ({len(gens)} calls total):")
    print(f"Prompt Tokens: {total_prompt_tok:,} | Completion: {total_comp_tok:,} | Total Cost: ${total_cost:.4f}")
    print("-" * 84)

    if not sorted_gens:
        print("  No LLM generation calls found matching criteria.")
        print("=" * 84)
        return

    for idx, g in enumerate(sorted_gens, 1):
        gid = str(g.get("id", ""))[:8]
        name = str(g.get("name", "unnamed_llm"))
        model = str(g.get("model", "unknown_model"))
        lat = format_duration(float(g.get("latency") or 0.0))
        st = str(g.get("startTime") or "").split("T")[-1].replace("Z", "")[:8]
        p_tok = g.get("promptTokens") or 0
        c_tok = g.get("completionTokens") or 0
        cost_val = float(g.get("calculatedTotalCost") or g.get("totalCost") or 0.0)

        # Extract output summary preview
        out_raw = g.get("output")
        out_summary = ""
        if isinstance(out_raw, dict):
            if "expression" in out_raw:
                out_summary = f"expr: {str(out_raw['expression'])[:80]}..."
            elif "cartography_status" in out_raw:
                fields_cnt = len(out_raw.get("final_selected_fields", []))
                out_summary = f"status: {out_raw['cartography_status']} ({fields_cnt} fields mapped)"
            elif "hypotheses" in out_raw and isinstance(out_raw["hypotheses"], list):
                out_summary = f"generated {len(out_raw['hypotheses'])} hypotheses"
            elif "reasoning_summary" in out_raw:
                out_summary = str(out_raw["reasoning_summary"])[:90]
            elif "rationale" in out_raw:
                out_summary = str(out_raw["rationale"])[:90]
            else:
                first_k = next(iter(out_raw.keys()), "")
                out_summary = f"{first_k}: {str(out_raw[first_k])[:80]}"
        elif isinstance(out_raw, str):
            out_summary = out_raw.strip().replace("\n", " ")[:90]
        elif isinstance(out_raw, list):
            out_summary = f"[{len(out_raw)} items returned]"

        print(f"[{idx:2d}] [{st}] {name:<36} ({gid}, {lat}, ${cost_val:.4f})")
        print(f"     Model: {model} | Tokens: {p_tok} in / {c_tok} out")
        if out_summary:
            print(f"     └─ Output: {out_summary}")

    print("=" * 84)


def _format_generation_messages(inp_raw: Any) -> list[tuple[str, str]]:
    """Normalize and extract role-content message pairs from LLM input payload."""
    messages: list[tuple[str, str]] = []
    if isinstance(inp_raw, list):
        for item in inp_raw:
            if isinstance(item, dict):
                role = str(item.get("role", "message")).upper()
                content = str(item.get("content", ""))
                messages.append((role, content))
            else:
                messages.append(("ITEM", str(item)))
    elif isinstance(inp_raw, dict):
        if "messages" in inp_raw and isinstance(inp_raw["messages"], list):
            for item in inp_raw["messages"]:
                if isinstance(item, dict):
                    role = str(item.get("role", "message")).upper()
                    content = str(item.get("content", ""))
                    messages.append((role, content))
        else:
            for k, v in inp_raw.items():
                messages.append((str(k).upper(), str(v)))
    elif isinstance(inp_raw, str):
        messages.append(("PROMPT", inp_raw))
    return messages


def print_observation_detail(
    obs: dict[str, Any],
    full: bool = False,
    prompt_only: bool = False,
    output_only: bool = False,
) -> None:
    """Print structured deep dive of a single observation with specialized LLM rendering."""
    oid = str(obs.get("id", "N/A"))
    trace_id = str(obs.get("traceId", "N/A"))
    name = str(obs.get("name", "N/A"))
    otype = str(obs.get("type", "N/A"))
    level = str(obs.get("level", "DEFAULT"))
    parent_id = obs.get("parentObservationId")
    latency: float = float(obs.get("latency") or 0.0)
    start_time = str(obs.get("startTime", "N/A"))
    end_time = str(obs.get("endTime", "N/A"))

    # Dedicated prompt-only mode for LLM generation
    if prompt_only:
        messages = _format_generation_messages(obs.get("input"))
        print("=" * 84)
        print(f"CLEAN PROMPT & CONTEXT FOR: {oid} ({name})")
        print("=" * 84)
        for role, content in messages:
            print(f"\n--- [{role}] ---")
            print(content)
        print("=" * 84)
        return

    # Dedicated output-only mode
    if output_only:
        out_raw = obs.get("output")
        print("=" * 84)
        print(f"RAW OUTPUT COMPLETION FOR: {oid} ({name})")
        print("=" * 84)
        if isinstance(out_raw, (dict, list)):
            print(json.dumps(out_raw, indent=2, ensure_ascii=False))
        else:
            print(str(out_raw))
        print("=" * 84)
        return

    print("=" * 84)
    print(f"OBSERVATION DETAIL: {oid}")
    print(f"Name      : {name}")
    print(f"Type      : {otype} | Level: {level}")
    print(f"Trace ID  : {trace_id}")
    print(f"Parent ID : {parent_id or 'None (Root Node)'}")
    print(f"Latency   : {format_duration(latency)}")
    print(f"Timeline  : {start_time} -> {end_time}")

    if otype == "GENERATION":
        print("-" * 84)
        print("GENERATION METADATA:")
        print(f"  Model            : {obs.get('model')}")
        print(f"  Prompt Tokens    : {obs.get('promptTokens')}")
        print(f"  Completion Tokens: {obs.get('completionTokens')}")
        cost_val = obs.get("calculatedTotalCost") or obs.get("totalCost") or 0.0
        cost: float = float(cost_val)
        print(f"  Total Cost       : ${cost:.5f}")

        # Specialized Clean LLM Conversation Display
        messages = _format_generation_messages(obs.get("input"))
        print("-" * 84)
        print(f"LLM INPUT CONVERSATION ({len(messages)} messages):")
        max_prompt_len = 1000 if not full else 999999
        for i, (role, content) in enumerate(messages, 1):
            char_count = len(content)
            print(f"\n--- [MESSAGE {i}: {role} ({char_count:,} chars)] ---")
            if not full and char_count > max_prompt_len:
                print(content[:max_prompt_len].strip())
                print(f"\n... [truncated {char_count - max_prompt_len:,} chars. Use --full or --prompt to view complete text]")
            else:
                print(content.strip())

        # If tools available in input
        raw_inp = obs.get("input")
        if isinstance(raw_inp, dict) and "tools" in raw_inp:
            raw_tools = raw_inp.get("tools")
            if isinstance(raw_tools, list):
                tool_names: list[str] = []
                for t in raw_tools:
                    if isinstance(t, dict):
                        fn_obj = t.get("function")
                        name_str = (fn_obj.get("name") if isinstance(fn_obj, dict) else None) or t.get("name", "tool")
                        tool_names.append(str(name_str))
                print(f"\n--- [TOOLS AVAILABLE ({len(tool_names)})] ---")
                print(f"  {', '.join(tool_names)}")

        print("-" * 84)
        print("MODEL COMPLETION / OUTPUT:")
        out_val = obs.get("output")
        if isinstance(out_val, (dict, list)):
            out_formatted = _smart_truncate(out_val, max_len=600, full=full)
            print(json.dumps(out_formatted, indent=2, ensure_ascii=False))
        else:
            out_str = str(out_val)
            if not full and len(out_str) > 600:
                print(out_str[:600] + f"... [truncated {len(out_str) - 600} chars]")
            else:
                print(out_str)

    else:
        # Standard SPAN / AGENT Display
        print("-" * 84)
        print("INPUT PAYLOAD:")
        inp = _smart_truncate(obs.get("input"), max_len=500, full=full)
        print(json.dumps(inp, indent=2, ensure_ascii=False))

        print("-" * 84)
        print("OUTPUT PAYLOAD:")
        out = _smart_truncate(obs.get("output"), max_len=500, full=full)
        print(json.dumps(out, indent=2, ensure_ascii=False))

    meta = obs.get("metadata")
    if meta:
        print("-" * 84)
        print("METADATA:")
        print(json.dumps(_smart_truncate(meta, max_len=200, full=full), indent=2, ensure_ascii=False))

    print("=" * 84)


def print_ancestors(obs_list: list[dict[str, Any]], target_obs_id: str) -> None:
    """Print the ancestor chain (causality path) backwards from target to root."""
    obs_by_id = {str(o["id"]): o for o in obs_list if "id" in o}
    chain: list[dict[str, Any]] = []
    curr_id: str | None = target_obs_id

    while curr_id and curr_id in obs_by_id:
        node = obs_by_id[curr_id]
        chain.append(node)
        pid = node.get("parentObservationId")
        curr_id = str(pid) if pid else None

    if not chain:
        print(f"Observation '{target_obs_id}' not found in active trace.")
        return

    print("=" * 84)
    print(f"ANCESTOR CAUSALITY CHAIN FOR: {target_obs_id}")
    print("Root (Caller) ──▶ Leaf (Target)")
    print("-" * 84)

    for i, node in enumerate(reversed(chain)):
        indent = "  " * i
        arrow = "└──▶ " if i > 0 else "• "
        ntype = str(node.get("type", "SPAN"))
        name = str(node.get("name", "unnamed"))
        oid = str(node.get("id", ""))[:8]
        lat = format_duration(float(node.get("latency") or 0.0))
        print(f"{indent}{arrow}[{ntype:<10}] {name} ({oid}, {lat})")

    print("=" * 84)


def print_children(obs_list: list[dict[str, Any]], target_obs_id: str) -> None:
    """Print the direct and nested children for a given observation."""
    obs_by_id = {str(o["id"]): o for o in obs_list if "id" in o}
    if target_obs_id not in obs_by_id:
        print(f"Observation '{target_obs_id}' not found in active trace.")
        return

    children_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for o in obs_list:
        pid = o.get("parentObservationId")
        if pid:
            children_map[str(pid)].append(o)

    target_node = obs_by_id[target_obs_id]
    print("=" * 84)
    print(f"CHILDREN SUBGRAPH FOR: {target_obs_id} ({target_node.get('name')})")
    print("-" * 84)

    def _render_children(curr: dict[str, Any], prefix: str, is_last: bool) -> None:
        connector = "└── " if is_last else "├── "
        ntype = str(curr.get("type", "SPAN"))
        name = str(curr.get("name", "unnamed"))
        oid = str(curr.get("id", ""))[:8]
        lat = format_duration(float(curr.get("latency") or 0.0))
        print(f"{prefix}{connector}[{ntype:<10}] {name} ({oid}, {lat})")

        child_prefix = prefix + ("    " if is_last else "│   ")
        curr_id_str = str(curr.get("id", ""))
        ch = sorted(children_map[curr_id_str], key=lambda x: str(x.get("startTime") or ""))
        for i, child in enumerate(ch):
            _render_children(child, child_prefix, i == len(ch) - 1)

    target_id_str = str(target_node.get("id", ""))
    ch = sorted(children_map[target_id_str], key=lambda x: str(x.get("startTime") or ""))
    if not ch:
        print("  (Node has no child observations)")
    else:
        for i, child in enumerate(ch):
            _render_children(child, "", i == len(ch) - 1)

    print("=" * 84)


def main() -> None:
    """CLI Entrypoint for trace and observation inspection."""
    parser = argparse.ArgumentParser(
        description="Observe and debug Langfuse traces and observations for WorldQuant Brain research.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("target_id", help="Langfuse Trace ID (32 chars), Observation ID (16 chars), or run id with --session")
    parser.add_argument("--session", action="store_true", help="List every cycle trace of a run (all lanes) plus its run summary; target_id is the run id")
    parser.add_argument("--summary", "-s", action="store_true", help="Display high-level trace summary, KPIs, and top alphas")
    parser.add_argument("--tree", "-t", action="store_true", help="Display ASCII hierarchical execution tree")
    parser.add_argument("--depth", "-d", type=int, default=None, help="Maximum tree depth level")
    parser.add_argument("--candidate", "-c", type=str, default=None, help="Filter and display lifecycle of a specific candidate_id")
    parser.add_argument("--recent", "-r", type=int, nargs="?", const=10, default=None, help="Display the N most recent observations (default 10)")
    parser.add_argument("--errors", "-e", action="store_true", help="Filter and display only errors, timeouts, and check failures")
    parser.add_argument("--llm", action="store_true", help="List and summarize all LLM generation calls across the trace")
    parser.add_argument("--obs", type=str, default=None, help="Inspect a specific observation ID inside the trace")
    parser.add_argument("--prompt", action="store_true", help="Output only clean unescaped prompt text (System + User context)")
    parser.add_argument("--output-only", action="store_true", help="Output only the raw model completion")
    parser.add_argument("--ancestors", action="store_true", help="Show causality chain up to root for the given observation ID")
    parser.add_argument("--children", action="store_true", help="Show children subgraph down from the given observation ID")
    parser.add_argument("--full", action="store_true", help="Disable smart truncation on input/output strings")
    parser.add_argument("--filter-type", type=str, default=None, help="Filter tree by observation type (GENERATION, SPAN, AGENT, CHAIN)")
    parser.add_argument("--filter-name", type=str, default=None, help="Filter tree by observation name substring")
    parser.add_argument("--json", action="store_true", help="Dump raw JSON (unbounded; pipe to a file, never into agent context)")

    args = parser.parse_args()
    host, auth = _load_langfuse_credentials()
    target_id = args.target_id.strip()

    if args.session:
        session_id = _base_run_id(target_id)
        print_session(session_id, fetch_session_traces(session_id, host, auth))
        return

    trace_data: dict[str, Any] | None = None
    obs_data: dict[str, Any] | None = None
    last_trace_path = Path(".local/artifacts/last_trace_id.txt")

    if len(target_id) == 16:
        obs_data = fetch_observation(target_id, host, auth)
        if obs_data:
            trace_id = obs_data.get("traceId")
            if trace_id:
                trace_data = fetch_trace(str(trace_id), host, auth)
    else:
        trace_data = fetch_trace(target_id, host, auth)
        if not trace_data:
            obs_data = fetch_observation(target_id, host, auth)
            if obs_data:
                trace_id = obs_data.get("traceId")
                if trace_id:
                    trace_data = fetch_trace(str(trace_id), host, auth)

    # Short prefix resolution using last cached trace
    if not trace_data and not obs_data and len(target_id) < 32 and last_trace_path.is_file():
        saved_tid = last_trace_path.read_text(encoding="utf-8").strip()
        if saved_tid:
            candidate_trace = fetch_trace(saved_tid, host, auth)
            if candidate_trace:
                matched_obs = next(
                    (o for o in candidate_trace.get("observations", []) if str(o.get("id", "")).startswith(target_id)),
                    None,
                )
                if matched_obs:
                    trace_data = candidate_trace
                    obs_data = matched_obs

    if not trace_data and not obs_data:
        print(f"Error: Target ID '{target_id}' not found as Trace or Observation in Langfuse.", file=sys.stderr)
        sys.exit(1)

    # Persist active trace ID for subsequent short ID lookups
    if trace_data and "id" in trace_data:
        try:
            last_trace_path.parent.mkdir(parents=True, exist_ok=True)
            last_trace_path.write_text(str(trace_data["id"]).strip(), encoding="utf-8")
        except Exception:
            pass

    # If user provided observation ID directly and requested standalone inspection
    if obs_data and not any([args.summary, args.tree, args.candidate, args.errors, args.ancestors, args.children, args.llm]):
        if args.json:
            print(json.dumps(obs_data, indent=2))
        else:
            print_observation_detail(
                obs_data,
                full=args.full,
                prompt_only=args.prompt,
                output_only=args.output_only,
            )
        return

    # If trace data is available, gather observations
    obs_list: list[dict[str, Any]] = trace_data.get("observations", []) if trace_data else []

    if args.json:
        payload: dict[str, Any] = {"trace": trace_data}
        if obs_data:
            payload["observation"] = obs_data
        print(json.dumps(payload, indent=2))
        return

    # Targeted sub-commands
    if args.obs:
        target_obs = next(
            (o for o in obs_list if o.get("id") == args.obs or str(o.get("id", "")).startswith(args.obs)),
            None,
        )
        if not target_obs:
            target_obs = fetch_observation(args.obs, host, auth)
        if target_obs:
            print_observation_detail(
                target_obs,
                full=args.full,
                prompt_only=args.prompt,
                output_only=args.output_only,
            )
        else:
            print(f"Error: Observation ID '{args.obs}' not found.", file=sys.stderr)
        return

    if args.llm:
        print_llm_generations(obs_list, filter_name=args.filter_name)
        return

    if args.ancestors:
        target_oid = str(obs_data.get("id")) if obs_data else target_id
        # resolve prefix if needed
        matched_obs = next((o for o in obs_list if str(o.get("id", "")).startswith(target_oid)), None)
        resolved_id = str(matched_obs.get("id")) if matched_obs else target_oid
        print_ancestors(obs_list, resolved_id)
        return

    if args.children:
        target_oid = str(obs_data.get("id")) if obs_data else target_id
        matched_obs = next((o for o in obs_list if str(o.get("id", "")).startswith(target_oid)), None)
        resolved_id = str(matched_obs.get("id")) if matched_obs else target_oid
        print_children(obs_list, resolved_id)
        return

    if args.recent is not None:
        print_recent(obs_list, count=args.recent)
        return

    if args.candidate:
        print_candidate_flow(obs_list, args.candidate)
        return

    if args.errors:
        print_errors(obs_list)
        return

    if args.tree:
        print_tree(obs_list, max_depth=args.depth, filter_type=args.filter_type, filter_name=args.filter_name)
        return

    # Default action if trace is fetched: summary + compact tree
    if trace_data:
        print_summary(trace_data, obs_list)
        if not args.summary:
            print("\nHierarchical Overview (depth limit: 2; use --tree for full):")
            print_tree(obs_list, max_depth=2)


if __name__ == "__main__":
    main()
