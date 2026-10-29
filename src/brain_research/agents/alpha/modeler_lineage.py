"""Lineage anchor for LLM refinements: a child must stay on its parent's data."""

from __future__ import annotations

from typing import Any

from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.field_roles import GROUP_FIELDS


class _LineageAnchor:
    """Mixin for the refinement loop; reads the loop's parent/child validation state."""

    compiler: ExpressionCompiler
    cand_expr: str
    cand_intents: list[str]
    val: Any
    parent_fields: set[str]
    group_fields: Any
    parent_feature_fields: set[str]
    child_feature_fields: set[str]
    required_parent_fields: set[str]
    has_feature_overlap: bool
    has_intent_overlap: bool

    def _lacks_lineage_anchor(self) -> bool | None:
        """Reject children sharing no core field or intent with the parent."""
        # Soft Lineage Anchor: Grouping fields (subindustry, industry, sector),
        # decay operators, and risk-conditioning fields can be freely substituted or added,
        # but refined candidate must preserve at least one core feature/signal field from parent
        # or match parent's declared field_intents.
        self.parent_fields = set(
            self.compiler.validate(self.cand_expr).referenced_fields
        )
        self.group_fields = GROUP_FIELDS
        self.parent_feature_fields = {
            f.lower()
            for f in self.parent_fields
            if f.lower() not in self.group_fields and not f.lower().startswith("pv13_")
        }
        self.child_feature_fields = {
            f.lower()
            for f in self.val.referenced_fields
            if f.lower() not in self.group_fields and not f.lower().startswith("pv13_")
        }
        # [GUARD:LINEAGE_ANCHOR] Parent fields the prompt withheld (excluded, quarantined or
        # blamed) cannot be required, and a child anchors on the parent's datasets rather than
        # on exact field names (run34/run35: 62% of proposals dropped as off-lineage).
        self.required_parent_fields = (
            self.parent_feature_fields - self._withheld_fields()
        )
        if not self.required_parent_fields:
            return None
        if self.child_feature_fields:
            self.has_feature_overlap = bool(
                self.required_parent_fields & self.child_feature_fields
            ) or bool(
                self._datasets(self.required_parent_fields)
                & self._datasets(self.child_feature_fields)
            )
            self.has_intent_overlap = bool(
                self.cand_intents
                and any(
                    str(intent).lower() in self.child_feature_fields
                    for intent in self.cand_intents
                )
            )
            if not self.has_feature_overlap and not self.has_intent_overlap:
                return False
        return None

    def _withheld_fields(self) -> set[str]:
        """Fields the refinement prompt kept away from the model."""
        return {
            str(f).lower()
            for source in (
                getattr(self, "excluded_field_names", None),
                getattr(self, "quarantined_fields", None),
                getattr(self, "diagnostic_culprits", None),
            )
            for f in (source or [])
        }

    def _datasets(self, fields: set[str]) -> set[str]:
        """Catalog dataset ids of ``fields`` (fields without one contribute nothing)."""
        field_map = self.compiler.catalog.field_map
        return {
            str(field_map[f].dataset_id)
            for f in fields
            if f in field_map and field_map[f].dataset_id
        }

    def _off_lineage_detail(self) -> str:
        """Parent vs child feature fields, and whether the parent's were kept out of the prompt."""
        excluded = self._withheld_fields()
        parent = sorted(self.parent_feature_fields)
        child = sorted(self.child_feature_fields)
        return (
            f"parent [{', '.join(parent[:4])}] child [{', '.join(child[:4])}] "
            f"parent fields excluded: {'yes' if excluded & set(parent) else 'no'}"
        )
