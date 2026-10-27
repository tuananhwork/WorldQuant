"""Static (AST/catalog) validation service for the static_validate graph node."""

from __future__ import annotations

from typing import Any, cast

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.domain.alpha import ExpressionCompiler, resolve_active_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    CandidateStatus,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.run_state import GraphStateModel, bound_errors
from brain_research.graph.nodes.common import _with_event

_TERMINAL_CANDIDATE_STATUSES = {
    CandidateStatus.REJECTED_PREFLIGHT,
    CandidateStatus.REJECTED_EARLY,
    CandidateStatus.DUPLICATE,
    CandidateStatus.BLOCKED,
    CandidateStatus.BLOCKED.value,
}
_FAILED_SIMULATION_STATUSES = {
    ExternalOperationStatus.FAILED,
    ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
    "FAILED",
    "UNKNOWN_EXTERNAL_RESULT",
}


class StaticCandidateValidator:
    """Validates the active candidate (or batch/queue) against the active catalog."""

    def __init__(self, current: GraphStateModel) -> None:
        self.current = current
        catalog = resolve_active_catalog(current.catalog)
        self._compiler = ExpressionCompiler(catalog)
        self._preflight = StrictAstPreflightValidator(catalog)

    def validate_candidate(self, candidate: AlphaCandidate) -> Any:
        is_strict_valid, strict_errors = self._preflight.validate_expression(
            candidate.expression
        )
        validation = self._compiler.validate(candidate.expression)
        if not is_strict_valid:
            validation.valid = False
            for err in strict_errors:
                if err not in validation.errors:
                    validation.errors.append(err)
        return validation

    def _blocked_candidate(self) -> dict[str, Any] | None:
        candidate = self.current.candidate
        if candidate is None:
            return None
        return candidate.model_copy(
            update={"status": CandidateStatus.BLOCKED}
        ).model_dump(mode="json")

    def _with_reflection(
        self, output: Any, errors: list[str], default_message: str
    ) -> None:
        err_msg = "; ".join(errors) if errors else default_message
        directive = (
            f"AST Validation Failed: {err_msg}. Generate valid FASTEXPR expressions "
            "matching catalog operator signatures."
        )
        directives = list(self.current.reflection_directives or [])
        if directive not in directives:
            directives.append(directive)
        output["reflection_directives"] = directives

    def run(self) -> dict[str, Any]:
        current = self.current
        cand_st = current.candidate.status if current.candidate else None
        sim_st = current.simulation.status if current.simulation else None
        if (
            cand_st in _TERMINAL_CANDIDATE_STATUSES
            or sim_st in _FAILED_SIMULATION_STATUSES
        ) and current.candidate_queue:
            return self.advance_queue()
        has_active_batch = bool(current.candidate_batch) and (
            current.candidate is not None
            and any(
                c.candidate_id == current.candidate.candidate_id
                for c in current.candidate_batch
            )
        )
        if has_active_batch:
            return self.validate_batch()
        return self.validate_single()

    def advance_queue(self) -> dict[str, Any]:
        """Pop the next statically valid candidate after a terminal/failed one."""
        current = self.current
        q_items = list(current.candidate_queue)
        discarded_errors: list[str] = []
        # [GUARD:PASSED_BACKLOG] Already simulated and passed candidates stay queued
        # for persist_memory to restore; they must never be re-simulated here.
        backlog_ids = {
            e.candidate.candidate_id
            for e in current.experiments
            if e.candidate is not None
            and e.evaluation is not None
            and e.evaluation.passed is True
        }
        kept_backlog: list[AlphaCandidate] = []
        while q_items:
            next_cand_raw = q_items.pop(0)
            next_cand_obj = (
                AlphaCandidate.model_validate(next_cand_raw)
                if isinstance(next_cand_raw, dict)
                else next_cand_raw
            )
            if next_cand_obj.candidate_id in backlog_ids:
                kept_backlog.append(next_cand_obj)
                continue
            val = self.validate_candidate(next_cand_obj)
            if val.valid:
                valid_dump = next_cand_obj.model_copy(
                    update={
                        "expression": val.normalized_expression,
                        "status": CandidateStatus.STATIC_VALID,
                    }
                ).model_dump(mode="json")
                output = _with_event(
                    current,
                    "static_validate",
                    "CANDIDATE_POPPED_FROM_QUEUE",
                    previous_candidate_id=current.candidate.candidate_id
                    if current.candidate
                    else None,
                )
                output["status"] = RunStatus.RUNNING.value
                output["errors"] = []
                output["candidate"] = valid_dump
                output["candidate_id"] = next_cand_obj.candidate_id
                output["candidate_queue"] = [
                    *[c.model_dump(mode="json") for c in kept_backlog],
                    *[
                        c if isinstance(c, dict) else c.model_dump(mode="json")
                        for c in q_items
                    ],
                ]
                output["next_candidate_queued"] = bool(q_items)
                output["simulation"] = cast(Any, None)
                output["simulation_batch"] = []
                output["evaluation"] = cast(Any, None)
                return dict(output)
            discarded_errors.extend(val.errors)

        # Queue exhausted without valid candidates
        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_FAILED",
            errors=discarded_errors or ["QUEUE_EXHAUSTED_OF_VALID_CANDIDATES"],
        )
        output["candidate"] = self._blocked_candidate()
        output["candidate_batch"] = []
        output["candidate_queue"] = [c.model_dump(mode="json") for c in kept_backlog]
        output["simulation"] = cast(Any, None)
        output["simulation_batch"] = []
        output["evaluation"] = cast(Any, None)
        output["next_candidate_queued"] = False
        output["static_validation_failed"] = True
        return dict(output)

    def validate_batch(self) -> dict[str, Any]:
        current = self.current
        valid_batch: list[AlphaCandidate] = []
        all_errors: list[str] = []
        for cand in current.candidate_batch:
            val = self.validate_candidate(cand)
            if val.valid:
                valid_batch.append(
                    cand.model_copy(
                        update={
                            "expression": val.normalized_expression,
                            "status": CandidateStatus.STATIC_VALID,
                        }
                    )
                )
            else:
                all_errors.extend(val.errors)

        if not valid_batch:
            output = _with_event(
                current,
                "static_validate",
                "STATIC_VALIDATION_FAILED",
                errors=all_errors,
            )
            output["candidate"] = self._blocked_candidate()
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["errors"] = bound_errors([*current.errors, *all_errors])
            output["next_candidate_queued"] = False
            output["static_validation_failed"] = True
            self._with_reflection(
                output, all_errors, "AST validation failed for candidate batch"
            )
            return dict(output)

        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_PASSED",
            valid_count=len(valid_batch),
            total_count=len(current.candidate_batch),
        )
        output["status"] = RunStatus.RUNNING.value
        output["errors"] = []
        output["candidate"] = valid_batch[0].model_dump(mode="json")
        output["candidate_id"] = valid_batch[0].candidate_id
        output["candidate_batch"] = [c.model_dump(mode="json") for c in valid_batch]
        output["candidate_queue"] = [c.model_dump(mode="json") for c in valid_batch[1:]]
        output["next_candidate_queued"] = bool(valid_batch[1:])
        return dict(output)

    def validate_single(self) -> dict[str, Any]:
        current = self.current
        if current.candidate is None:
            output = _with_event(
                current,
                "static_validate",
                "STATIC_VALIDATION_FAILED",
                reason="MISSING_CANDIDATE",
            )
            output["candidate"] = None
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            output["static_validation_failed"] = True
            return dict(output)

        active_cand = current.candidate
        if active_cand.expression in ("", "PENDING_GENERATION"):
            output = _with_event(
                current,
                "static_validate",
                "STATIC_VALIDATION_SKIPPED_PENDING",
                candidate_id=active_cand.candidate_id,
            )
            output["candidate"] = self._blocked_candidate()
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            output["static_validation_failed"] = True
            return dict(output)

        validation = self.validate_candidate(active_cand)
        if not validation.valid:
            return self._single_invalid(active_cand, validation.errors)
        candidate = active_cand.model_copy(
            update={
                "expression": validation.normalized_expression,
                "status": CandidateStatus.STATIC_VALID,
            }
        )
        output = _with_event(current, "static_validate", "STATIC_VALIDATION_PASSED")
        output["status"] = RunStatus.RUNNING.value
        output["errors"] = []
        output["candidate"] = candidate.model_dump(mode="json")
        output["candidate_batch"] = []
        output["next_candidate_queued"] = False
        return dict(output)

    def _single_invalid(
        self, active_cand: AlphaCandidate, errors: list[str]
    ) -> dict[str, Any]:
        """Handle an invalid active candidate, popping the next valid queued one if any."""
        current = self.current
        queue_errors: list[str] = []
        remaining: list[AlphaCandidate] = []
        if current.candidate_queue:
            # [GUARD:QUEUE_VALIDATION] Validate queued candidates in order; skip
            # pre-evaluated passed backlog (kept in queue), discard invalid ones.
            passed_backlog_ids = {
                e.candidate.candidate_id
                for e in current.experiments
                if e.evaluation is not None and e.evaluation.passed is True
            }
            chosen: AlphaCandidate | None = None
            for queued in current.candidate_queue:
                if chosen is not None or queued.candidate_id in passed_backlog_ids:
                    remaining.append(queued)
                    continue
                queued_val = self.validate_candidate(queued)
                if queued_val.valid:
                    chosen = queued.model_copy(
                        update={
                            "expression": queued_val.normalized_expression,
                            "status": CandidateStatus.STATIC_VALID,
                        }
                    )
                else:
                    queue_errors.extend(queued_val.errors)
            if chosen is not None:
                output = _with_event(
                    current,
                    "static_validate",
                    "STATIC_VALIDATION_FAILED_POPPED_NEXT",
                    invalid_candidate_id=active_cand.candidate_id,
                    errors=errors,
                )
                output["candidate"] = chosen.model_dump(mode="json")
                output["candidate_id"] = chosen.candidate_id
                output["candidate_queue"] = [
                    c.model_dump(mode="json") for c in remaining
                ]
                output["next_candidate_queued"] = bool(remaining)
                return dict(output)

        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_FAILED",
            errors=[*errors, *queue_errors],
        )
        if current.candidate_queue:
            output["candidate_queue"] = [c.model_dump(mode="json") for c in remaining]
        output["candidate"] = self._blocked_candidate()
        output["errors"] = bound_errors([*current.errors, *errors])
        output["next_candidate_queued"] = False
        output["static_validation_failed"] = True
        self._with_reflection(output, errors, "AST validation failed")
        return dict(output)
