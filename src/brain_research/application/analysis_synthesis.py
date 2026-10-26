"""Analysis synthesis helpers split from analysis."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from brain_research.application.analysis_diagnostics import (
    AlphaDiagnosticEngine,
)
from brain_research.application.experiment_controller import ExperimentController
from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.evaluation import (
    DiagnosticReport,
)
from brain_research.domain.memory import extract_expression_fields
from brain_research.domain.models import (
    Experiment,
    ResearchFinding,
    ResearchHypothesis,
    utc_now,
)
from brain_research.llm_contracts.base import LLMClientProtocol
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.synthesis import (
    CompactExperimentSignal,
    FindingReflectionInput,
    FindingReflectionTask,
    PriorFindingSummary,
)
from brain_research.llm_contracts.synthesis import (
    SynthesisReflection as SynthesisReflection,
)

logger = logging.getLogger(__name__)


MAX_PRIOR_FINDINGS_IN_PROMPT = 3


def _build_reflection_input(
    *,
    hypothesis: ResearchHypothesis,
    experiments: list[Experiment],
    peak_metrics: dict[str, Any],
    failure_reasons: list[str],
    diag_report: DiagnosticReport | None = None,
    prior_findings: list[ResearchFinding] | None = None,
    policy: Any | None = None,
) -> FindingReflectionInput:
    """Single typed reflection context shared by the contract task and legacy generator path."""
    return FindingReflectionInput(
        hypothesis_id=hypothesis.hypothesis_id,
        hypothesis_statement=str(hypothesis.statement or ""),
        hypothesis_rationale=str(hypothesis.rationale or ""),
        experiments=[
            CompactExperimentSignal.from_experiment(exp) for exp in experiments or []
        ],
        peak_metrics=peak_metrics or {},
        failure_reasons=list(failure_reasons or []),
        policy=PolicyRequirements.from_policy(policy),
        stability_flag=(diag_report.stability_flag if diag_report else None),
        prior_findings=[
            PriorFindingSummary(
                finding_id=f.finding_id,
                conclusion=f.conclusion,
                failure_mode=f.failure_mode,
                tags=list(f.tags),
            )
            for f in (prior_findings or [])[-MAX_PRIOR_FINDINGS_IN_PROMPT:]
        ],
    )


def _build_reflection_prompt(**kwargs: Any) -> tuple[str, str]:
    task = FindingReflectionTask()
    payload = _build_reflection_input(**kwargs)
    return task.build_system_prompt(payload), task.build_user_prompt(payload)


def _parse_reflection_response(raw: Any) -> SynthesisReflection:
    if isinstance(raw, SynthesisReflection):
        return raw

    if isinstance(raw, dict):
        d = dict(raw)
        if "confidence" in d:
            try:
                c = float(d["confidence"])
                if c > 1.0:
                    c = c / 100.0
                d["confidence"] = max(0.0, min(1.0, c))
            except ValueError, TypeError:
                d["confidence"] = 0.5
        return SynthesisReflection.model_validate(d)

    if isinstance(raw, str):
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return _parse_reflection_response(parsed)
        except json.JSONDecodeError:
            pass
        if cleaned:
            return SynthesisReflection(
                conclusion=cleaned,
                confidence=0.7,
                evidence_summary="",
                tags=["dynamic_reflection"],
            )
        raise ValueError("Reflection returned empty string")

    # Object with attributes
    conclusion_val = getattr(raw, "conclusion", None)
    if isinstance(conclusion_val, str) and conclusion_val.strip():
        return SynthesisReflection(
            conclusion=conclusion_val.strip(),
            confidence=float(getattr(raw, "confidence", 0.7)),
            evidence_summary=str(getattr(raw, "evidence_summary", "")),
            tags=list(getattr(raw, "tags", [])),
        )

    raise ValueError(f"Unrecognized reflection response format: {type(raw)}")


class _FindingSynthesis:
    """Method-object form of `FindingSynthesizer.synthesize`: locals become attributes, phases become methods."""

    def __init__(self, owner: "FindingSynthesizer") -> None:
        self.owner = owner

    def run(
        self,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        *,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> ResearchFinding | None:
        self.hypothesis = hypothesis
        self.experiments = experiments
        self.prior_findings = prior_findings
        self.policy = policy
        self.trace_metadata = trace_metadata
        self.hyp_exps = [
            e
            for e in self.experiments
            if e.hypothesis_id == self.hypothesis.hypothesis_id
        ]
        if not self.hyp_exps:
            return None

        self._tally_experiments()
        # Collect diagnostic report from key experiment
        self._diagnose_best_experiment()
        self._reflect()
        self._resolve_finding_text()

        self._derive_directive_and_category()

        return ResearchFinding(
            finding_id=f"finding-{self.finding_id_hash}",
            hypothesis_id=self.hypothesis.hypothesis_id,
            hypothesis_statement=self.hypothesis.statement,
            conclusion=self.conclusion,
            confidence=round(max(0.0, min(1.0, self.confidence)), 2),
            evidence_summary=self.evidence_summary,
            supporting_experiments=self.supporting,
            contradicting_experiments=self.contradicting,
            failure_patterns=self.all_failures,
            recommended_next_actions=self.next_actions,
            tags=self.tags,
            category=self.finding_category,
            parent_experiment_id=self.best_exp.experiment_id if self.best_exp else None,
            root_cause_code=self.root_cause_code,
            evidence_experiment_ids=self.evidence_experiment_ids,
            target_fields=self.owner._catalogued_fields_for_expression(
                self.best_exp.expression if self.best_exp else None
            ),
            branch_directives=self.directive.branches,
            stop_rule=(
                "close_failure_basin_after_two_non_improving_rounds"
                if self.directive.stop
                else None
            ),
            history_count=len(self.hyp_exps),
            created_at=utc_now(),
        )

    def _tally_experiments(self) -> None:
        """Tally supporting/contradicting experiments, failures and the best Sharpe."""
        self.active_policy = self.policy or self.owner.policy

        self.supporting: list[str] = []
        self.contradicting: list[str] = []
        self.all_failures: list[str] = []

        self.max_sharpe: float = float("-inf")
        self.best_exp: Experiment | None = None
        self.has_passed = False

        for self.exp in self.hyp_exps:
            self.metrics = self.exp.metrics or {}
            self.sharpe = self.metrics.get("sharpe", float("-inf"))
            self.passed = self.exp.evaluation.passed if self.exp.evaluation else False

            if self.passed:
                self.supporting.append(self.exp.experiment_id)
                self.has_passed = True
            elif (
                self.sharpe < 0.8
                or "THRESHOLD_FAILED:sharpe" in self.exp.rejection_reasons
                or any("SHARPE" in r for r in self.exp.rejection_reasons)
            ):
                self.contradicting.append(self.exp.experiment_id)

            if self.sharpe > self.max_sharpe or self.best_exp is None:
                self.max_sharpe = self.sharpe
                self.best_exp = self.exp

            for self.reason in self.exp.rejection_reasons:
                if self.reason not in self.all_failures:
                    self.all_failures.append(self.reason)

        if self.max_sharpe == float("-inf"):
            self.max_sharpe = 0.0
            self.best_exp = self.hyp_exps[0] if self.hyp_exps else None

    def _diagnose_best_experiment(self) -> None:
        """Diagnose the best experiment and gather peak metrics."""
        self.target_exp = self.best_exp or self.hyp_exps[-1]
        self.catalog_operators = self.owner._get_catalog_operators()
        self.diag_engine = AlphaDiagnosticEngine(
            catalog_operators=self.catalog_operators
        )
        self.diag_report = self.diag_engine.diagnose(self.target_exp)
        self.owner.last_diagnostic_report = self.diag_report

        self.best_metrics = (self.best_exp.metrics or {}) if self.best_exp else {}
        self.peak_metrics: dict[str, Any] = {
            "max_sharpe": round(self.max_sharpe, 4),
            "best_turnover": round(self.best_metrics.get("turnover", 0.0), 4),
            "best_fitness": round(self.best_metrics.get("fitness", 0.0), 4),
            "total_experiments": len(self.hyp_exps),
            "supporting_count": len(self.supporting),
            "contradicting_count": len(self.contradicting),
            "has_passed": self.has_passed,
        }

        self.active_unresolved_failures = self.owner._get_unresolved_failure_reasons(
            self.hyp_exps
        )

    def _reflect(self) -> None:
        """Reflect through the generator; flag unverified mechanism claims."""
        self.reflection: SynthesisReflection | None = None
        self.unverified_claim_detected = False
        if self.owner.generator is not None:
            try:
                self.reflection = self.owner._reflect_with_generator(
                    hypothesis=self.hypothesis,
                    experiments=self.hyp_exps,
                    peak_metrics=self.peak_metrics,
                    failure_reasons=self.active_unresolved_failures,
                    diag_report=self.diag_report,
                    prior_findings=self.prior_findings,
                    policy=self.active_policy,
                    trace_metadata=self.trace_metadata,
                )
                if any(
                    self.owner._contains_formula_recipe(
                        value, self.hyp_exps, self.diag_report, self.catalog_operators
                    )
                    for value in (
                        self.reflection.conclusion,
                        self.reflection.evidence_summary,
                    )
                ):
                    self.reflection = None
                elif self.owner._contains_unverified_or_invalid_claims(
                    self.reflection, self.has_passed, len(self.hyp_exps)
                ):
                    self.reflection = None
                    self.unverified_claim_detected = True
            except Exception as exc:
                logger.warning(
                    "Dynamic reflection failed for hypothesis '%s', falling back to heuristic: %s",
                    self.hypothesis.hypothesis_id,
                    exc,
                )
                self.reflection = None

        self.owner.last_reflection = self.reflection

    def _resolve_finding_text(self) -> None:
        """Resolve the conclusion, confidence, evidence summary and tags."""
        if self.reflection is not None:
            self.conclusion = self.reflection.conclusion
            self.confidence = self.reflection.confidence
            self.evidence_summary = self.reflection.evidence_summary
            if not self.evidence_summary:
                self.evidence_summary = (
                    f"Evaluated {len(self.hyp_exps)} experiment(s). "
                    f"Supporting: {len(self.supporting)}, Contradicting: {len(self.contradicting)}. "
                    f"Observed failure modes: {', '.join(self.all_failures) or 'None'}."
                )
            self.tags = (
                list(self.reflection.tags)
                if self.reflection.tags
                else ["synthesized_finding", "dynamic_reflection"]
            )
            self.next_actions = self.owner._fallback_next_actions(self.all_failures)
        else:
            (
                self.conclusion,
                self.confidence,
                self.evidence_summary,
                self.tags,
                self.next_actions,
            ) = self.owner._heuristic_synthesize(
                hyp_exps=self.hyp_exps,
                supporting=self.supporting,
                contradicting=self.contradicting,
                all_failures=self.all_failures,
                max_sharpe=self.max_sharpe,
                best_exp=self.best_exp,
                has_passed=self.has_passed,
                diag_report=self.diag_report,
            )
            if (
                self.unverified_claim_detected
                and "mechanism_unverified" not in self.tags
            ):
                self.tags.append("mechanism_unverified")

    def _derive_directive_and_category(self) -> None:
        """Derive the experiment directive, evidence ids and finding category."""
        self.finding_id_hash = hashlib.sha256(
            f"{self.hypothesis.hypothesis_id}:{len(self.hyp_exps)}:{self.conclusion[:40]}".encode()
        ).hexdigest()[:16]

        self.root_cause_code = (
            self.all_failures[0].upper() if self.all_failures else None
        )
        self.controller = ExperimentController()
        self.directive = self.controller.decide(
            root_cause_code=self.root_cause_code,
            history=self.hyp_exps,
            prior_experiment_ids=[
                experiment.experiment_id for experiment in self.hyp_exps
            ],
            current_expression=self.best_exp.expression if self.best_exp else None,
            metrics=self.best_metrics,
            metrics_complete=bool(
                self.best_exp and self.best_exp.simulation and self.best_exp.evaluation
            ),
            branch_directives=self.next_actions,
        )
        self.evidence_experiment_ids = list(
            dict.fromkeys([*self.supporting, *self.contradicting])
        )

        self.finding_category: str | None = None
        if getattr(self.hypothesis, "category", None):
            self.finding_category = str(self.hypothesis.category)
        elif getattr(self.hypothesis, "target_categories", None):
            self.finding_category = str(self.hypothesis.target_categories[0])
        elif self.hypothesis.tags:
            self.finding_category = str(self.hypothesis.tags[0])


def _is_usable_task_reflection(res: Any) -> bool:
    """Whether a typed reflection task result carries a usable conclusion."""
    return bool(
        isinstance(res, SynthesisReflection)
        or (isinstance(res, dict) and "conclusion" in res)
        or (isinstance(res, str) and res.strip())
        or (
            hasattr(res, "conclusion")
            and isinstance(getattr(res, "conclusion", None), str)
            and getattr(res, "conclusion", "").strip()
        )
    )


def _reflect_via_clients(
    gen: Any, finding_input: Any, reflection_metadata: dict[str, Any]
) -> Any:
    """Run the typed reflection task against the generator's LLM clients."""
    candidates_to_try: list[Any] = []
    inner_client = getattr(gen, "client", None)
    if isinstance(inner_client, LLMClientProtocol):
        candidates_to_try.append(inner_client)
    if callable(getattr(gen, "complete_json", None)):
        candidates_to_try.append(gen)
    if (
        inner_client is not None
        and callable(getattr(inner_client, "complete_json", None))
        and inner_client not in candidates_to_try
    ):
        candidates_to_try.append(inner_client)

    task = FindingReflectionTask()
    for candidate_client in candidates_to_try:
        try:
            res = task.execute(
                candidate_client, finding_input, metadata=reflection_metadata
            )
        except Exception:
            logger.debug(
                "Suppressed exception in _reflect_with_generator()", exc_info=True
            )
            continue
        if _is_usable_task_reflection(res):
            return res
    return None


def _reflect_via_callables(gen: Any, **call_kwargs: Any) -> Any:
    """Fall back to ``gen.reflect``, ``gen.generate`` and ``gen`` itself, in order."""
    for method_name in ("reflect", "generate", None):
        fn = gen if method_name is None else getattr(gen, method_name, None)
        if not callable(fn):
            continue
        try:
            res = fn(**call_kwargs)
        except Exception:
            continue
        if isinstance(res, (SynthesisReflection, dict, str)) or hasattr(
            res, "conclusion"
        ):
            return res
    return None


class FindingSynthesizer:
    """Synthesizes structured research findings across one or more experiments."""

    def __init__(
        self,
        generator: Any | None = None,
        catalog_operators: list[str] | None = None,
        policy: Any | None = None,
    ) -> None:
        self.generator = generator
        self._catalog_operators = list(catalog_operators) if catalog_operators else None
        self.policy = policy
        self.last_reflection: SynthesisReflection | None = None
        self.last_diagnostic_report: DiagnosticReport | None = None

    @staticmethod
    def _get_unresolved_failure_reasons(experiments: list[Any]) -> list[str]:
        """Return active unresolved rejection reasons from the latest candidate, excluding resolved historical codes."""
        if not experiments:
            return []
        latest = experiments[-1]
        reasons = getattr(latest, "rejection_reasons", None)
        if isinstance(reasons, (list, tuple, set)):
            return list(dict.fromkeys(str(r) for r in reasons if str(r).strip()))
        return []

    @staticmethod
    def _contains_formula_recipe(
        text: str,
        experiments: list[Experiment],
        diag_report: DiagnosticReport | None,
        catalog_operators: list[str],
    ) -> bool:
        if not text:
            return False
        lowered_text = text.lower()
        known_expressions = [
            str(getattr(experiment, "expression", "") or "")
            for experiment in experiments
        ]
        if any(
            expression and expression.lower() in lowered_text
            for expression in known_expressions
        ):
            return True
        prescription = getattr(diag_report, "actionable_prescription", "") or ""
        if prescription and prescription.lower() in lowered_text:
            return True
        operator_recipe = r"\b(apply|use|try|switch|replace|wrap|extend|increase|decrease|reduce|introduce|remove|change|modify|adjust|set)\b"
        if any(
            re.search(
                rf"{operator_recipe}.{{0,80}}\b{re.escape(operator.lower())}\b",
                lowered_text,
            )
            or re.search(rf"\b{re.escape(operator.lower())}\(", lowered_text)
            for operator in catalog_operators
            if operator
        ):
            return True
        formula_call = r"\b[a-z_]\w*\(\s*[a-z_]\w*(?:\s*,[^)]*)?\s*\)"
        function_recipe = (
            r"\b(apply|use|try|switch|replace|wrap|extend|increase|decrease|reduce|introduce|remove|change|modify|adjust|set)\b"
            r".{0,80}\b[a-z_]\w*\("
        )
        if re.search(formula_call, text) or re.search(
            function_recipe, text, re.IGNORECASE
        ):
            return True
        objective_stratification = (
            r"\brobustness checks?\b.{0,40}\bshould use\b.{0,40}"
            r"\bholding period strata\b.{0,40}\breport\b.{0,40}"
            r"\bsubgroup (?:results|metrics|performance)\b"
        )
        text = re.sub(objective_stratification, "", text, flags=re.IGNORECASE)
        parameter_terms = (
            r"lookbacks?|windows?|holding\s+horizons?|holding\s+periods?"
            r"|decay|smoothing|normalization"
        )
        technical_targets = rf"(?:operator|{parameter_terms}|formula|expression|signal|polarity|direction|sign)"
        action_verbs = (
            r"set|change|modify|adjust|tune|tunes|tuned|optimize|optimizes|optimized"
            r"|recalibrate|recalibrates|recalibrated|calibrate|calibrates|calibrated"
            r"|choose|select|use|apply|try|extend|increase|decrease|reduce|lower"
            r"|improve|replace|switch|wrap|remove|reverse|invert|flip|negate|swap"
        )
        explicit_recommendation = (
            rf"\b(recommend(?:ed|s)?|suggest(?:ed|s)?|try|use|apply|set|change|modify|adjust|"
            r"tune|tunes|tuned|optimize|optimizes|optimized|recalibrate|recalibrates|"
            r"recalibrated|calibrate|calibrates|calibrated)\b"
            rf".{{0,120}}\b{technical_targets}\b"
        )
        should_must_recipe = (
            rf"\b(?:should|must)\s+(?:be\s+)?(?:{action_verbs})\b"
            rf".{{0,120}}\b{technical_targets}\b"
        )
        recommendation_after_parameter = (
            rf"\b{technical_targets}\b.{{0,80}}"
            r"\b(?:is|are|be)\s+(?:recommended|suggested|required)\b"
        )
        imperative_recipe = (
            rf"(?:^|[.!?,;]\s*)(?:please\s+)?(?:{action_verbs})\b"
            rf".{{0,120}}\b{technical_targets}\b"
        )
        directional_tradeoff = (
            rf"\b(longer|shorter)\b.{{0,40}}\b(?:{parameter_terms})\b.{{0,80}}"
            r"\b(reduce|reduces|lower|lowers|decrease|decreases|improve|improves|increase|increases|extend|extends)\b"
        )
        return bool(
            re.search(explicit_recommendation, text, flags=re.IGNORECASE)
            or re.search(should_must_recipe, text, flags=re.IGNORECASE)
            or re.search(recommendation_after_parameter, text, flags=re.IGNORECASE)
            or re.search(imperative_recipe, text, flags=re.IGNORECASE)
            or re.search(directional_tradeoff, text, flags=re.IGNORECASE)
        )

    @staticmethod
    def _fallback_next_actions(failure_reasons: list[str]) -> list[str]:
        """Return objective evidence checks, never formula or operator recipes."""
        reasons = " ".join(str(reason).upper() for reason in failure_reasons)
        actions: list[str] = []
        if "METRICS_EXTRACTION_SUSPECT" in reasons or "MISSING_METRIC" in reasons:
            actions.append(
                "Collect complete, authoritative evaluation metrics before making a continuation decision."
            )
        if (
            "THRESHOLD_FAILED" in reasons
            or "LOW_SHARPE" in reasons
            or "LOW_FITNESS" in reasons
        ):
            actions.append(
                "Compare observed metrics with active policy thresholds and document the measured trade-offs."
            )
        if "HIGH_TURNOVER" in reasons:
            actions.append(
                "Measure turnover alongside Sharpe and Fitness, then assess the observed execution trade-off."
            )
        if "CONCENTRATED_WEIGHT" in reasons:
            actions.append(
                "Measure weight concentration and cross-sectional dispersion against the applicable limits."
            )
        if not actions:
            actions = [
                "Review observed metrics and failure evidence before selecting the next research step.",
                "Verify holdout, sub-period, and correlation evidence before making a continuation decision.",
            ]
        return list(dict.fromkeys(actions))[:4]

    def _get_catalog_operators(self) -> list[str]:
        if self._catalog_operators is not None:
            return self._catalog_operators
        gen = self.generator
        if gen is not None:
            catalog = getattr(gen, "catalog", None)
            if catalog is not None and hasattr(catalog, "operators"):
                operators = getattr(catalog, "operators", None)
                if isinstance(operators, (list, tuple, set)):
                    return [
                        getattr(op, "name", str(op))
                        for op in operators
                        if isinstance(op, (str, object)) and hasattr(op, "name")
                    ]
        return []

    def _catalogued_fields_for_expression(self, expression: str | None) -> list[str]:
        if not expression or self.generator is None:
            return []
        catalog = getattr(self.generator, "catalog", None)
        if catalog is None or not hasattr(catalog, "field_names"):
            return []
        raw_field_names = getattr(catalog, "field_names", ())
        field_names = (
            raw_field_names() if callable(raw_field_names) else raw_field_names
        )
        if not isinstance(field_names, (list, tuple, set, frozenset)):
            return []
        canonical_names = {
            str(name).lower(): str(name) for name in field_names if str(name)
        }
        operator_names = {name.lower() for name in self._get_catalog_operators()}
        return list(
            dict.fromkeys(
                canonical_names[token.lower()]
                for token in extract_expression_fields(expression)
                if token.lower() in canonical_names
                and token.lower() not in operator_names
            )
        )

    @staticmethod
    def _contains_unverified_or_invalid_claims(
        reflection: SynthesisReflection,
        has_passed: bool,
        total_exps: int,
    ) -> bool:
        """Detect unverified causal assertions, mismatched populations, or false validation."""
        conc_lower = (reflection.conclusion or "").lower()
        if not has_passed and any(
            term in conc_lower
            for term in (
                "hypothesis validated",
                "validated hypothesis",
                "passed evaluation",
                "passed qualification",
            )
        ):
            return True

        unverified_causal_phrases = (
            "driven entirely by",
            "solely due to",
            "attributable entirely to",
            "caused exclusively by",
            "proven mechanism",
        )
        if any(phrase in conc_lower for phrase in unverified_causal_phrases):
            return True

        # Check for quantitative claims of the form "X out of Y"
        pop_matches = re.findall(r"(\w+)\s+out\s+of\s+(\w+)", conc_lower)
        word_to_num = {
            "one": 1,
            "two": 2,
            "three": 3,
            "four": 4,
            "five": 5,
            "six": 6,
            "seven": 7,
            "eight": 8,
            "nine": 9,
            "ten": 10,
        }
        for x_str, y_str in pop_matches:
            try:
                y = int(y_str) if y_str.isdigit() else word_to_num.get(y_str)
                x = int(x_str) if x_str.isdigit() else word_to_num.get(x_str)
                if y is not None and y != total_exps:
                    return True
                if x is not None and x > total_exps:
                    return True
            except Exception:
                logger.debug(
                    "Suppressed exception in _contains_unverified_or_invalid_claims()",
                    exc_info=True,
                )
                pass

        return False

    def synthesize(
        self,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        *,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> ResearchFinding | None:
        return _FindingSynthesis(self).run(
            hypothesis=hypothesis,
            experiments=experiments,
            prior_findings=prior_findings,
            policy=policy,
            trace_metadata=trace_metadata,
        )

    def _reflect_with_generator(
        self,
        *,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        peak_metrics: dict[str, Any],
        failure_reasons: list[str],
        diag_report: DiagnosticReport | None = None,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> SynthesisReflection:
        system_prompt, user_prompt = _build_reflection_prompt(
            hypothesis=hypothesis,
            experiments=experiments,
            peak_metrics=peak_metrics,
            failure_reasons=failure_reasons,
            diag_report=diag_report,
            prior_findings=prior_findings,
            policy=policy,
        )

        if self.generator is None:
            raise ValueError("Generator is not provided")
        gen: Any = self.generator
        reflection_metadata = {
            "hypothesis_id": hypothesis.hypothesis_id,
            "lineage_id": getattr(hypothesis, "lineage_id", None)
            or hypothesis.hypothesis_id,
            "context_snapshot_hash": getattr(hypothesis, "context_snapshot_hash", None),
            "experiment_count": len(experiments),
            **(trace_metadata or {}),
        }
        finding_input = _build_reflection_input(
            hypothesis=hypothesis,
            experiments=experiments,
            peak_metrics=peak_metrics,
            failure_reasons=failure_reasons,
            diag_report=diag_report,
            prior_findings=prior_findings,
            policy=policy,
        )
        raw_response = _reflect_via_clients(gen, finding_input, reflection_metadata)
        if raw_response is None:
            raw_response = _reflect_via_callables(
                gen,
                hypothesis=hypothesis,
                experiments=experiments,
                peak_metrics=peak_metrics,
                failure_reasons=failure_reasons,
                prompt=user_prompt,
            )
        if raw_response is None:
            raise ValueError(f"Unable to extract reflection from generator {type(gen)}")

        return _parse_reflection_response(raw_response)

    def _heuristic_synthesize(
        self,
        *,
        hyp_exps: list[Experiment],
        supporting: list[str],
        contradicting: list[str],
        all_failures: list[str],
        max_sharpe: float,
        best_exp: Experiment | None,
        has_passed: bool,
        diag_report: DiagnosticReport | None,
    ) -> tuple[str, float, str, list[str], list[str]]:
        tags: list[str] = ["synthesized_finding"]

        if has_passed and best_exp:
            best_sharpe = best_exp.metrics.get("sharpe", 0.0)
            best_turnover = best_exp.metrics.get("turnover", 0.0)
            conclusion = (
                "Hypothesis validated: The best evaluated candidate demonstrates "
                f"Sharpe {best_sharpe:.2f} and Turnover {best_turnover:.2f}. "
                "The recorded evaluation passed its configured criteria."
            )
            confidence = min(0.95, 0.70 + 0.08 * len(supporting))
            tags.append("validated_hypothesis")
        elif any("HIGH_TURNOVER" in r for r in all_failures):
            best_turnover = (
                (best_exp.metrics or {}).get("turnover", 0.0) if best_exp else 0.0
            )
            conclusion = (
                f"Peak Sharpe was {max_sharpe:.2f} with turnover {best_turnover:.2f}. "
                "Observed turnover constrains execution feasibility relative to the measured signal performance."
            )
            confidence = 0.75
            tags.append("turnover_constrained")
        elif len(hyp_exps) >= 3 and max_sharpe < 0.8:
            conclusion = (
                f"Across {len(hyp_exps)} experiments, maximum observed Sharpe was "
                f"{max_sharpe:.2f}; the results did not meet the configured evaluation criteria."
            )
            confidence = 0.88
            tags.append("rejected_hypothesis")
        else:
            conclusion = (
                f"Evidence remains preliminary after {len(hyp_exps)} experiment(s), "
                f"with peak Sharpe {max_sharpe:.2f}; current observations do not establish robustness."
            )
            confidence = min(0.95, 0.55 + 0.05 * len(hyp_exps))
            tags.append("preliminary")

        evidence_summary = (
            f"Evaluated {len(hyp_exps)} experiment(s). "
            f"Supporting: {len(supporting)}, Contradicting: {len(contradicting)}. "
            f"Observed failure modes: {', '.join(all_failures) or 'None'}."
        )
        if diag_report:
            if (
                diag_report.stability_flag == "DECAYING_SIGNAL"
                and "decaying_signal" not in tags
            ):
                tags.append("decaying_signal")
            elif (
                diag_report.stability_flag == "LUCKY_SPIKE"
                and "lucky_spike" not in tags
            ):
                tags.append("lucky_spike")

        next_actions = self._fallback_next_actions(all_failures)
        return conclusion, confidence, evidence_summary, tags, next_actions
