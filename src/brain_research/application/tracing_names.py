"""Stable Langfuse observation, trace and score names.

Langfuse groups latency, cost and filters by observation *name*, so names are a
fixed vocabulary of ``<domain>.<action>`` strings; per-candidate ids live in the
observation metadata and ``status_message`` instead of the name.
"""

from __future__ import annotations

from typing import Final

# Traces
TRACE_ITERATION: Final = "worldquant.iteration"
TRACE_RUN_SUMMARY: Final = "worldquant.run_summary"

# Structural observations
OBS_ITERATION: Final = "iteration"
OBS_RUN_SUMMARY: Final = "run.summary"
OBS_CYCLE_PREFIX: Final = "cycle-"

# Leaf observations
OBS_SIMULATE: Final = "wq.simulate"
OBS_EVAL_CANDIDATE: Final = "eval.candidate"
OBS_OPTIMIZER_STEP: Final = "optimizer.step"
OBS_OPTIMIZER_VARIANT: Final = "optimizer.variant"
OBS_ROBUSTNESS_TEST: Final = "robustness.test"
OBS_DB_LOAD_MEMORY: Final = "db.load_research_memory"
OBS_DB_CHECKPOINT_SAVE: Final = "db.checkpoint_save"
OBS_RESEARCH_FETCH_SOURCE: Final = "research.fetch_source"
OBS_RESEARCH_RESOLVE_SOURCES: Final = "research.resolve_sources"
OBS_RESEARCH_BUILD_PACKET: Final = "research.build_packet"
OBS_CARTOGRAPHER_TOOL_PREFIX: Final = "cartographer.tool."
OBS_LLM_PREFIX: Final = "llm:"

# Langfuse observation types per graph node. LLM-driven nodes are agents,
# platform calls are tools, policy checks are evaluators, admission checks are
# guardrails; bookkeeping nodes stay plain spans.
NODE_OBSERVATION_TYPES: Final[dict[str, str]] = {
    "load_policy": "span",
    "load_catalog": "span",
    "research_agent": "agent",
    "research_manager": "agent",
    "hypothesis_agent": "agent",
    "data_cartographer_agent": "agent",
    "planner_agent": "agent",
    "expression_agent": "agent",
    "static_validate": "guardrail",
    "dedupe": "guardrail",
    "screening_simulate": "tool",
    "screening_evaluate": "evaluator",
    "browser_simulate": "tool",
    "evaluate": "evaluator",
    "analyze": "agent",
    "research_decision": "agent",
    "optimize_agent": "agent",
    "robustness_agent": "agent",
    "promotion_agent": "evaluator",
    "submit_preflight": "guardrail",
    "browser_submit": "tool",
    "reconcile": "span",
    "persist_memory": "span",
}

# Scores. The main in-sample evaluation uses the bare metric names; optimizer
# variants are a different (noisier) population and carry the stage prefix so
# Langfuse score analytics never mix the two.
SCORE_STAGE_EVALUATE: Final = "evaluate"
SCORE_STAGE_OPTIMIZER: Final = "optimizer"
SCORE_VERDICT: Final = "evaluation_verdict"
SCORE_SHARPE: Final = "sharpe_ratio"
SCORE_FITNESS: Final = "fitness"
SCORE_TURNOVER: Final = "turnover"
SCORE_MARGIN: Final = "margin"
SCORE_MAX_DRAWDOWN: Final = "max_drawdown"
SCORE_RETURNS: Final = "returns"
SCORE_COMPOSITE: Final = "composite_score"
SCORE_SELF_CORRELATION: Final = "self_correlation"
SCORE_PRIMARY_FAILURE: Final = "primary_failure_reason"
SCORE_OPTIMIZER_WINNER: Final = "winner"
# Trace-level cycle outcome (no observation id)
SCORE_CYCLE_IS_PASSES: Final = "cycle.is_passes"
SCORE_CYCLE_BEST_SHARPE: Final = "cycle.best_sharpe"


def stage_score_name(stage: str, name: str) -> str:
    """Score name for ``stage``: bare for the main evaluation, prefixed otherwise."""
    if stage == SCORE_STAGE_EVALUATE:
        return name
    return f"{stage}.{name}"
