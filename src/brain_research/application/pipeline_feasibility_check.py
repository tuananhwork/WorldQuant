"""Pipeline feasibility check: ExpressionGateResult, _operator_authoritative, semantic_signature, _FeasibilityCheck."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

from pydantic import Field

from brain_research.application.ast_validator import check_normalize_arity
from brain_research.application.ast_validator_group import (
    check_group_logical_operators,
    check_group_operator_unit_and_arity,
)
from brain_research.application.pipeline_cards import (
    CardParityResult,
    validate_card_parity,
)
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.application.pipeline_intent_phases import (
    _field_authoritative,
    _norm,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogOperator
from brain_research.domain.ast.ast_metric_space import check_add_accumulation
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpressionCoverage,
    ExpressionCoverageStatus,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchHypothesis,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.domain.transformations import has_unconstrained_divide

if TYPE_CHECKING:
    from brain_research.application.pipeline_feasibility import (
        ExpressionFeasibilityGate,
    )

logger = logging.getLogger(__name__)


class ExpressionGateResult(StrictModel):
    """Ordered pre-simulation gate result."""

    passed: bool
    simulation_allowed: bool
    status: ExpressionCoverageStatus
    blocking_gate: str | None = None
    reasons: list[str] = Field(default_factory=list)
    coverage: ExpressionCoverage
    card_parity: CardParityResult | None = None
    semantic_signature: str = ""
    shadow_only: bool = False


def _operator_authoritative(operator: CatalogOperator) -> bool:
    return bool(
        operator.name
        and operator.min_args <= operator.max_args
        and (operator.signature or operator.definition)
        and str(operator.category or "").strip()
        and str(operator.metadata_status or "authoritative").lower()
        not in {"unknown", ""}
    )


def semantic_signature(
    expression: str,
    *,
    card: CanonicalHypothesisCard | None = None,
    catalog: BrainCatalog | None = None,
    settings: dict[str, Any] | None = None,
) -> str:
    """Create a stable exact/semantic dedupe identity."""

    active_catalog = catalog or default_catalog()
    validation = ExpressionCompiler(active_catalog).validate(expression)
    normalized = (
        validation.normalized_expression
        if validation.valid
        else " ".join(expression.split())
    )
    if validation.valid:
        try:
            from brain_research.domain.portfolio_vectors import ASTDistanceCalculator

            canonical_norm = ASTDistanceCalculator._parse_and_canonicalize(
                normalized, abstract_constants=False
            )
            if canonical_norm and canonical_norm != normalized:
                canon_val = ExpressionCompiler(active_catalog).validate(canonical_norm)
                if canon_val.valid:
                    validation = canon_val
                    normalized = canon_val.normalized_expression
                else:
                    normalized = canonical_norm
            else:
                normalized = canonical_norm
        except Exception:
            logger.warning(
                "Canonical expression validation failed; using raw normalization",
                exc_info=True,
            )
    fields = []
    for name in validation.referenced_fields:
        field = active_catalog.field_map.get(name)
        fields.append(
            _norm(field.field_role or field.category or name) if field else _norm(name)
        )
    operators = sorted(_norm(value) for value in validation.referenced_operators)
    payload = {
        "canonical_ast": normalized,
        "field_families": sorted(fields),
        "operator_families": operators,
        "hypothesis_id": card.hypothesis_id if card else None,
        "card_hash": card.card_hash if card else None,
        "settings": settings or {},
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class _FeasibilityCheck:
    """Method-object form of `ExpressionFeasibilityGate.check`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ExpressionFeasibilityGate") -> None:
        self.owner = owner

    def _check_card_parity(self) -> None:
        """Validate card parity and seed the reason list."""
        self.parity = validate_card_parity(
            self.card,
            structured_hypothesis=self.structured_hypothesis,
            packet=self.packet,
        )
        self.intent_map = self.field_intent_map or FieldIntentMapper(
            self.owner.catalog, mode=self.owner.mode
        ).map(self.card)
        self.validation = self.owner.compiler.validate(self.expression)
        self.used_fields = list(self.validation.referenced_fields)
        self.reasons: list[str] = []
        self.blocking_gate: str | None = None
        if not self.parity.passed:
            self.blocking_gate = "CARD_PARITY"
            self.reasons.extend(
                ["CARD_PARITY:" + reason for reason in self.parity.reasons]
            )

    def _check_intent_map(self) -> None:
        """Validate transferability and the field-intent map status."""
        self.is_transferable = self.card.transferability_status in {
            TransferabilityStatus.DIRECT,
            TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION,
        }
        if not self.is_transferable:
            if self.intent_map is not None and (
                self.intent_map.status is IntentMapStatus.SUPPORTED
                or (
                    self.intent_map.status is IntentMapStatus.PARTIAL
                    and bool(self.intent_map.covered_intents)
                )
            ):
                self.is_transferable = True
                self.reasons.append("SOURCE_TRANSFERABILITY:CATALOG_JUSTIFIED")
            else:
                if self.owner.mode in {"canary", "enforced"}:
                    self.blocking_gate = self.blocking_gate or "SOURCE_TRANSFERABILITY"
                self.reasons.append(
                    f"SOURCE_TRANSFERABILITY:{self.card.transferability_status.value}"
                )
        if (
            self.intent_map.card_hash != self.card.card_hash
            or self.intent_map.hypothesis_id != self.card.hypothesis_id
        ):
            self.blocking_gate = self.blocking_gate or "CARD_PARITY"
            self.reasons.append("FIELD_INTENT_MAP_CARD_MISMATCH")
        if self.intent_map.status is IntentMapStatus.UNSUPPORTED:
            if self.owner.mode in {"canary", "enforced"}:
                self.blocking_gate = self.blocking_gate or "REQUIRED_INTENT_COVERAGE"
            self.reasons.extend(
                [
                    f"UNSUPPORTED_INTENT:{value}"
                    for value in self.intent_map.missing_intents
                ]
            )
        elif self.intent_map.status is IntentMapStatus.PARTIAL:
            self.reasons.extend(
                [
                    f"PARTIAL_INTENT_MAPPED:{value}"
                    for value in self.intent_map.covered_intents
                ]
            )
            self.reasons.extend(
                [
                    f"UNSUPPORTED_INTENT_INFO:{value}"
                    for value in self.intent_map.missing_intents
                ]
            )
        if self.intent_map.status is IntentMapStatus.UNSUPPORTED_METADATA:
            self.blocking_gate = self.blocking_gate or "CATALOG_METADATA_UNKNOWN"
            self.reasons.extend(self.intent_map.reasons)

    def _collect_target_keywords(self) -> None:
        """Collect authoritative bindings and the target keyword set."""
        self.binding_by_field = {
            field_name: binding
            for binding in self.intent_map.bindings
            for field_name in binding.selected_fields
        }
        self.authoritative_bound_fields = {
            field_name
            for binding in self.intent_map.bindings
            if (
                self.intent_map.status is IntentMapStatus.SUPPORTED
                and binding.intent in self.intent_map.required_intents
                and binding.mapping_kind is not MappingKind.UNSUPPORTED
                and binding.metadata_authoritative
            )
            for field_name in binding.selected_fields
        }

        self.target_kws: set[str] = set()
        if self.card is not None:
            for self.attr in ("required_intents", "allowed_proxy_intents"):
                self.target_kws.update(
                    re.sub(r"[^a-z0-9]+", "_", str(kw).lower()).strip("_")
                    for kw in (getattr(self.card, self.attr, []) or [])
                    if str(kw).strip()
                    and str(kw).lower()
                    not in (
                        "fundamental",
                        "price_volume",
                        "technical",
                        "analyst",
                        "usa",
                        "top3000",
                    )
                )
        if self.structured_hypothesis is not None:
            self.struct_kws = (
                self.structured_hypothesis.target_field_keywords
                if hasattr(self.structured_hypothesis, "target_field_keywords")
                else (
                    self.structured_hypothesis.get("target_field_keywords", [])
                    if isinstance(self.structured_hypothesis, dict)
                    else []
                )
            )
            self.target_kws.update(
                re.sub(r"[^a-z0-9]+", "_", str(kw).lower()).strip("_")
                for kw in (self.struct_kws or [])
                if str(kw).strip()
                and str(kw).lower()
                not in (
                    "fundamental",
                    "price_volume",
                    "technical",
                    "analyst",
                    "usa",
                    "top3000",
                )
            )

    def _check_keyword_alignment(self) -> None:
        """Require overlap between used fields and target keywords."""
        self.standard_market_fields = {
            "returns",
            "volume",
            "close",
            "open",
            "high",
            "low",
            "cap",
            "adv20",
            "adv60",
            "sharesout",
            "market",
            "vwap",
            "turnover",
        }
        self.alignment_fields = [
            field
            for field in self.used_fields
            if field not in self.authoritative_bound_fields
            and field.lower() not in self.standard_market_fields
        ]
        if self.alignment_fields and self.target_kws:
            self.used_kw_tokens = {
                token
                for f in self.alignment_fields
                for token in re.split(r"[^a-z0-9]+", f.lower())
                if len(token) > 2
            }
            # [INVARIANT:SEMANTIC_ALIGNMENT] Tokenize target keywords to match atomic concept stems
            self.semantic_stopwords = {
                "score",
                "ratio",
                "rate",
                "index",
                "total",
                "mean",
                "value",
                "level",
                "days",
                "rank",
                "diff",
                "delta",
            }
            self.target_kw_tokens = {
                token
                for kw in self.target_kws
                for token in re.split(r"[^a-z0-9]+", str(kw).lower())
                if len(token) > 2
                and token not in self.standard_market_fields
                and token not in self.semantic_stopwords
            }
            self.overlap = self.target_kws.intersection(
                self.used_kw_tokens
            ) or self.target_kw_tokens.intersection(self.used_kw_tokens)
            self.has_token_substring = any(
                any(token in f.lower() for token in self.target_kw_tokens)
                for f in self.alignment_fields
            )
            self.has_kw_substring = any(
                any(kw in f.lower() for kw in self.target_kws)
                for f in self.alignment_fields
            )
            if (
                not self.overlap
                and not self.has_token_substring
                and not self.has_kw_substring
            ):
                self.reasons.append(
                    "INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis"
                )

    def _check_unsupported_fields(self) -> None:
        """Flag fields the catalog does not support."""
        self.group_fields = {
            field.name
            for field in self.owner.catalog.fields
            if str(field.data_type or "").lower() in {"group", "classification"}
            or _norm(field.unit) == "group"
        }
        self.unsupported_fields = [
            field
            for field in self.used_fields
            if field not in self.group_fields
            and (
                field not in self.binding_by_field
                or (
                    not self.binding_by_field[field].metadata_authoritative
                    and self.owner.mode in {"canary", "enforced"}
                )
            )
            and not (
                self.owner.catalog
                and (f_obj := self.owner.catalog.field_map.get(field))
                and _field_authoritative(f_obj)
            )
        ]
        if self.unsupported_fields:
            self.blocking_gate = self.blocking_gate or (
                "CATALOG_METADATA_UNKNOWN"
                if self.owner.mode in {"canary", "enforced"}
                else "FIELD_COVERAGE"
            )
            self.reasons.extend(
                [f"UNSUPPORTED_FIELD:{value}" for value in self.unsupported_fields]
            )

    def _check_required_intents(self) -> None:
        """Check that required intents are covered by the expression."""
        self.covered_intents = [
            binding.intent
            for binding in self.intent_map.bindings
            if (
                set(binding.selected_fields) & set(self.used_fields)
                or any(
                    self.owner._is_field_matching_intent(f, binding.intent)
                    for f in self.used_fields
                )
            )
            and binding.mapping_kind is not MappingKind.UNSUPPORTED
        ]
        # ADR-153: Only require coverage for intents that are supported by catalog bindings.
        # When an intent has mapping_kind == UNSUPPORTED (no catalog field), it must not block expression coverage.
        self.supported_required_intents = [
            binding.intent
            for binding in self.intent_map.bindings
            if binding.intent in self.intent_map.required_intents
            and binding.mapping_kind is not MappingKind.UNSUPPORTED
            and bool(binding.selected_fields)
        ]
        self.unsupported_required_intents = [
            binding.intent
            for binding in self.intent_map.bindings
            if binding.intent in self.intent_map.required_intents
            and binding.mapping_kind is MappingKind.UNSUPPORTED
        ]
        self.total_required_count = len(self.intent_map.required_intents)
        self.unsupported_majority = (
            self.total_required_count >= 2
            and len(self.supported_required_intents) >= 1
            and len(self.unsupported_required_intents)
            > len(self.supported_required_intents)
        )
        self.intents_to_check = (
            self.supported_required_intents
            if self.supported_required_intents
            else self.intent_map.required_intents
        )
        self.missing_intents = [
            value
            for value in self.intents_to_check
            if value not in self.covered_intents
        ]
        if self.missing_intents:
            if self.unsupported_majority and not self.unsupported_fields:
                self.reasons.append(
                    f"REQUIRED_INTENT_COVERAGE_RELAXED_UNSUPPORTED_MAJORITY:"
                    f"{len(self.unsupported_required_intents)}/{self.total_required_count}_unsupported"
                )
                if self.covered_intents:
                    self.reasons.extend(
                        [
                            f"PARTIAL_INTENT_COVERED:{value}"
                            for value in self.covered_intents
                        ]
                    )
                else:
                    self.reasons.append(
                        "EXPRESSION_MISSING_INTENTS:" + ",".join(self.missing_intents)
                    )
            else:
                self.blocking_gate = self.blocking_gate or "REQUIRED_INTENT_COVERAGE"
                if not self.covered_intents:
                    self.reasons.append("EXPRESSION_MISSING_ALL_INTENTS")
                else:
                    self.reasons.append(
                        "EXPRESSION_MISSING_INTENTS:" + ",".join(self.missing_intents)
                    )
                    self.reasons.extend(
                        [
                            f"PARTIAL_INTENT_COVERED:{value}"
                            for value in self.covered_intents
                        ]
                    )

    def _check_expression_contracts(self) -> None:
        """Apply structural AST and operator contracts."""
        if has_unconstrained_divide(self.expression):
            self.blocking_gate = self.blocking_gate or "UNCONSTRAINED_DIVIDE"
            self.reasons.append(
                "UNCONSTRAINED_DIVIDE: division operation requires denominator protection"
            )
        self.has_add_trap, self.add_err = check_add_accumulation(self.expression)
        if self.has_add_trap and self.add_err:
            self.blocking_gate = self.blocking_gate or "ADDITIVE_ACCUMULATION_TRAP"
            self.reasons.append(self.add_err)
        self.has_grp_err, self.grp_err = check_group_logical_operators(
            self.expression, self.owner.catalog
        )
        if self.has_grp_err and self.grp_err:
            self.blocking_gate = self.blocking_gate or "SEMANTIC_LOGICAL_GROUP_MISMATCH"
            self.reasons.append(self.grp_err)
        self.has_norm_err, self.norm_err = check_normalize_arity(self.expression)
        if self.has_norm_err and self.norm_err:
            self.blocking_gate = self.blocking_gate or "OPERATOR_OR_AST_CONTRACT"
            self.reasons.append(self.norm_err)
        self.has_grp_unit_err, self.grp_unit_err = check_group_operator_unit_and_arity(
            self.expression, self.owner.catalog
        )
        if self.has_grp_unit_err and self.grp_unit_err:
            self.blocking_gate = self.blocking_gate or (
                "OPERATOR_OR_AST_CONTRACT"
                if "OPERATOR_ARITY" in self.grp_unit_err
                else "SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH"
            )
            self.reasons.append(self.grp_unit_err)
        if not self.validation.valid:
            self.blocking_gate = self.blocking_gate or "OPERATOR_OR_AST_CONTRACT"
            self.reasons.extend(self.validation.errors)

    def _check_operator_authority(self) -> None:
        """Flag operators lacking authoritative catalog metadata."""
        for self.operator_name in self.validation.referenced_operators:
            self.operator = self.owner.catalog.operator_map.get(self.operator_name)
            if self.operator is None:
                continue
            if not _operator_authoritative(self.operator) and self.owner.mode in {
                "canary",
                "enforced",
            }:
                self.blocking_gate = self.blocking_gate or "CATALOG_METADATA_UNKNOWN"
                self.reasons.append(
                    f"CATALOG_METADATA_UNKNOWN:operator:{self.operator_name}"
                )

    def _check_semantic_duplicate(self) -> None:
        """Flag semantic duplicates of prior experiments."""
        self.signature = semantic_signature(
            self.expression,
            card=self.card,
            catalog=self.owner.catalog,
            settings=self.settings,
        )
        self.prior_sigs: set[str] = set(
            str(value) for value in (self.prior_fingerprints or [])
        )
        for self.prior in self.prior_experiments or []:
            self.raw = (
                self.prior.model_dump(mode="json")
                if isinstance(self.prior, StrictModel)
                else dict(self.prior)
            )
            self.candidate = self.raw.get("candidate") or {}
            self.prior_sigs.add(
                str(
                    self.raw.get("semantic_signature")
                    or self.candidate.get("semantic_signature")
                    or ""
                )
            )
            self.prior_expression = self.candidate.get("expression") or self.raw.get(
                "expression"
            )
            if self.prior_expression:
                self.prior_sigs.add(
                    semantic_signature(
                        str(self.prior_expression),
                        card=self.card,
                        catalog=self.owner.catalog,
                        settings=self.settings,
                    )
                )
        if self.signature in self.prior_sigs or (
            self.validation.valid
            and self.validation.normalized_expression in set(self.prior_sigs)
        ):
            self.blocking_gate = self.blocking_gate or "DUPLICATE"
            self.reasons.append("SEMANTIC_DUPLICATE")

    def _resolve_coverage_status(self) -> None:
        """Resolve the final coverage status."""
        self.status = ExpressionCoverageStatus.SUPPORTED
        if not self.validation.valid:
            self.status = ExpressionCoverageStatus.INVALID
        elif (
            self.unsupported_fields
            or self.intent_map.status is IntentMapStatus.UNSUPPORTED_METADATA
        ):
            self.status = ExpressionCoverageStatus.UNSUPPORTED_METADATA
        elif (
            self.missing_intents
            or self.intent_map.status is not IntentMapStatus.SUPPORTED
        ):
            self.status = ExpressionCoverageStatus.PARTIAL
        if "DUPLICATE" == self.blocking_gate:
            self.status = ExpressionCoverageStatus.DUPLICATE

    def run(
        self,
        card: CanonicalHypothesisCard,
        expression: str,
        *,
        field_intent_map: FieldIntentMap | None = None,
        structured_hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        prior_experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        prior_fingerprints: Iterable[str] | None = None,
        settings: dict[str, Any] | None = None,
        external_simulation: bool = False,
    ) -> ExpressionGateResult:
        self.card = card
        self.expression = expression
        self.field_intent_map = field_intent_map
        self.structured_hypothesis = structured_hypothesis
        self.packet = packet
        self.prior_experiments = prior_experiments
        self.prior_fingerprints = prior_fingerprints
        self.settings = settings
        self.external_simulation = external_simulation
        self._check_card_parity()
        self._check_intent_map()

        self._collect_target_keywords()
        # Authoritative intent bindings already establish the semantic link even
        # when the catalog field name shares no lexical tokens with the intent.
        # Keep the lexical check strict for any referenced fields outside that
        # binding contract.
        self._check_keyword_alignment()
        self._check_unsupported_fields()
        self._check_required_intents()
        self._check_expression_contracts()
        self._check_operator_authority()
        self._check_semantic_duplicate()
        self._resolve_coverage_status()
        self.coverage = ExpressionCoverage(
            expression=self.expression,
            used_fields=self.used_fields,
            covered_intents=list(dict.fromkeys(self.covered_intents)),
            missing_intents=list(dict.fromkeys(self.missing_intents)),
            unsupported_fields=list(dict.fromkeys(self.unsupported_fields)),
            status=self.status,
            reasons=list(dict.fromkeys(self.reasons)),
            semantic_signature=self.signature,
        )
        self.blocked = self.blocking_gate is not None
        self.shadow_only = self.owner.mode == "shadow" and self.blocked
        # A simulation settings payload is supplied at the external dispatch
        # boundary.  Shadow remains useful for fixture/observability callers
        # that omit that boundary context, but it must not authorize a live
        # request when the semantic contract is blocked.
        self.external_context = self.external_simulation or self.settings is not None
        return ExpressionGateResult(
            passed=not self.blocked,
            simulation_allowed=(not self.blocked)
            or (self.shadow_only and not self.external_context),
            status=self.status,
            blocking_gate=self.blocking_gate,
            reasons=list(dict.fromkeys(self.reasons)),
            coverage=self.coverage,
            card_parity=self.parity,
            semantic_signature=self.signature,
            shadow_only=self.shadow_only,
        )
