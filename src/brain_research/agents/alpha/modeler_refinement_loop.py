"""Shared LLM-refinement loop of the modeler: candidate context, client, request, validate/repair/compile."""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import TYPE_CHECKING, Any, Sequence

from brain_research.agents.alpha.modeler_lineage import _LineageAnchor
from brain_research.agents.alpha.utils import _is_timeout_error, _safe_candidate_id
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.config import load_settings
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.ast.stabilizers import describe_unconstrained_divide
from brain_research.domain.expression_limits import MAX_GROUP_OPERATOR_NESTING
from brain_research.domain.models import (
    AlphaCandidate,
)
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.operator_prompt_view import operator_reference
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.domain.transformations import (
    has_unconstrained_divide,
)
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    SyntaxRepairInput,
    SyntaxRepairTask,
)

if TYPE_CHECKING:
    from brain_research.agents.alpha.modeler import AlphaModeler

logger = logging.getLogger(__name__)


def _build_syntax_repair_hints(raw_expr: str, val: Any) -> list[str]:
    """Build targeted FASTEXPR syntax and semantic repair hints for LLM repair."""
    hints: list[str] = []
    if "=" in raw_expr:
        hints.append(
            "FASTEXPR does not support keyword arguments with '='. All operator arguments must be positional."
        )
    errors_str = [str(e) for e in getattr(val, "errors", [])]
    error_details = getattr(val, "error_details", [])
    if any("EVENT" in s for s in errors_str):
        hints.append(
            "EVENT data type cannot be passed to continuous matrix or time-series operators such as ts_backfill. Select a continuous matrix field from the catalog instead."
        )
    if has_unconstrained_divide(raw_expr) or any(
        "UNCONSTRAINED" in s for s in errors_str
    ):
        hints.append(
            "UNCONSTRAINED DENOMINATOR DETECTED: denominators near zero cause simulation "
            "crashes and extreme weight concentration. "
            + describe_unconstrained_divide(raw_expr).split(": ", 1)[1]
            + " Alternatively reformulate the ratio as a difference or spread."
        )
    if any("ARITY_MISMATCH" in s for s in errors_str) or any(
        getattr(d, "rule_code", "") == "ARITY_MISMATCH" for d in error_details
    ):
        hints.append(
            "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
            "Ensure single-argument operators do not receive secondary threshold parameters."
        )
        if "winsorize" in raw_expr.lower():
            hints.append(
                "SINGLE-ARITY 'winsorize': the catalog signature accepts exactly one argument. "
                "Remove the extra threshold argument."
            )
    if any("STATIC_DIVISION_BY_ZERO" in s for s in errors_str) or any(
        getattr(d, "rule_code", "") == "STATIC_DIVISION_BY_ZERO" for d in error_details
    ):
        hints.append(
            "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
        )
    if any(
        "EXCESSIVE_GROUP_OPERATOR_NESTING" in s or "group operator nesting" in s.lower()
        for s in errors_str
    ):
        hints.append(
            "EXCESSIVE GROUP OPERATOR NESTING: group operators "
            f"must not be nested more than {MAX_GROUP_OPERATOR_NESTING} levels deep. "
            "Reduce the nesting by removing redundant group wrappers or using non-group normalization."
        )
    if any(
        "expression depth" in s.lower()
        or "ast depth" in s.lower()
        or (
            ("exceeds limit" in s.lower() or "depth" in s.lower())
            and "group" not in s.lower()
        )
        for s in errors_str
    ):
        hints.append(
            "AST DEPTH EXCEEDED: Flatten redundant outer wrappers and simplify nested scaling wrappers while strictly preserving denominator protection on all divide() calls."
        )
    if any("HETEROGENEOUS_QUANTILE_ALIGNMENT" in s for s in errors_str):
        hints.append(
            "QUANTILE HOMOGENEITY VIOLATION: An arithmetic operator (add/subtract) is combining a uniform "
            "quantile rank [0, 1] with an unranked continuous product or variable. Both operands must "
            "be in the same metric space (both ranked or both unranked) before they are combined."
        )
    if any("INCOMPATIBLE_UNIT" in s or "UNIT" in s.upper() for s in errors_str):
        hints.append(
            "DIMENSIONAL UNIT MISMATCH: Operands have incompatible financial units. "
            "Do not add or subtract per-share metrics with aggregate balance sheet totals. "
            "Normalize both terms into dimensionless ratios or scale to the same basis."
        )
    return hints


def _settings_policy_requirements() -> PolicyRequirements:
    """Policy thresholds from active settings for call sites without an explicit policy."""
    return PolicyRequirements.resolve(None, load_settings())


class _RefinementLoop(_LineageAnchor):
    """Shared LLM-refinement pipeline: candidate context, client, request, validate/repair/compile."""

    def __init__(self, owner: "AlphaModeler") -> None:
        self.owner = owner
        self.compiler: ExpressionCompiler
        self.target_candidate: AlphaCandidate | dict[str, Any]
        self.hypothesis: ResearchHypothesis | dict[str, Any] | None = None
        self.excluded_expressions: Sequence[str] | None = None
        self.excluded_field_names: Sequence[str] | set[str] | None = None
        self.negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = (
            None
        )
        self.limit = 6
        self.temperature = 0.7
        self.max_repair_attempts = 2
        self.sys_prompt = ""
        self.user_prompt = ""
        self.item: Any = None
        self.funnel: Counter[str] = Counter()
        self.first_invalid_error = ""
        self.first_off_lineage = ""

    def _preflight_item(self) -> bool | None:
        """Strictly validate the refined expression before any repair."""
        self.raw_expr = str(self.item.expression).strip()
        if not self.raw_expr:
            return False

        # [GUARD:PURE_LLM] Preserve 100% LLM formula sovereignty (ADR-176, ADR-212).
        # Do NOT mechanically mutate AST; validate and use SyntaxRepairTask if needed.
        self.is_strict_valid, self.strict_errors = (
            self.preflight_validator.validate_expression(self.raw_expr)
        )
        self.val = self.compiler.validate(self.raw_expr)
        if not self.is_strict_valid:
            self.val.valid = False
            for self.err in self.strict_errors:
                if self.err not in self.val.errors:
                    self.val.errors.append(self.err)

        return None

    def _repair_expression(self) -> None:
        """Ask the syntax-repair task to fix an invalid expression."""
        self.is_unrepairable_constant_or_add = any(
            "numeric literal is outside the safe bound" in str(e)
            or "ADDITIVE_ACCUMULATION_TRAP" in str(e)
            for e in self.val.errors
        )
        self.attempts = 0
        while (
            not self.val.valid
            and not self.is_unrepairable_constant_or_add
            and self.attempts < self.max_repair_attempts
            and self.client is not None
        ):
            self.attempts += 1
            self.hints = _build_syntax_repair_hints(self.raw_expr, self.val)

            try:
                self.repair_task = SyntaxRepairTask()
                self.repair_input = SyntaxRepairInput(
                    broken_expression=self.raw_expr,
                    syntax_error_message="; ".join(self.val.errors),
                    repair_hints=self.hints or [],
                    allowed_operators=sorted(self.compiler.catalog.operator_map.keys()),
                    operator_signatures=operator_reference(
                        self.compiler.catalog,
                        sorted(
                            set(re.findall(r"\b([a-z_][a-z0-9_]*)\s*\(", self.raw_expr))
                        ),
                    ),
                )
                self.repaired_resp = self.repair_task.execute(
                    self.llm,
                    self.repair_input,
                    temperature=0.2,
                )
                if not self.repaired_resp.expression:
                    break
                self.raw_expr = str(self.repaired_resp.expression).strip()

                self.is_strict_valid, self.strict_errors = (
                    self.preflight_validator.validate_expression(self.raw_expr)
                )
                self.val = self.compiler.validate(self.raw_expr)
                if not self.is_strict_valid:
                    self.val.valid = False
                    for self.err in self.strict_errors:
                        if self.err not in self.val.errors:
                            self.val.errors.append(self.err)
            except Exception as exc:
                if _is_timeout_error(exc):
                    raise
                break

    def _reject_invalid_or_duplicate(self) -> bool | None:
        """Drop invalid, excluded or already-seen expressions."""
        # [GUARD:FAIL_CLOSED] Do not mechanically patch denominators if LLM repair failed (ADR-212)
        if not self.val.valid:
            return False

        self.norm_expr = self.val.normalized_expression
        if (
            self.norm_expr in self.excluded_set
            or self.norm_expr in self.seen_normalized
            or self.raw_expr in self.excluded_set
        ):
            return False

        return None

    def _withheld_fields_used(self) -> list[str]:
        """[GUARD:WITHHELD_FIELDS] Excluded hypothesis fields the proposal still uses.

        The pre-simulation gate blocks such a child anyway (run50: three blocked batches with
        a misleading intent-coverage error), so it is dropped here, where the cause is known.
        """
        # Only the hypothesis exclusions: the gate does not block quarantined or culprit
        # fields, and filtering those cut acceptance from ~95% to 43% (run51).
        excluded = {str(f).lower() for f in (self.excluded_field_names or [])}
        used = {str(f).lower() for f in self.val.referenced_fields}
        return sorted(used & excluded)

    def _compile_refined(self) -> None:
        """Compile the accepted expression into a refined candidate."""
        self.seen_normalized.add(self.norm_expr)
        self.compiled_cand = self.compiler.compile(
            candidate_id=_safe_candidate_id(
                base_id=self.cand_id,
                action="refine",
                extra=self.norm_expr,
            ),
            expression=self.norm_expr,
            lineage=[*self.cand_lineage, self.cand_id, "llm_refinement"],
            hypothesis_id=(
                self.cand_hyp_id
                or (
                    getattr(self.hypothesis, "hypothesis_id", "hyp-1")
                    if self.hypothesis
                    else "hyp-1"
                )
            ),
            version=self.cand_version + 1,
        )
        if self.cand_intents:
            self.compiled_cand = self.compiled_cand.model_copy(
                update={
                    "field_intents": list(
                        dict.fromkeys(
                            (self.compiled_cand.field_intents or []) + self.cand_intents
                        )
                    )
                }
            )

    def _refine_item(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self.funnel["proposed"] += 1
        early = self._preflight_item()
        if early is not None:
            self.funnel["invalid"] += 1
            return early
        was_valid = self.val.valid
        self._repair_expression()
        if not was_valid and self.val.valid:
            self.funnel["repaired"] += 1
        early = self._reject_invalid_or_duplicate()
        if early is not None:
            if self.val.valid:
                self.funnel["duplicate"] += 1
            else:
                self.funnel["invalid"] += 1
                if not self.first_invalid_error and self.val.errors:
                    self.first_invalid_error = str(self.val.errors[0])[:160]
            return early
        withheld = self._withheld_fields_used()
        if withheld:
            self.funnel["invalid"] += 1
            if not self.first_invalid_error:
                self.first_invalid_error = f"uses withheld field {withheld[0]}"
            return False
        early = self._lacks_lineage_anchor()
        if early is not None:
            self.funnel["off_lineage"] += 1
            if not self.first_off_lineage:
                self.first_off_lineage = self._off_lineage_detail()
            return early
        self._compile_refined()
        self.refined_candidates.append(self.compiled_cand)
        self.funnel["accepted"] += 1
        if len(self.refined_candidates) >= self.limit:
            return True
        return False

    def _resolve_candidate_context(self) -> None:
        """Resolve the target candidate identity and the excluded expressions."""
        self.cand_id = (
            self.target_candidate.candidate_id
            if isinstance(self.target_candidate, AlphaCandidate)
            else str(self.target_candidate.get("candidate_id", "cand-unknown"))
        )
        self.cand_expr = (
            self.target_candidate.expression
            if isinstance(self.target_candidate, AlphaCandidate)
            else str(self.target_candidate.get("expression", ""))
        )
        self.cand_lineage = list(
            getattr(self.target_candidate, "lineage", [])
            if isinstance(self.target_candidate, AlphaCandidate)
            else self.target_candidate.get("lineage", [])
        )
        self.cand_hyp_id = (
            self.target_candidate.hypothesis_id
            if isinstance(self.target_candidate, AlphaCandidate)
            else self.target_candidate.get("hypothesis_id")
        )
        self.cand_version = (
            getattr(self.target_candidate, "version", 1)
            if isinstance(self.target_candidate, AlphaCandidate)
            else int(self.target_candidate.get("version", 1))
        )
        self.cand_intents = list(
            getattr(self.target_candidate, "field_intents", [])
            if isinstance(self.target_candidate, AlphaCandidate)
            else self.target_candidate.get("field_intents", [])
        )

        self.excluded_set: set[str] = set()
        if self.excluded_expressions:
            self.excluded_set.update(
                e.strip() for e in self.excluded_expressions if e and e.strip()
            )
        if self.cand_expr:
            self.excluded_set.add(self.cand_expr.strip())
            self.v_parent = self.compiler.validate(self.cand_expr)
            if self.v_parent.valid:
                self.excluded_set.add(self.v_parent.normalized_expression)

        if self.negative_memory_prior_variants:
            for self.pv in self.negative_memory_prior_variants:
                self.expr_str = (
                    self.pv.get("expression")
                    if isinstance(self.pv, dict)
                    else str(self.pv)
                )
                if self.expr_str and self.expr_str.strip():
                    self.excluded_set.add(self.expr_str.strip())

    def _resolve_client(self) -> list[AlphaCandidate] | None:
        """Resolve the LLM client; refine nothing when none is available."""
        self.client = self.owner.client
        if (
            self.client is None
            and getattr(self.owner, "generator", None) is not None
            and hasattr(self.owner.generator, "client")
        ):
            self.client = getattr(self.owner.generator, "client")

        if self.client is None:
            return []
        self.llm = self.client
        return None

    def _request_refinements(self) -> list[AlphaCandidate] | None:
        """Ask the LLM for refined candidates; none on timeout or bad shape."""
        try:
            self.response = self.llm.complete_json(
                system=self.sys_prompt,
                user=self.user_prompt,
                response_model=AlphaRefinementResponse,
                temperature=self.temperature,
                name="llm:AlphaRefinementResponse",
            )
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            return []

        if not isinstance(self.response, AlphaRefinementResponse):
            return []
        return None

    def _refine_candidates(self) -> list[AlphaCandidate]:
        """Validate, repair and compile every LLM-refined candidate up to the limit."""
        self.refined_candidates: list[AlphaCandidate] = []
        self.seen_normalized: set[str] = set()
        self.preflight_validator = StrictAstPreflightValidator(self.compiler.catalog)
        self.funnel = Counter()
        self.first_invalid_error = ""
        self.first_off_lineage = ""
        for self.item in self.response.refined_candidates:
            if self._refine_item():
                break
        logging.getLogger(PROGRESS_LOGGER_NAME).info(
            "Refinement funnel: %d proposed, %d accepted, %d repaired, %d invalid, "
            "%d duplicate, %d off-lineage%s%s",
            self.funnel["proposed"],
            self.funnel["accepted"],
            self.funnel["repaired"],
            self.funnel["invalid"],
            self.funnel["duplicate"],
            self.funnel["off_lineage"],
            f"; first invalid: {self.first_invalid_error}"
            if self.first_invalid_error
            else "",
            f"; first off-lineage: {self.first_off_lineage}"
            if self.first_off_lineage
            else "",
        )
        return self.refined_candidates
