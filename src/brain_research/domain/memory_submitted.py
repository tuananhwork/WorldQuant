"""Memory submitted: _SubmittedAlphaHydration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import ResearchFinding

if TYPE_CHECKING:
    from brain_research.domain.memory import ResearchMemory

logger = logging.getLogger(__name__)


class _SubmittedAlphaHydration:
    """Method-object form of `ResearchMemory.hydrate_from_submitted_alphas`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ResearchMemory") -> None:
        self.owner = owner

    def run(self, alphas: list[Any]) -> int:
        self.alphas = alphas
        self.hydrated_count = 0
        for self.item in self.alphas:
            if self._hydrate_item():
                break

        self.owner.updated_at = utc_now()
        return self.hydrated_count

    def _read_alpha(self) -> bool | None:
        """Read the expression, id and headline metrics from a dict or object."""
        self.expr = getattr(self.item, "expression", None) or (
            self.item.get("expression") if isinstance(self.item, dict) else None
        )
        self.aid = (
            getattr(self.item, "alpha_id", None)
            or getattr(self.item, "external_id", None)
            or (self.item.get("alpha_id") if isinstance(self.item, dict) else None)
        )
        if not self.expr:
            return False
        self.expr_text: str = self.expr

        self.sh = getattr(self.item, "sharpe", None) or (
            self.item.get("sharpe") if isinstance(self.item, dict) else None
        )
        self.fit = getattr(self.item, "fitness", None) or (
            self.item.get("fitness") if isinstance(self.item, dict) else None
        )
        self.owner_corr = getattr(self.item, "self_correlation", None) or (
            self.item.get("self_correlation") if isinstance(self.item, dict) else None
        )
        return None

    def _record_self_correlation(self) -> None:
        """Resolve the fingerprint and record the alpha's correlation once."""
        self.fp = getattr(self.item, "candidate_fingerprint", None) or (
            self.item.get("candidate_fingerprint")
            if isinstance(self.item, dict)
            else None
        )
        if not self.fp:
            try:
                from brain_research.domain.alpha import (
                    ExpressionCompiler,
                    default_catalog,
                )

                self.compiler = ExpressionCompiler(default_catalog())
                self.val = self.compiler.validate(self.expr_text)
                self.norm = (
                    self.val.normalized_expression if self.val.valid else self.expr_text
                )
                self.fp = self.compiler.fingerprint(
                    expression=self.norm,
                    catalog_version=self.compiler.catalog.catalog_version,
                )
            except Exception:
                self.fp = None

        self.already_recorded = False
        for self.rec in self.owner.known_correlations:
            if (
                self.rec.get("fingerprint")
                and self.fp
                and self.rec.get("fingerprint") == self.fp
            ) or self.rec.get("expression") == self.expr_text:
                self.already_recorded = True
                self.rec["max_correlation"] = 1.0
                if self.aid and not self.rec.get("correlated_alpha_id"):
                    self.rec["correlated_alpha_id"] = self.aid
                if self.owner_corr is not None:
                    try:
                        self.rec["portfolio_self_correlation"] = float(self.owner_corr)
                    except ValueError, TypeError:
                        pass
                break

        if not self.already_recorded:
            self.owner.record_actual_correlation(
                expression=self.expr_text,
                max_correlation=1.0,
                correlated_alpha_id=self.aid or "WQB_OS_Alpha",
                fingerprint=self.fp,
            )
            if self.owner_corr is not None and self.owner.known_correlations:
                try:
                    self.owner.known_correlations[-1]["portfolio_self_correlation"] = (
                        float(self.owner_corr)
                    )
                except ValueError, TypeError:
                    pass

    def _record_submitted_alpha(self) -> None:
        """Record the submitted expression, its fields and the alpha entry."""
        self.fields: list[str] = []
        if self.expr_text:
            try:
                from brain_research.domain.ast_evaluator import (
                    extract_field_nodes,
                    parse_ast,
                )

                self.tree = parse_ast(self.expr_text)
                self.fields = [
                    f.name
                    for f in extract_field_nodes(self.tree)
                    if f.name and f.name.lower() not in GROUP_FIELDS
                ]
            except Exception:
                logger.debug(
                    "Suppressed exception in hydrate_from_submitted_alphas()",
                    exc_info=True,
                )
                pass

        self.owner.submitted_alphas.append(
            {
                "alpha_id": str(self.aid or "unknown"),
                "expression": self.expr_text,
                "fields": self.fields,
                "sharpe": self.sh,
                "fitness": self.fit,
            }
        )

    def _record_finding(self) -> None:
        """Add the out-of-sample alpha finding when it is new."""
        self.finding_id = f"os-alpha-finding-{self.aid or self.hydrated_count}"
        if not any(f.finding_id == self.finding_id for f in self.owner.findings):
            self.conclusion = (
                f"OS stage active alpha {self.aid or ''}: Sharpe={self.sh or 'N/A'}, Fitness={self.fit or 'N/A'}. "
                f"Portfolio saturated benchmark; avoid syntax duplication and explore orthogonal variants."
            )
            self.owner.findings.append(
                ResearchFinding(
                    finding_id=self.finding_id,
                    hypothesis_id=f"hyp-os-{self.aid or self.hydrated_count}",
                    hypothesis_statement=f"Alpha {self.aid or ''} demonstrated out-of-sample persistence",
                    conclusion=self.conclusion,
                    confidence=0.95,
                    evidence_summary=f"WQB Live Verified OS stage alpha: {self.aid} (Sharpe={self.sh}, Fitness={self.fit})",
                    tags=["os_alpha", "portfolio_benchmark"],
                    created_at=utc_now(),
                )
            )

    def _hydrate_item(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        early = self._read_alpha()
        if early is not None:
            return early

        # Record into known_correlations so generator avoids near-identical structures
        self._record_self_correlation()

        # Record into submitted_alpha_exprs and submitted_alphas for archival and decorrelation reference.
        # NOTE: Submitted alphas are strictly isolated from promising_alphas to prevent
        # AST crossover recombination from inheriting saturated portfolio signals.
        if self.expr_text not in self.owner.submitted_alpha_exprs:
            self.owner.submitted_alpha_exprs.append(self.expr_text)

        # [GUARD:DECORRELATION_FIELD_CACHE] Extract and cache candidate fields for fast in-memory Jaccard pre-check
        self._record_submitted_alpha()

        # Create an actionable research finding for few-shot guidance
        self._record_finding()
        self.hydrated_count += 1
        return False
