"""Evidence-first inputs and normalization for hypothesis formulation."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from brain_research.application.pipeline_contracts import (  # noqa: F401
    CardParityResult,
    ClaimResolutionResult,
    ResearchSourceGate,
    card_from_inputs,
    set_card_transferability,
    validate_card_parity,
)
from brain_research.domain.models import (
    CandidateExperiment,
    EvidenceQuality,
    ExpectedDirection,
    Horizon,
    HypothesisFormulation,
    ResearchPacket,
    StrictModel,
)

_FASTEXPR_OPERATORS = {
    "abs",
    "add",
    "and",
    "bottom",
    "bucket",
    "ceiling",
    "clip",
    "days_from_last_change",
    "densify",
    "divide",
    "equal",
    "exp",
    "floor",
    "greater",
    "greater_equal",
    "group_backfill",
    "group_max",
    "group_mean",
    "group_median",
    "group_min",
    "group_neutralize",
    "group_rank",
    "group_scale",
    "group_std_dev",
    "group_sum",
    "group_zscore",
    "hump",
    "if_else",
    "inverse",
    "is_finite",
    "is_nan",
    "is_not_finite",
    "is_not_nan",
    "less",
    "less_equal",
    "log",
    "max",
    "min",
    "multiply",
    "negate",
    "normalize",
    "not",
    "or",
    "power",
    "quantile",
    "rank",
    "reverse",
    "round",
    "scale",
    "sign",
    "signed_power",
    "sqrt",
    "subtract",
    "tail",
    "to_nan",
    "trade_when",
    "truncate",
    "ts_arg_max",
    "ts_arg_min",
    "ts_av_diff",
    "ts_backfill",
    "ts_co_kurtosis",
    "ts_co_skewness",
    "ts_corr",
    "ts_covariance",
    "ts_decay_exp_window",
    "ts_decay_linear",
    "ts_delay",
    "ts_delta",
    "ts_kurtosis",
    "ts_max",
    "ts_max_diff",
    "ts_mean",
    "ts_median",
    "ts_min",
    "ts_min_diff",
    "ts_min_max_cps",
    "ts_min_max_diff",
    "ts_moment",
    "ts_partial_corr",
    "ts_percentage",
    "ts_poly_regression",
    "ts_product",
    "ts_rank",
    "ts_regression",
    "ts_returns",
    "ts_scale",
    "ts_skewness",
    "ts_std_dev",
    "ts_step",
    "ts_sum",
    "ts_theil_sen",
    "ts_triple_corr",
    "ts_zscore",
    "vector_neut",
    "winsorize",
    "zscore",
}

_FORMULA_CALL_START = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_FORMULA_LABEL = re.compile(r"\bformula\s+patterns?\s*:\s*.*", re.IGNORECASE)
_UNSUPPORTED_INTENT_MARKERS = (
    "13f",
    "insider",
    "borrow_fee",
    "loan_utilization",
    "t10y2y",
    "macro_yield_curve",
    "macro_regime",
    "short_interest",
)


def _redact_balanced_formula_calls(text: str) -> str:
    """Remove function-shaped formula snippets before crossing the LLM seam while preserving natural English parentheticals."""

    redacted = text
    offset = 0
    while True:
        match = _FORMULA_CALL_START.search(redacted, offset)
        if match is None:
            return redacted
        func_name = match.group(1).lower()
        if func_name not in _FASTEXPR_OPERATORS and not func_name.startswith(
            ("ts_", "group_")
        ):
            offset = match.end()
            continue
        open_index = redacted.find("(", match.start(), match.end())
        depth = 0
        close_index: int | None = None
        for index in range(open_index, len(redacted)):
            char = redacted[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    close_index = index
                    break
        if close_index is None:
            offset = match.end()
            continue
        redacted = (
            f"{redacted[: match.start()]}[formula omitted]{redacted[close_index + 1 :]}"
        )
        offset = match.start() + len("[formula omitted]")


def _english_context(text: object) -> str:
    """Return an ASCII technical-English context fragment or an empty value."""

    value = str(text or "").strip()
    if not value:
        return ""
    # Preserve a small punctuation set.  A mostly-English source may contain
    # a limited Latin diacritic (for example, ``Naïve``); normalize that
    # harmless spelling variation instead of discarding the whole evidence
    # claim.  Larger or non-Latin fragments still fail closed at this seam so
    # prompts remain technical English.
    punctuation_translations: dict[str, str | int | None] = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
        "\u00a0": " ",
    }
    value = value.translate(str.maketrans(punctuation_translations))
    non_ascii = [char for char in value if ord(char) > 127]
    if len(non_ascii) > 2 or any(
        not unicodedata.name(char, "").startswith("LATIN") for char in non_ascii
    ):
        return ""
    return (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    )


def sanitize_english_context(text: object, *, fallback: str = "") -> str:
    """Expose the fail-closed language boundary for prompt assembly."""

    return _english_context(text) or fallback


def _safe_evidence_text(text: str, formula_patterns: list[str]) -> str:
    """Keep prose evidence while excluding raw source formula material."""

    safe = _english_context(text)
    if not safe:
        return ""
    for pattern in sorted(formula_patterns, key=len, reverse=True):
        normalized_pattern = _english_context(pattern)
        if normalized_pattern:
            safe = safe.replace(normalized_pattern, "[formula omitted]")
    safe = _redact_balanced_formula_calls(safe)
    safe = _FORMULA_LABEL.sub("", safe)
    return " ".join(safe.split())


def _safe_intents(values: list[str]) -> list[str]:
    """Keep conceptual, equity-relevant intents in the LLM dossier."""

    result: list[str] = []
    for value in values:
        intent = _english_context(value)
        lowered = intent.lower()
        if not intent or any(
            marker in lowered for marker in _UNSUPPORTED_INTENT_MARKERS
        ):
            continue
        if intent not in result:
            result.append(intent)
    return result[:32]


class EvidenceDossierClaim(StrictModel):
    """Compact, citation-addressable claim exposed to the hypothesis planner."""

    claim_id: str
    source_id: str
    source_tier: str
    as_of: datetime
    content_hash: str | None = None
    evidence: str


class EvidenceDossier(StrictModel):
    """Structured research evidence; raw source text stays outside the LLM seam."""

    dossier_id: str
    evidence_quality: EvidenceQuality
    source_manifest: list[str]
    claims: list[EvidenceDossierClaim]
    data_intents: list[str]
    source_horizon: Horizon | None = None

    def render(self, *, max_claim_chars: int = 1_400) -> str:
        """Render a bounded, deterministic payload for a hypothesis planner."""

        payload: dict[str, Any] = self.model_dump(mode="json")
        for claim in payload["claims"]:
            claim["evidence"] = str(claim["evidence"])[:max_claim_chars]
        return json.dumps(payload, ensure_ascii=True, sort_keys=True)


def build_evidence_dossier(packet: ResearchPacket) -> EvidenceDossier:
    """Project a packet into stable claim IDs without losing source hashes."""

    claims: list[EvidenceDossierClaim] = []
    for claim in packet.claims:
        evidence = _safe_evidence_text(claim.text, packet.formula_patterns)
        if evidence:
            claims.append(
                EvidenceDossierClaim(
                    claim_id=claim.claim_id,
                    source_id=claim.source_ids[0],
                    source_tier=claim.source_tier,
                    as_of=claim.as_of,
                    content_hash=claim.content_hash,
                    evidence=evidence,
                )
            )
    intents = list(packet.conditioning)
    if packet.hypothesis_payload:
        intents = list(packet.hypothesis_payload.target_proxies) or intents
    return EvidenceDossier(
        dossier_id=packet.packet_id,
        evidence_quality=packet.evidence_quality,
        source_manifest=list(packet.source_manifest),
        claims=claims,
        data_intents=_safe_intents(intents),
        source_horizon=packet.hypothesis_payload.horizon
        if packet.hypothesis_payload
        else packet.horizon,
    )


def normalize_expected_direction(value: object) -> str:
    """Normalize provider prose to the domain's small directional vocabulary."""

    normalized = str(value or "").strip().lower()
    if (
        normalized.startswith("negative")
        or normalized == ExpectedDirection.NEGATIVE.value
    ):
        return ExpectedDirection.NEGATIVE.value
    if normalized.startswith("null") or normalized == ExpectedDirection.NULL.value:
        return ExpectedDirection.NULL.value
    if (
        normalized.startswith("positive")
        or normalized == ExpectedDirection.POSITIVE.value
    ):
        return ExpectedDirection.POSITIVE.value
    raise ValueError("hypothesis proposal has an unsupported expected direction")


def normalize_hypothesis_universe(
    text: str,
    target_universe: str | None = None,
) -> str:
    """Reconcile conflicting universe mentions against runtime universe (ADR-202)."""
    if not target_universe or not text:
        return text
    known_universes = [
        "TOP200",
        "TOP500",
        "TOP1000",
        "TOP2000",
        "TOP3000",
        "MINVOL1000",
    ]
    norm_text = text
    for univ in known_universes:
        if univ.lower() != target_universe.lower():
            norm_text = re.sub(
                rf"\b{re.escape(univ)}\b",
                target_universe,
                norm_text,
                flags=re.IGNORECASE,
            )
    return norm_text


def normalize_hypothesis_formulation(
    formulation: HypothesisFormulation,
    dossier: EvidenceDossier,
    *,
    target_universe: str | None = None,
) -> HypothesisFormulation:
    """Normalize compatible provider prose and validate any returned citations."""

    dossier_claim_ids = [claim.claim_id for claim in dossier.claims]
    claim_id_set = set(dossier_claim_ids)
    if isinstance(formulation, dict):
        provided_ids = list(formulation.get("supporting_claim_ids") or [])
        assumptions = list(formulation.get("assumptions") or [])
    else:
        provided_ids = list(getattr(formulation, "supporting_claim_ids", []) or [])
        assumptions = list(getattr(formulation, "assumptions", []) or [])

    unknown_claim_ids = [cid for cid in provided_ids if cid not in claim_id_set]
    if unknown_claim_ids:
        raise ValueError(f"Unknown supporting claim IDs: {unknown_claim_ids}")
    supporting_claim_ids = list(dict.fromkeys(provided_ids))[:8]
    source_horizon = dossier.source_horizon
    if source_horizon is not None:
        proposed_days = (
            formulation.get("holding_horizon_days", 20)
            if isinstance(formulation, dict)
            else formulation.holding_horizon_days
        )
        if source_horizon.unit.value != "days" or source_horizon.value != proposed_days:
            reason = (
                formulation.get("horizon_change_reason", "")
                if isinstance(formulation, dict)
                else formulation.horizon_change_reason
            )
            if not str(reason).strip():
                raise ValueError(
                    "Horizon change requires an explicit horizon_change_reason"
                )
            change = f"Horizon change: {source_horizon.value} {source_horizon.unit.value} -> {proposed_days} days: {str(reason).strip()}"
            assumptions = [change, *[item for item in assumptions if item != change]][
                :8
            ]

    if target_universe:
        assumptions = [
            normalize_hypothesis_universe(str(item), target_universe)
            for item in assumptions
        ]

    if isinstance(formulation, dict):
        rationale = str(
            formulation.get("rationale") or formulation.get("mechanism") or ""
        ).strip()
        exp_dir = formulation.get("expected_direction")
        proxies = list(
            formulation.get("target_proxies") or formulation.get("target_intents") or []
        )
        raw_statement = str(formulation.get("statement") or "")
        if target_universe:
            raw_statement = normalize_hypothesis_universe(
                raw_statement, target_universe
            )
        if not rationale:
            raise ValueError("hypothesis proposal is missing an economic rationale")
        form_dict = dict(formulation)
        form_dict.update(
            {
                "statement": raw_statement,
                "rationale": rationale,
                "expected_direction": normalize_expected_direction(exp_dir),
                "target_proxies": proxies[:32],
                "supporting_claim_ids": supporting_claim_ids,
                "assumptions": assumptions,
            }
        )
        return HypothesisFormulation.model_validate(form_dict)

    rationale = formulation.rationale.strip() or (formulation.mechanism or "").strip()
    target_proxies = list(formulation.target_proxies or formulation.target_intents)
    statement = formulation.statement
    if target_universe:
        statement = normalize_hypothesis_universe(statement, target_universe)
    if not rationale:
        raise ValueError("hypothesis proposal is missing an economic rationale")
    return formulation.model_copy(
        update={
            "statement": statement,
            "rationale": rationale,
            "expected_direction": normalize_expected_direction(
                formulation.expected_direction
            ),
            "target_proxies": target_proxies[:32],
            "supporting_claim_ids": supporting_claim_ids,
            "assumptions": assumptions,
        }
    )


class _HistoricalExperimentCompaction:
    """Method-object form of `compact_historical_experiments`: locals become attributes, phases become methods."""

    def __init__(
        self,
        experiments: Sequence[CandidateExperiment | dict[str, Any]] | None,
        top_k_sharpe: int,
        top_k_failures: int,
        category: str | None,
        enforce_factor_diversity: bool,
    ) -> None:
        self.experiments = experiments
        self.top_k_sharpe = top_k_sharpe
        self.top_k_failures = top_k_failures
        self.category = category
        self.enforce_factor_diversity = enforce_factor_diversity

    def run(self) -> list[dict[str, Any]]:
        if not self.experiments:
            return []

        self.successes: list[tuple[float, dict[str, Any]]] = []
        self.failures: list[dict[str, Any]] = []
        self.seen_failure_signatures: set[str] = set()

        self.normalized_cat = self.category.strip().lower() if self.category else None

        for self.exp in self.experiments:
            if self._ingest_experiment():
                break

        # Sort successes descending by Sharpe
        self.successes.sort(key=lambda item: item[0], reverse=True)

        # ADR-216: Factor diversity enforcement
        self.top_successes: list[dict[str, Any]] = []
        self.seen_factor_signatures: set[str] = set()

        for self.sh, self.rec in self.successes:
            if len(self.top_successes) >= self.top_k_sharpe:
                break
            if self.enforce_factor_diversity:
                self.rec_fields = self.rec.get("fields") or []
                self.primary_sig = self.rec_fields[0] if self.rec_fields else "generic"
                if self.primary_sig in self.seen_factor_signatures:
                    continue
                self.seen_factor_signatures.add(self.primary_sig)

            self.top_successes.append(self.rec)

        self.top_failures = self.failures[: self.top_k_failures]

        # Combine ensuring no duplicate experiment_id
        self.combined: list[dict[str, Any]] = []
        self.seen_ids: set[str] = set()
        for item in self.top_successes + self.top_failures:
            self.eid = (
                item.get("experiment_id")
                or item.get("candidate_id")
                or str(len(self.seen_ids))
            )
            if self.eid not in self.seen_ids:
                self.seen_ids.add(self.eid)
                self.combined.append(item)

        return self.combined

    def _read_experiment(self) -> bool | None:
        """Unpack a candidate or dict experiment into metrics, reasons and category."""
        self.exp_cat = None
        if isinstance(self.exp, CandidateExperiment):
            self.exp_cand = self.exp.candidate
            self.exp_sim = self.exp.simulation
            self.exp_eval = self.exp.evaluation
            self.cand_id = self.exp_cand.candidate_id if self.exp_cand else "unknown"
            self.expr = self.exp_cand.expression if self.exp_cand else ""
            self.metrics = (
                self.exp.metrics or (self.exp_sim.metrics if self.exp_sim else {}) or {}
            )
            self.reasons = (
                self.exp.rejection_reasons
                or (self.exp_eval.rejection_reasons if self.exp_eval else [])
                or []
            )
            self.passed = self.exp_eval.passed if self.exp_eval else False
            self.exp_id = self.exp.experiment_id
            self.exp_cat = getattr(self.exp, "category", None) or (
                getattr(self.exp_cand, "category", None) if self.exp_cand else None
            )
        elif isinstance(self.exp, dict):
            self.raw_cand = self.exp.get("candidate")
            if isinstance(self.raw_cand, dict):
                self.cand_id = str(
                    self.raw_cand.get("candidate_id")
                    or self.exp.get("candidate_id", "")
                )
                self.expr = str(
                    self.raw_cand.get("expression") or self.exp.get("expression", "")
                )
                self.cand_cat = self.raw_cand.get("category")
            else:
                self.cand_id = str(self.exp.get("candidate_id", ""))
                self.expr = str(self.exp.get("expression", ""))
                self.cand_cat = None
            self.metrics = self.exp.get("metrics", {}) or {}
            self.reasons = self.exp.get("rejection_reasons", []) or []
            self.passed = bool(self.exp.get("passed", False))
            self.exp_id = str(self.exp.get("experiment_id", ""))
            self.exp_cat = self.exp.get("category") or self.cand_cat
        else:
            return False
        return None

    def _skip_filtered_experiment(self) -> bool | None:
        """Skip experiments outside the requested category or without a usable Sharpe."""
        if self.normalized_cat is not None:
            self.cand_cat_str = str(self.exp_cat or "").strip().lower()
            if self.cand_cat_str and self.normalized_cat not in self.cand_cat_str:
                return False

        try:
            self.sharpe = float(self.metrics.get("sharpe", 0.0) or 0.0)
        except ValueError, TypeError:
            self.sharpe = 0.0
        return None

    def _extract_formula_features(self) -> None:
        """Extract function names and field tokens from the expression."""
        self.expr_str = self.expr
        self.tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", self.expr_str)
        self.function_names = {
            match.group(1).lower()
            for match in _FORMULA_CALL_START.finditer(self.expr_str)
        }
        self.field_tokens = sorted(
            {
                t.lower()
                for t in self.tokens
                if t.lower() not in self.function_names
                and t.lower()
                not in {
                    "group_neutralize",
                    "ts_decay_linear",
                    "signed_power",
                    "group_rank",
                    "rank",
                    "zscore",
                    "ts_zscore",
                    "ts_delta",
                    "ts_mean",
                    "ts_backfill",
                    "multiply",
                    "divide",
                    "subtract",
                    "add",
                    "max",
                    "min",
                    "abs",
                    "subindustry",
                    "industry",
                    "sector",
                    "market",
                }
            }
        )

    def _record_experiment(self) -> None:
        """Record the experiment as a success or a distinct failure signature."""
        self.record: dict[str, Any] = {
            "experiment_id": self.exp_id,
            "candidate_id": self.cand_id,
            "expression": self.expr,
            "metrics": self.metrics,
            "rejection_reasons": self.reasons,
            "passed": self.passed,
            "category": str(self.exp_cat or ""),
            "fields": self.field_tokens,
        }

        if self.passed or self.sharpe > 0.0:
            self.successes.append((self.sharpe, self.record))
        else:
            self.sig = self.reasons[0] if self.reasons else "UNKNOWN_FAILURE"
            if self.sig not in self.seen_failure_signatures:
                self.seen_failure_signatures.add(self.sig)
                self.failures.append(self.record)

    def _ingest_experiment(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        early = self._read_experiment()
        if early is not None:
            return early

        # ADR-216: Category scope filtering
        early = self._skip_filtered_experiment()
        if early is not None:
            return early

        self._extract_formula_features()

        self._record_experiment()
        return False


def compact_historical_experiments(
    experiments: Sequence[CandidateExperiment | dict[str, Any]] | None,
    *,
    top_k_sharpe: int = 5,
    top_k_failures: int = 3,
    category: str | None = None,
    enforce_factor_diversity: bool = False,
) -> list[dict[str, Any]]:
    """Prune historical experiments to top K Sharpe performers + top N distinct failure summaries.

    ADR-216: Scopes by category/dataset and enforces factor diversity to prevent
    historical top performers from anchoring and monopolizing subsequent hypothesis spaces.
    """
    return _HistoricalExperimentCompaction(
        experiments=experiments,
        top_k_sharpe=top_k_sharpe,
        top_k_failures=top_k_failures,
        category=category,
        enforce_factor_diversity=enforce_factor_diversity,
    ).run()
