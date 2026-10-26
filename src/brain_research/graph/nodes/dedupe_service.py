"""Candidate deduplication service for the dedupe graph node.

Deduplication scopes:
1. Within-run dedupe:
   - Process-local ``seen`` set for fast intra-process lookup.
   - Completed ``experiments`` in the current run state.
   - Typed ``AuditEvent`` records (``CANDIDATE_UNIQUE`` or ``CANDIDATE_DUPLICATE``)
     in ``current.audit_events`` (persisted across graph restarts/rebuilds).
2. Cross-run research dedupe:
   - External ``duplicate_check`` callback inspecting the persistent repository / memory.
3. Submission idempotency:
   - Managed downstream at preflight/submission stage via ``submission_request``
     and DB submission idempotency keys.
"""

from __future__ import annotations

import inspect
from typing import Any

from brain_research.application.context_compiler import bound_excluded_expressions
from brain_research.application.pipeline_feasibility_check import semantic_signature
from brain_research.config import load_settings
from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import (
    AlphaCandidate,
    ExperimentDecision,
    ExperimentType,
)
from brain_research.domain.models_core import AuditEvent, CandidateStatus
from brain_research.domain.models_research import PipelineV2Mode
from brain_research.graph.nodes.common import (
    DuplicateCheck,
    PersistCallback,
    _with_event,
    logger,
)
from brain_research.graph.state import GraphStateModel, pipeline_mode_for_run
from brain_research.persistence.simulation_cache import compute_settings_hash

# Sampling temperature raised after consecutive duplicate batches.
_TEMPERATURE_SCALE = (0.60, 0.75, 0.85, 0.95)
_BASE_TEMPERATURE = 0.60


class CandidateDeduper:
    """Decides whether the candidate(s) of one graph state are duplicates."""

    def __init__(
        self,
        current: GraphStateModel,
        *,
        duplicate_check: DuplicateCheck | None,
        persist: PersistCallback | None,
        seen: set[tuple[str, str]],
    ) -> None:
        self.current = current
        self.duplicate_check = duplicate_check
        self.persist = persist
        self.seen = seen

    def run(self) -> dict[str, Any]:
        """Dedupe the active batch, or the single active candidate."""
        current = self.current
        has_active_batch = bool(current.candidate_batch) and (
            current.candidate is not None
            and any(
                c.candidate_id == current.candidate.candidate_id
                for c in current.candidate_batch
            )
        )
        if has_active_batch:
            return self.dedupe_batch()
        return self.dedupe_single()

    def _is_in_audit(self, fp: str) -> bool:
        for e in self.current.audit_events:
            ev_type = (
                e.event_type
                if isinstance(e, AuditEvent)
                else (e.get("event_type") if isinstance(e, dict) else None)
            )
            if ev_type in ("CANDIDATE_UNIQUE", "CANDIDATE_DUPLICATE"):
                payload = (
                    e.payload
                    if isinstance(e, AuditEvent)
                    else (e.get("payload") if isinstance(e, dict) else None)
                )
                if isinstance(payload, dict) and payload.get("fingerprint") == fp:
                    return True
        return False

    def _check_external_duplicate(self, cand: AlphaCandidate) -> bool:
        if self.duplicate_check is None:
            return False
        try:
            sig = inspect.signature(self.duplicate_check)
            params = list(sig.parameters.values())
            has_varargs = any(
                p.kind == inspect.Parameter.VAR_POSITIONAL for p in params
            )
            pos_params = [
                p
                for p in params
                if p.kind
                in (
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                )
            ]
            kw: dict[str, Any] = {}
            if "exclude_candidate_id" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params
            ):
                kw["exclude_candidate_id"] = cand.candidate_id
            if has_varargs or len(pos_params) >= 3:
                return self.duplicate_check(
                    self.current.run_id, cand.fingerprint, cand.expression, **kw
                )
            return self.duplicate_check(self.current.run_id, cand.fingerprint, **kw)
        except ValueError, TypeError:
            try:
                return self.duplicate_check(
                    self.current.run_id,
                    cand.fingerprint,
                    cand.expression,
                    exclude_candidate_id=cand.candidate_id,
                )
            except TypeError:
                try:
                    return self.duplicate_check(
                        self.current.run_id, cand.fingerprint, cand.expression
                    )
                except TypeError:
                    return self.duplicate_check(self.current.run_id, cand.fingerprint)

    def _semantic_duplicate(self, cand: AlphaCandidate) -> bool:
        """Detect AST/field/operator duplicates before external simulation."""
        if self.current.hypothesis_card is None:
            return False
        mode = pipeline_mode_for_run(self.current.run_id, self.current.pipeline_v2_mode)
        if mode is PipelineV2Mode.SHADOW:
            return False
        signature = cand.semantic_signature or semantic_signature(
            cand.expression,
            card=self.current.hypothesis_card,
            catalog=resolve_active_catalog(self.current.catalog),
            settings=self.current.simulation_settings,
        )
        for experiment in self.current.experiments:
            prior_signature = experiment.semantic_signature
            if not prior_signature:
                prior_signature = semantic_signature(
                    experiment.expression,
                    card=self.current.hypothesis_card,
                    catalog=resolve_active_catalog(self.current.catalog),
                    settings=self.current.simulation_settings,
                )
            if signature == prior_signature:
                return True
        return False

    def _is_settings_mutation(self, cand: AlphaCandidate) -> bool:
        if getattr(cand, "is_settings_mutation", False):
            return True
        cand_id = getattr(cand, "candidate_id", "") or ""
        if "smut" in cand_id or "settings_mutation" in cand_id:
            return True
        lineage = getattr(cand, "lineage", []) or []
        if any(
            isinstance(x, str) and ("smut" in x or "settings_mutation" in x)
            for x in lineage
        ):
            return True
        set_hash = compute_settings_hash(self.current.simulation_settings)
        parent_fp = (
            getattr(self.current.parent_candidate, "fingerprint", None)
            if self.current.parent_candidate is not None
            else None
        )
        if parent_fp is None and isinstance(self.current.parent_candidate, dict):
            parent_fp = self.current.parent_candidate.get("fingerprint")
        if parent_fp is not None and cand.fingerprint == parent_fp:
            parent_settings = (
                getattr(self.current.parent_candidate, "simulation_settings", None)
                if self.current.parent_candidate is not None
                else None
            )
            if parent_settings is None and isinstance(
                self.current.parent_candidate, dict
            ):
                parent_settings = self.current.parent_candidate.get(
                    "simulation_settings"
                )
            if parent_settings and compute_settings_hash(parent_settings) != set_hash:
                return True
        for exp in self.current.experiments:
            if exp.candidate.fingerprint == cand.fingerprint:
                exp_settings = getattr(exp, "simulation_settings", None) or (
                    exp.simulation.settings
                    if hasattr(exp, "simulation") and exp.simulation
                    else None
                )
                if exp_settings and compute_settings_hash(exp_settings) != set_hash:
                    return True
        return False

    def _get_effective_fingerprint(self, cand: AlphaCandidate) -> str:
        if self._is_settings_mutation(cand):
            set_hash = compute_settings_hash(self.current.simulation_settings)
            return f"{cand.fingerprint}:{set_hash}"
        return cand.fingerprint

    def _get_submitted_alphas_pool(self) -> list[Any]:
        mem = self.current.research_memory
        if hasattr(mem, "submitted_alphas") and mem.submitted_alphas:
            return list(mem.submitted_alphas)
        if isinstance(mem, dict) and mem.get("submitted_alphas"):
            return list(mem["submitted_alphas"])
        if hasattr(mem, "submitted_alpha_exprs") and mem.submitted_alpha_exprs:
            return list(mem.submitted_alpha_exprs)
        if isinstance(mem, dict) and mem.get("submitted_alpha_exprs"):
            return list(mem["submitted_alpha_exprs"])
        return []

    def _check_submitted_decorrelation(
        self,
        cand: AlphaCandidate,
    ) -> tuple[bool, str | None, float]:
        """Check in-memory field decorrelation against submitted OS alphas (ADR-215)."""
        submitted_pool = self._get_submitted_alphas_pool()
        if not submitted_pool or not cand.expression:
            return True, None, 0.0

        try:
            from brain_research.domain.ast_evaluator import (
                extract_field_nodes,
                parse_ast,
            )

            tree = parse_ast(cand.expression)
            cand_fields = [
                f.name
                for f in extract_field_nodes(tree)
                if f.name and f.name.lower() not in GROUP_FIELDS
            ]
        except Exception:
            return True, None, 0.0

        if not cand_fields:
            return True, None, 0.0

        from brain_research.domain.decorrelation import (
            check_in_memory_decorrelation,
        )

        max_jaccard = load_settings().presim_max_jaccard_overlap
        if self.current.evaluation_policy:
            pol_jaccard = getattr(
                self.current.evaluation_policy, "max_self_correlation", None
            )
            if isinstance(pol_jaccard, (int, float)):
                max_jaccard = float(pol_jaccard)

        decorr = check_in_memory_decorrelation(
            cand_fields, submitted_pool, max_allowed_jaccard=max_jaccard
        )
        if not decorr.passed:
            return False, decorr.correlated_alpha_id, decorr.max_jaccard_similarity
        return True, None, decorr.max_jaccard_similarity

    def _is_duplicate(self, cand: AlphaCandidate) -> bool:
        if self.current.research_decision in {
            ExperimentDecision.ROBUSTNESS_TEST,
            ExperimentDecision.ROBUSTNESS_TEST.value,
        } or (
            self.current.experiment_plan
            and self.current.experiment_plan.experiment_type
            in {
                ExperimentType.ROBUSTNESS_TEST,
                ExperimentType.PARAMETER_TUNING,
                ExperimentType.PARAMETER_OPTIMIZATION,
                ExperimentType.DECAY_TEST,
                ExperimentType.SMOOTHING,
            }
        ):
            return False

        is_smut = self._is_settings_mutation(cand)
        eff_fp = self._get_effective_fingerprint(cand)
        key = (self.current.run_id, eff_fp)
        if key in self.seen:
            return True

        set_hash = compute_settings_hash(self.current.simulation_settings)
        for exp in self.current.experiments:
            if exp.candidate.fingerprint == cand.fingerprint:
                if is_smut:
                    exp_settings = getattr(exp, "simulation_settings", None) or (
                        exp.simulation.settings
                        if hasattr(exp, "simulation") and exp.simulation
                        else None
                    )
                    exp_set_hash = compute_settings_hash(exp_settings)
                    if exp_set_hash == set_hash:
                        return True
                else:
                    return True

        if is_smut:
            return self._is_in_audit(eff_fp)

        if (
            self._is_in_audit(eff_fp)
            or self._semantic_duplicate(cand)
            or self._check_external_duplicate(cand)
        ):
            return True

        # [GUARD:PRE_SIM_DECORRELATION_GATE] Reject candidate if field usage duplicates submitted OS alpha
        is_decorr, corr_id, sim_val = self._check_submitted_decorrelation(cand)
        if not is_decorr:
            logger.info(
                "Pre-simulation decorrelation rejected candidate %s: Jaccard=%.2f exceeds the pre-simulation overlap limit with submitted alpha %s",
                cand.candidate_id,
                sim_val,
                corr_id,
            )
            return True

        return False

    def _traced_duplicate_check(
        self,
        cand: AlphaCandidate,
        *,
        duplicate_in_batch: bool = False,
    ) -> bool:
        return duplicate_in_batch or self._is_duplicate(cand)

    def dedupe_batch(self) -> dict[str, Any]:
        unique_batch: list[AlphaCandidate] = []
        duplicate_fps: list[str] = []
        batch_fps: set[str] = set()
        for cand in self.current.candidate_batch:
            if self._traced_duplicate_check(
                cand,
                duplicate_in_batch=cand.fingerprint in batch_fps,
            ):
                duplicate_fps.append(cand.fingerprint)
            else:
                batch_fps.add(cand.fingerprint)
                unique_batch.append(cand)

        if not unique_batch:
            new_excluded = list(self.current.excluded_expressions)
            for cand in self.current.candidate_batch:
                if cand.expression and cand.expression not in new_excluded:
                    new_excluded.append(cand.expression)
            if (
                self.current.candidate
                and self.current.candidate.expression
                and self.current.candidate.expression not in new_excluded
            ):
                new_excluded.append(self.current.candidate.expression)
            new_excluded = bound_excluded_expressions(
                new_excluded,
                limit=50,
                hypothesis_id=self.current.current_hypothesis.hypothesis_id
                if self.current.current_hypothesis
                else None,
                experiments=self.current.experiments,
            )
            new_failures = self.current.dedup_consecutive_failures + 1
            dyn_temp = _TEMPERATURE_SCALE[
                min(new_failures, len(_TEMPERATURE_SCALE) - 1)
            ]

            output = _with_event(
                self.current,
                "dedupe",
                "CANDIDATE_DUPLICATE",
                fingerprints=duplicate_fps,
            )
            output["candidate"] = (
                self.current.candidate.model_copy(
                    update={"status": CandidateStatus.DUPLICATE}
                ).model_dump(mode="json")
                if self.current.candidate
                else None
            )
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            output["consecutive_duplicates"] = self.current.consecutive_duplicates + 1
            output["excluded_expressions"] = new_excluded
            output["dedup_consecutive_failures"] = new_failures
            output["dynamic_temperature"] = dyn_temp
            return dict(output)

        self.seen.add(
            (self.current.run_id, self._get_effective_fingerprint(unique_batch[0]))
        )
        if self.persist is not None:
            for cand in unique_batch:
                cand_valid = cand.model_copy(
                    update={"status": CandidateStatus.STATIC_VALID}
                )
                p_state = self.current.to_state()
                p_state["candidate"] = cand_valid.model_dump(mode="json")
                p_state["evaluation"] = None
                p_state["simulation"] = None
                try:
                    self.persist(GraphStateModel.from_state(p_state))
                except Exception:
                    logger.debug("Suppressed exception in node()", exc_info=True)
                    pass
        output = _with_event(
            self.current,
            "dedupe",
            "CANDIDATE_UNIQUE",
            fingerprint=unique_batch[0].fingerprint,
            unique_count=len(unique_batch),
            duplicate_count=len(duplicate_fps),
        )
        output["candidate"] = unique_batch[0].model_dump(mode="json")
        output["candidate_id"] = unique_batch[0].candidate_id
        output["candidate_batch"] = [c.model_dump(mode="json") for c in unique_batch]
        output["candidate_queue"] = [
            c.model_dump(mode="json") for c in unique_batch[1:]
        ]
        output["next_candidate_queued"] = False
        output["consecutive_duplicates"] = 0
        output["dedup_consecutive_failures"] = 0
        output["dynamic_temperature"] = _BASE_TEMPERATURE
        return dict(output)

    def dedupe_single(self) -> dict[str, Any]:
        if self.current.candidate is None:
            output = _with_event(
                self.current,
                "dedupe",
                "DEDUPE_SKIPPED_NO_CANDIDATE",
            )
            output["candidate"] = None
            output["candidate_batch"] = []
            output["next_candidate_queued"] = False
            return dict(output)

        active_candidate = self.current.candidate
        key = (self.current.run_id, self._get_effective_fingerprint(active_candidate))
        duplicate = self._traced_duplicate_check(active_candidate)
        if duplicate:
            new_excluded = list(self.current.excluded_expressions)
            if (
                active_candidate.expression
                and active_candidate.expression not in new_excluded
            ):
                new_excluded.append(active_candidate.expression)
            new_excluded = bound_excluded_expressions(
                new_excluded,
                limit=50,
                hypothesis_id=self.current.current_hypothesis.hypothesis_id
                if self.current.current_hypothesis
                else None,
                experiments=self.current.experiments,
            )
            new_failures = self.current.dedup_consecutive_failures + 1
            dyn_temp = _TEMPERATURE_SCALE[
                min(new_failures, len(_TEMPERATURE_SCALE) - 1)
            ]

            output = _with_event(
                self.current,
                "dedupe",
                "CANDIDATE_DUPLICATE",
                fingerprint=active_candidate.fingerprint,
            )
            output["candidate"] = active_candidate.model_copy(
                update={"status": CandidateStatus.DUPLICATE}
            ).model_dump(mode="json")
            output["candidate_batch"] = []
            output["next_candidate_queued"] = False
            output["consecutive_duplicates"] = self.current.consecutive_duplicates + 1
            output["excluded_expressions"] = new_excluded
            output["dedup_consecutive_failures"] = new_failures
            output["dynamic_temperature"] = dyn_temp
            return dict(output)
        self.seen.add(key)
        cand_valid = active_candidate.model_copy(
            update={"status": CandidateStatus.STATIC_VALID}
        )
        if self.persist is not None:
            p_state = self.current.to_state()
            p_state["candidate"] = cand_valid.model_dump(mode="json")
            try:
                self.persist(GraphStateModel.from_state(p_state))
            except Exception:
                logger.debug("Suppressed exception in node()", exc_info=True)
                pass
        output = _with_event(
            self.current,
            "dedupe",
            "CANDIDATE_UNIQUE",
            fingerprint=active_candidate.fingerprint,
        )
        output["candidate"] = cand_valid.model_dump(mode="json")
        output["candidate_batch"] = []
        output["next_candidate_queued"] = False
        output["consecutive_duplicates"] = 0
        output["dedup_consecutive_failures"] = 0
        output["dynamic_temperature"] = _BASE_TEMPERATURE
        return dict(output)
