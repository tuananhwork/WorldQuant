"""Validated runtime configuration with safe local defaults."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Literal

for _ca_path in (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
):
    if Path(_ca_path).exists():
        os.environ.setdefault("SSL_CERT_FILE", _ca_path)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", _ca_path)
        break

from pydantic import Field, SecretStr, field_validator, model_validator  # noqa: E402
from pydantic_settings import BaseSettings, SettingsConfigDict  # noqa: E402

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings loaded from environment and local ``.env``."""

    model_config = SettingsConfigDict(
        env_file=(".env",),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "worldquant-brain-research"
    environment: str = "local"
    data_root: Path = Path("data")
    database_url: str = "sqlite:///./data/brain-research.db"
    enable_sqlite_foreign_keys: bool = False
    artifact_root: Path = Path("data")
    checkpoints_path: Path = Path("data/checkpoints.sqlite")
    vector_store_path: Path = Path("data/qdrant_datafield_catalog")
    datasets_snapshot_path: Path = Path("data/datasets/datasets.json")
    llm_base_url: str = "http://127.0.0.1:8317/v1"
    llm_model_name: str = "gemini-3.8-flash-high"
    # Per-task model by output schema name. Syntax repair is a short, simple reply: on the
    # main model it queued behind minute-long refinement calls and stalled on ~40% of
    # attempts, while lighter models repaired the same cases correctly in ~1.5s. Refinement
    # on the main model took a median 67-78s with gateway disconnects on long replies; a fast
    # model answered in 2-3s with every expression valid and more pass-grade children (run47).
    llm_task_models: dict[str, str] = Field(
        default_factory=lambda: {
            "SyntaxRepairResponse": "claude-haiku-4-5-20251001",
            "AlphaRefinementResponse": "gemini-3-flash",
        }
    )
    llm_api_key: SecretStr | None = None
    llm_api_key_file: Path | None = None
    llm_timeout_seconds: float = Field(default=300.0, gt=0, le=600)
    llm_connect_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # Output budget for requests that do not set one, and the ceiling retries may grow it to.
    llm_default_max_tokens: int = Field(default=8192, ge=256, le=65_536)
    llm_max_completion_tokens: int = Field(default=16_384, ge=256, le=65_536)
    llm_max_retries: int = Field(default=5, ge=0, le=10)
    llm_retry_initial_backoff: float = Field(default=1.0, ge=0.01, le=60.0)
    llm_retry_max_backoff: float = Field(default=32.0, ge=0.1, le=300.0)
    llm_retry_backoff_factor: float = Field(default=2.0, ge=1.0, le=10.0)
    llm_generation_temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    # A/B switch: tell refinement that below the 0.125 turnover floor only returns raise
    # Fitness, so more smoothing or stacked normalization cannot help.
    refinement_return_deficit_guidance: bool = False
    wqb_platform_url: str = "https://platform.worldquantbrain.com"
    wqb_api_base_url: str = "https://api.worldquantbrain.com"
    wqb_adapter_mode: str = "direct_api"
    wqb_auth_mode: str = "browser_session"
    wqb_email: SecretStr | None = None
    wqb_password: SecretStr | None = None
    wqb_cookie_cache_path: Path = Path(".local/wqb_cookie_cache.txt")
    wqb_cdp_url: str | None = None
    wqb_cookie_string: SecretStr | None = None
    wqb_cookie_file: Path | None = None
    wqb_browser_automation_enabled: bool = True
    wqb_simulation_poll_interval_seconds: float = Field(default=3.0, gt=0, le=60)
    wqb_simulation_poll_timeout_seconds: float = Field(default=300.0, gt=0, le=1800)
    wqb_default_decay: int = Field(default=6, ge=0, le=20)
    wqb_default_truncation: float = Field(default=0.08, ge=0.0, le=1.0)
    wqb_default_pasteurization: str = Field(default="ON")
    wqb_default_unit_handling: str = Field(default="VERIFY")
    wqb_default_nan_handling: str = Field(default="OFF")
    wqb_default_max_trade: str = Field(default="OFF")
    wqb_default_max_position: str = Field(default="OFF")
    wqb_submit_delay_seconds: float = Field(default=30.0, ge=0.0, le=300.0)
    wqb_check_submission_before_submit: bool = True
    wqb_reconciliation_max_pages: int = Field(default=10, ge=1, le=100)
    wqb_reconciliation_page_size: int = Field(default=50, ge=1, le=100)
    wqb_max_expression_depth: int = Field(default=6, ge=2, le=20)
    wqb_max_rank_nesting: int = Field(default=2, ge=1, le=5)
    wqb_autonomous_submit_enabled: bool = False
    wqb_submit_contract_verified: bool = True
    wqb_request_timeout_seconds: float = Field(default=300.0, gt=0, le=300)
    wqb_api_min_request_interval_seconds: float = Field(default=0.4, ge=0.1, le=5.0)
    wqb_api_hourly_rate_limit: int = Field(default=1800, ge=100, le=2000)
    wqb_daily_simulation_limit: int = Field(default=2000, ge=0, le=10_000)
    wqb_daily_submission_limit: int = Field(default=50, ge=0, le=1_000)
    wqb_max_concurrent_simulations: int = Field(default=2, ge=1, le=50)
    # Simulations the whole process may have in flight on the platform at once. Two matches the
    # concurrency a single lane ran with no slot rejections; three exhausted the slot retries.
    wqb_platform_concurrent_simulations: int = Field(default=2, ge=1, le=50)
    # A simulation that timed out locally keeps running on the platform; keep its gate slot.
    wqb_timeout_slot_hold_seconds: float = Field(default=300.0, ge=0.0, le=3600.0)
    wqb_simulation_batch_size: int = Field(default=4, ge=1, le=50)
    max_concurrent_simulations: int = Field(default=2, ge=1, le=50)
    simulation_batch_size: int = Field(default=4, ge=1, le=50)
    wqb_simulation_stagger_delay_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    simulation_stagger_delay_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    wqb_simulation_matrix: list[dict[str, str]] = Field(
        default_factory=lambda: [
            {
                "region": "USA",
                "universe": "TOP3000",
                "delay": "1",
                "decay": "10",
                "instrumentType": "EQUITY",
            },
            {
                "region": "USA",
                "universe": "TOP3000",
                "delay": "1",
                "decay": "4",
                "instrumentType": "EQUITY",
            },
            {
                "region": "USA",
                "universe": "TOP3000",
                "delay": "1",
                "decay": "2",
                "instrumentType": "EQUITY",
            },
            {
                "region": "USA",
                "universe": "TOP1000",
                "delay": "1",
                "decay": "10",
                "instrumentType": "EQUITY",
            },
            {
                "region": "USA",
                "universe": "TOP500",
                "delay": "1",
                "decay": "10",
                "instrumentType": "EQUITY",
            },
            {
                "region": "USA",
                "universe": "TOP200",
                "delay": "1",
                "decay": "10",
                "instrumentType": "EQUITY",
            },
        ]
    )
    wqb_universe_routing_mode: Literal["least_crowded", "round_robin", "fixed"] = Field(
        default="least_crowded",
        description="Routing strategy across wqb_simulation_matrix profiles",
    )
    research_loop_enabled: bool = True
    research_max_iterations: int = Field(default=100, ge=1, le=10_000)
    # Research cycles run side by side; each lane has its own run id and hypothesis stream.
    research_parallel_lanes: int = Field(default=3, ge=1, le=8)
    # Experiments per graph cycle before the loop re-routes the simulation profile; 0 = no cap.
    research_cycle_max_experiments: int = Field(default=40, ge=0, le=100_000)
    # Experiments one hypothesis may consume before a new one is drawn; 0 = no cap. Refinement
    # chains show a negative median step gain, so breadth beats depth past this point.
    research_hypothesis_max_experiments: int = Field(default=8, ge=0, le=100_000)
    # Refinement parents (and hypothesis peaks) below this |Sharpe| pivot to a new hypothesis;
    # their children never reached the policy (runs 53-60). 0 disables.
    research_min_refine_parent_abs_sharpe: float = Field(default=0.5, ge=0.0, le=5.0)
    # Checkpoints kept per earlier run thread when the research loop starts; 0 = keep all.
    research_checkpoint_keep_last_n: int = Field(default=5, ge=0, le=10_000)
    research_max_candidates: int = Field(default=4, ge=1, le=10)
    research_max_cost: float = Field(default=500.0, ge=0, le=100_000)
    research_max_tokens: int = Field(default=10_000_000, ge=0, le=50_000_000)
    research_max_duration_seconds: int = Field(default=604_800, ge=1, le=2_592_000)
    research_worker_interval_seconds: int = Field(default=300, ge=5, le=86_400)
    research_worker_max_failures: int = Field(default=3, ge=1, le=10)
    research_worker_backoff_seconds: int = Field(default=30, ge=1, le=3_600)
    research_cache_enabled: bool = True
    research_engine_mode: Literal["pure_llm", "hybrid", "paper_fetch"] = "pure_llm"
    research_semantic_dedup_threshold: float = Field(default=0.78, ge=0.0, le=1.0)
    research_max_dedup_retries: int = Field(default=4, ge=1, le=10)
    # Additive contract-first rollout.  ``shadow`` is opt-in for diagnostics,
    # ``canary`` enforces for a deterministic 10% of autonomous runs, and
    # ``enforced`` is the safe default for live external simulation.
    wqb_alpha_pipeline_v2_mode: Literal["shadow", "canary", "enforced"] = "enforced"
    research_allowed_hosts: list[str] = Field(
        default_factory=lambda: [
            "platform.worldquantbrain.com",
            "worldquantbrain.com",
            "arxiv.org",
            "export.arxiv.org",
            "nber.org",
            "www.nber.org",
            "ssrn.com",
            "papers.ssrn.com",
            "sec.gov",
            "www.sec.gov",
            "data.sec.gov",
            "api.edgarfiling.sec.gov",
            "fred.stlouisfed.org",
            "api.stlouisfed.org",
            "worldbank.org",
            "api.worldbank.org",
            "oecd.org",
            "data.oecd.org",
            "quantconnect.com",
            "www.quantconnect.com",
            "alpha-architect.com",
            "www.alpha-architect.com",
            "quantpedia.com",
            "www.quantpedia.com",
            "eia.gov",
            "www.eia.gov",
            "api.eia.gov",
            "usda.gov",
            "www.usda.gov",
            "ecb.europa.eu",
            "www.ecb.europa.eu",
            "bankofengland.co.uk",
            "www.bankofengland.co.uk",
            "federalreserve.gov",
            "www.federalreserve.gov",
            "finance.yahoo.com",
            "financialmodelingprep.com",
        ]
    )
    # -------------------------------------------------------------------------
    # 1. CORE POLICY & QUALITY GATES (SINGLE SOURCE OF TRUTH)
    # -------------------------------------------------------------------------
    evaluation_min_sharpe: float | None = Field(default=1.25, ge=0.0, le=10.0)
    evaluation_min_fitness: float = Field(default=1.0, ge=0.0, le=5.0)
    evaluation_max_turnover: float | None = Field(default=0.70, ge=0.0, le=1.0)
    evaluation_min_turnover: float | None = Field(default=0.01, ge=0.0, le=1.0)
    # Sharpe at or below which a failed, broad, low-turnover alpha is considered for sign inversion.
    alpha_inversion_max_sharpe: float = Field(default=-0.75, ge=-10.0, le=0.0)
    evaluation_max_correlation: float = Field(default=0.70, ge=0.0, le=1.0)
    evaluation_optimal_correlation: float = Field(default=0.50, ge=0.0, le=1.0)
    # Server-Sent Events: keepalive cadence and how many pings before the stream closes.
    sse_ping_interval_seconds: float = Field(default=10.0, gt=0.0, le=300.0)
    sse_max_pings: int = Field(default=60, ge=1, le=100000)
    # Pre-simulation structural (field-set Jaccard) overlap ceiling against submitted alphas.
    presim_max_jaccard_overlap: float = Field(default=0.60, ge=0.0, le=1.0)
    # Robustness suite: share of variants that must pass, and how far variant hurdles relax.
    robustness_min_pass_rate: float = Field(default=0.60, ge=0.0, le=1.0)
    robustness_sharpe_retention: float = Field(default=0.70, ge=0.0, le=1.0)
    robustness_min_sharpe_floor: float = Field(default=0.60, ge=0.0, le=10.0)
    robustness_min_fitness: float = Field(default=0.50, ge=0.0, le=5.0)
    evaluation_max_drawdown: float | None = Field(default=0.25, ge=0.0, le=1.0)
    evaluation_min_margin: float | None = Field(default=0.0001, ge=0.0, le=1.0)
    evaluation_min_sub_universe_sharpe: float | None = Field(
        default=0.74, ge=0.0, le=10.0
    )
    evaluation_screening_sub_universe_sharpe: float | None = Field(
        default=0.37, ge=0.0, le=10.0
    )
    evaluation_min_stock_count: int = Field(default=300, ge=10, le=5000)
    evaluation_max_concentration: float = Field(default=0.08, ge=0.0, le=1.0)
    evaluation_max_train_test_sharpe_gap: float | None = Field(
        default=1.5, ge=0.0, le=100.0
    )
    screening_min_sharpe: float = Field(default=0.80, ge=0.0, le=10.0)
    screening_max_turnover: float = Field(default=0.90, ge=0.0, le=1.0)

    # -------------------------------------------------------------------------
    # 2. MULTI-TIER TURNOVER & MARGIN PAIRING THRESHOLDS (DECISION 83)
    # -------------------------------------------------------------------------
    turnover_tier1_max: float = Field(default=0.08, ge=0.0, le=1.0)
    turnover_tier2_max: float = Field(default=0.25, ge=0.0, le=1.0)
    turnover_tier3_max: float = Field(default=0.35, ge=0.0, le=1.0)
    turnover_tier3_extended: float = Field(default=0.40, ge=0.0, le=1.0)
    margin_tier1_min: float = Field(default=0.0010, ge=0.0, le=1.0)
    margin_tier2_min: float = Field(default=0.0006, ge=0.0, le=1.0)
    margin_tier3_min: float = Field(default=0.00045, ge=0.0, le=1.0)
    margin_tier_floor: float = Field(default=0.0004, ge=0.0, le=1.0)
    churn_tier3_min_sharpe: float = Field(default=1.60, ge=0.0, le=10.0)
    churn_turnover_extreme: float = Field(default=0.40, ge=0.0, le=1.0)
    churn_turnover_tier3_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    churn_turnover_tier2_threshold: float = Field(default=0.10, ge=0.0, le=1.0)
    churn_turnover_tier1_threshold: float = Field(default=0.05, ge=0.0, le=1.0)

    # -------------------------------------------------------------------------
    # 3. COGNITIVE & DIAGNOSTIC TELEMETRY THRESHOLDS (DECISIONS 79, 80, 81)
    # -------------------------------------------------------------------------
    inverse_predictability_sharpe_threshold: float = Field(default=-0.80, le=0.0)
    severe_negative_sharpe_threshold: float = Field(default=-1.00, le=0.0)
    elite_alpha_pnl_threshold: float = Field(default=1_000_000.0, ge=0.0)
    promising_alpha_pnl_threshold: float = Field(default=500_000.0, ge=0.0)
    viable_alpha_pnl_threshold: float = Field(default=200_000.0, ge=0.0)
    elite_alpha_max_generations: int = Field(default=6, ge=1, le=20)
    promising_alpha_max_generations: int = Field(default=4, ge=1, le=20)
    standard_max_generations: int = Field(default=4, ge=1, le=20)
    near_miss_fitness_min: float = Field(default=0.70, ge=0.0, le=1.0)
    near_miss_fitness_max: float = Field(default=0.99, ge=0.0, le=2.0)

    # -------------------------------------------------------------------------
    # 4. CIRCUIT BREAKER & RETRY LIMITS
    # -------------------------------------------------------------------------
    circuit_breaker_max_consecutive_jump_failures: int = Field(default=3, ge=1, le=20)
    circuit_breaker_max_peak_rollback_attempts: int = Field(default=3, ge=1, le=20)

    # Adaptive Rollback Ceiling (ARC) 7-5-4-3 Tiers
    circuit_breaker_rollback_ceiling_near_pass: int = Field(default=7, ge=1, le=20)
    circuit_breaker_rollback_ceiling_moderate: int = Field(default=5, ge=1, le=20)
    circuit_breaker_rollback_ceiling_standard: int = Field(default=4, ge=1, le=20)
    circuit_breaker_rollback_ceiling_low: int = Field(default=3, ge=1, le=20)

    circuit_breaker_max_repair_attempts: int = Field(default=2, ge=0, le=10)
    circuit_breaker_max_dedup_failures: int = Field(default=4, ge=1, le=20)
    hypothesis_min_continuation_attempts: int = Field(
        default=2,
        ge=1,
        le=10,
        description="Minimum candidate exploration attempts before enforcing sub-threshold Sharpe pivot to a new hypothesis",
    )

    # -------------------------------------------------------------------------
    # 5. CONTEXT COMPACTION & MEMORY BOUNDS (DECISION 81)
    # -------------------------------------------------------------------------
    compaction_top_sharpe_count: int = Field(default=5, ge=1, le=50)
    compaction_recent_distinct_count: int = Field(default=3, ge=1, le=50)
    compaction_max_formatted_experiments: int = Field(default=8, ge=2, le=100)
    compaction_max_memory_hypotheses: int = Field(default=5, ge=1, le=50)
    compaction_max_memory_findings: int = Field(default=5, ge=1, le=50)

    # -------------------------------------------------------------------------
    # 6. OPTIMIZATION & EXECUTION SETTINGS TUNING
    # -------------------------------------------------------------------------
    enable_post_is_optimization: bool = Field(
        default=True,
        description="Mandatory Pareto optimization before final submission (Decision 41/105).",
    )
    optimized_truncation: float = Field(default=0.05, ge=0.0, le=1.0)
    optimized_decay: str = Field(default="4")
    optimized_universe: str = Field(default="TOP3000")
    optimized_neutralization: str = Field(default="SUBINDUSTRY")
    # Steps continue only while a step improves (early stop otherwise).
    optimizer_max_steps: int = Field(default=5, ge=1, le=20)
    optimizer_min_improvement: float = Field(default=0.02, ge=0.0, le=1.0)
    optimizer_elite_fast_track_enabled: bool = Field(default=True)
    optimizer_elite_sharpe_threshold: float = Field(default=2.50, ge=1.0)
    optimizer_elite_fitness_threshold: float = Field(default=1.30, ge=0.5)
    optimizer_elite_margin_bps_threshold: float = Field(default=10.0, ge=0.0)
    optimizer_elite_max_drawdown_threshold: float = Field(default=0.08, ge=0.0, le=1.0)
    optimizer_parallel_simulations: int = Field(default=2, ge=1, le=16)
    optimizer_max_variants_per_step: int = Field(default=12, ge=4, le=48)
    optimizer_pass_early_exit_enabled: bool = Field(default=True)
    optimizer_pass_early_exit_sharpe: float = Field(default=1.70, ge=1.25)
    optimizer_pass_early_exit_fitness: float = Field(default=1.00, ge=0.5)
    optimizer_pass_early_exit_margin_bps: float = Field(default=5.0, ge=0.0)
    # Near-pass routing: a failed candidate is worth optimizer budget only when it is
    # within these ratios of the active policy thresholds (see application/routing_policy.py).
    # Optimizer entry (runs 31-45: optimizer variants 18% pass-grade vs 5.6% for LLM
    # refinement of the same strong parents).
    near_pass_sharpe_ratio: float = Field(default=0.80, gt=0.0, le=1.0)
    near_pass_fitness_ratio: float = Field(default=0.50, gt=0.0, le=1.0)
    # Harvest loop: BLOCKED cycles caused by candidate/hypothesis-level failures are
    # skipped; the loop stops only after this many consecutive soft-blocked cycles.
    research_max_consecutive_soft_blocks: int = Field(default=5, ge=1, le=100)
    # Transient provider/network failures (timeouts, connection resets) fail one cycle only;
    # the loop backs off and retries, and stops after this many consecutive failed cycles.
    research_max_consecutive_infra_failures: int = Field(default=3, ge=1, le=50)
    research_infra_failure_backoff_seconds: float = Field(default=30.0, ge=0, le=900)
    # Multi-fidelity screening simulation before the full simulation (off by default).
    research_enable_screening: bool = Field(default=False)

    # -------------------------------------------------------------------------
    # 7. LLM MODEL PRICING MATRIX ($ / 1M TOKENS)
    # -------------------------------------------------------------------------
    pricing_gemini_prompt_per_1m: float = Field(default=0.15, ge=0.0)
    pricing_gemini_completion_per_1m: float = Field(default=0.60, ge=0.0)
    pricing_gpt_prompt_per_1m: float = Field(default=2.50, ge=0.0)
    pricing_gpt_completion_per_1m: float = Field(default=10.00, ge=0.0)
    pricing_claude_prompt_per_1m: float = Field(default=3.00, ge=0.0)
    pricing_claude_completion_per_1m: float = Field(default=15.00, ge=0.0)
    emergency_stop_path: Path = Path(".local/emergency_stop")
    pause_path: Path = Path(".local/research_pause")
    policy_approval_path: Path = Path(".local/policy_approved")
    notification_path: Path = Path(".local/notifications.jsonl")
    source_max_bytes: int = Field(default=2_000_000, ge=1_024, le=50_000_000)
    source_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    langfuse_enabled: bool = True
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "http://127.0.0.1:3000"
    enable_file_logging: bool = False
    hf_token: SecretStr | None = None

    @field_validator("wqb_cookie_file", mode="before")
    @classmethod
    def empty_cookie_file_as_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("wqb_cookie_string", mode="before")
    @classmethod
    def empty_cookie_string_as_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("wqb_email", mode="before")
    @classmethod
    def empty_email_as_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("wqb_password", mode="before")
    @classmethod
    def empty_password_as_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        # Defense-in-depth: If shell environment truncated password at '#' (comment delimiter),
        # recover full password directly from .env file
        if isinstance(value, str) and len(value.strip()) <= 6:
            try:
                from dotenv import dotenv_values

                env_vals = dotenv_values(".env")
                env_pass = env_vals.get("WQB_PASSWORD")
                if env_pass and len(env_pass) > len(value):
                    return env_pass
            except Exception:
                logger.debug(
                    "Suppressed exception in empty_password_as_none()", exc_info=True
                )
                pass
        return value

    @field_validator("wqb_adapter_mode")
    @classmethod
    def valid_adapter_mode(cls, value: str) -> str:
        allowed = {"direct_api", "fixture"}
        if value not in allowed:
            raise ValueError(f"wqb_adapter_mode must be one of {sorted(allowed)}")
        return value

    @field_validator("wqb_auth_mode")
    @classmethod
    def valid_auth_mode(cls, value: str) -> str:
        allowed = {"browser_session", "profile", "credentials", "cookie", "direct"}
        if value not in allowed:
            raise ValueError(f"wqb_auth_mode must be one of {sorted(allowed)}")
        return value

    @field_validator("wqb_simulation_matrix")
    @classmethod
    def valid_simulation_matrix(
        cls, value: list[dict[str, str]]
    ) -> list[dict[str, str]]:
        required = {"region", "universe", "delay", "instrumentType"}
        if not value or len(value) > 64:
            raise ValueError("wqb_simulation_matrix must contain 1..64 profiles")
        normalized: list[dict[str, str]] = []
        for profile in value:
            if not required.issubset(profile) or any(
                not isinstance(item, str) or not item.strip()
                for item in profile.values()
            ):
                raise ValueError(
                    "each simulation matrix profile needs non-empty region, "
                    "universe, delay and instrumentType"
                )
            normalized.append(dict(profile))
        return normalized

    @field_validator("research_allowed_hosts")
    @classmethod
    def valid_research_allowed_hosts(cls, value: list[str]) -> list[str]:
        if not value or len(value) > 64:
            raise ValueError("research_allowed_hosts must contain 1..64 hosts")
        normalized: list[str] = []
        for host in value:
            item = host.strip().lower().rstrip(".")
            if not item or "://" in item or "/" in item or " " in item:
                raise ValueError("research_allowed_hosts must contain hostnames only")
            normalized.append(item)
        return sorted(set(normalized))

    @model_validator(mode="before")
    @classmethod
    def sync_concurrency_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if (
                "max_concurrent_simulations" in data
                and "wqb_max_concurrent_simulations" not in data
            ):
                data["wqb_max_concurrent_simulations"] = data[
                    "max_concurrent_simulations"
                ]
            elif (
                "wqb_max_concurrent_simulations" in data
                and "max_concurrent_simulations" not in data
            ):
                data["max_concurrent_simulations"] = data[
                    "wqb_max_concurrent_simulations"
                ]

            if (
                "simulation_batch_size" in data
                and "wqb_simulation_batch_size" not in data
            ):
                data["wqb_simulation_batch_size"] = data["simulation_batch_size"]
            elif (
                "wqb_simulation_batch_size" in data
                and "simulation_batch_size" not in data
            ):
                data["simulation_batch_size"] = data["wqb_simulation_batch_size"]

            if (
                "simulation_stagger_delay_seconds" in data
                and "wqb_simulation_stagger_delay_seconds" not in data
            ):
                data["wqb_simulation_stagger_delay_seconds"] = data[
                    "simulation_stagger_delay_seconds"
                ]
            elif (
                "wqb_simulation_stagger_delay_seconds" in data
                and "simulation_stagger_delay_seconds" not in data
            ):
                data["simulation_stagger_delay_seconds"] = data[
                    "wqb_simulation_stagger_delay_seconds"
                ]
        return data

    @model_validator(mode="after")
    def safe_submission_defaults(self) -> "Settings":
        if (
            "max_concurrent_simulations" in self.model_fields_set
            and "wqb_max_concurrent_simulations" not in self.model_fields_set
        ):
            object.__setattr__(
                self, "wqb_max_concurrent_simulations", self.max_concurrent_simulations
            )
        elif (
            "wqb_max_concurrent_simulations" in self.model_fields_set
            and "max_concurrent_simulations" not in self.model_fields_set
        ):
            object.__setattr__(
                self, "max_concurrent_simulations", self.wqb_max_concurrent_simulations
            )
        elif self.max_concurrent_simulations != self.wqb_max_concurrent_simulations:
            object.__setattr__(
                self, "max_concurrent_simulations", self.wqb_max_concurrent_simulations
            )

        if (
            "simulation_batch_size" in self.model_fields_set
            and "wqb_simulation_batch_size" not in self.model_fields_set
        ):
            object.__setattr__(
                self, "wqb_simulation_batch_size", self.simulation_batch_size
            )
        elif (
            "wqb_simulation_batch_size" in self.model_fields_set
            and "simulation_batch_size" not in self.model_fields_set
        ):
            object.__setattr__(
                self, "simulation_batch_size", self.wqb_simulation_batch_size
            )
        elif self.simulation_batch_size != self.wqb_simulation_batch_size:
            object.__setattr__(
                self, "simulation_batch_size", self.wqb_simulation_batch_size
            )

        if (
            "simulation_stagger_delay_seconds" in self.model_fields_set
            and "wqb_simulation_stagger_delay_seconds" not in self.model_fields_set
        ):
            object.__setattr__(
                self,
                "wqb_simulation_stagger_delay_seconds",
                self.simulation_stagger_delay_seconds,
            )
        elif (
            "wqb_simulation_stagger_delay_seconds" in self.model_fields_set
            and "simulation_stagger_delay_seconds" not in self.model_fields_set
        ):
            object.__setattr__(
                self,
                "simulation_stagger_delay_seconds",
                self.wqb_simulation_stagger_delay_seconds,
            )
        elif (
            self.simulation_stagger_delay_seconds
            != self.wqb_simulation_stagger_delay_seconds
        ):
            object.__setattr__(
                self,
                "simulation_stagger_delay_seconds",
                self.wqb_simulation_stagger_delay_seconds,
            )
        if (
            self.wqb_autonomous_submit_enabled
            and not self.wqb_browser_automation_enabled
        ):
            raise ValueError(
                "autonomous submission requires wqb_browser_automation_enabled=true"
            )
        if self.wqb_autonomous_submit_enabled and self.wqb_daily_submission_limit == 0:
            raise ValueError(
                "autonomous submission requires a positive daily submission limit"
            )
        if self.wqb_autonomous_submit_enabled and not self.wqb_submit_contract_verified:
            raise ValueError(
                "autonomous submission requires a verified Submit contract"
            )
        if self.hf_token and self.hf_token.get_secret_value():
            token_str = self.hf_token.get_secret_value()
            os.environ["HF_TOKEN"] = token_str
            os.environ["HUGGING_FACE_HUB_TOKEN"] = token_str
        return self

    @property
    def autonomous_submit_enabled(self) -> bool:
        return self.wqb_autonomous_submit_enabled

    @property
    def max_simulations_per_day(self) -> int:
        return self.wqb_daily_simulation_limit

    @property
    def run_duration_budget_seconds(self) -> int:
        return self.research_max_duration_seconds

    def redacted(self) -> dict[str, Any]:
        """Return a log-safe configuration snapshot."""

        data = self.model_dump(mode="json")
        if data.get("llm_api_key"):
            data["llm_api_key"] = "<redacted>"
        if data.get("wqb_cookie_string"):
            data["wqb_cookie_string"] = "<redacted>"
        if data.get("wqb_email"):
            data["wqb_email"] = "<redacted>"
        if data.get("wqb_password"):
            data["wqb_password"] = "<redacted>"
        if data.get("langfuse_secret_key"):
            data["langfuse_secret_key"] = "<redacted>"
        if data.get("hf_token"):
            data["hf_token"] = "<redacted>"
        return data


def load_settings() -> Settings:
    """Load settings without printing or persisting credentials."""
    import os

    if (
        "SSL_CERT_FILE" not in os.environ
        and Path("/etc/ssl/certs/ca-certificates.crt").is_file()
    ):
        os.environ["SSL_CERT_FILE"] = "/etc/ssl/certs/ca-certificates.crt"

    settings = Settings()
    if settings.hf_token and settings.hf_token.get_secret_value():
        token_str = settings.hf_token.get_secret_value()
        os.environ["HF_TOKEN"] = token_str
        os.environ["HUGGING_FACE_HUB_TOKEN"] = token_str
    return settings
