"""Hypothesis nodes continuation: _HypothesisStageContinuation."""

from __future__ import annotations

import hashlib

from brain_research.application.context_compiler_compression import (
    truncate_at_sentence_boundary,
)
from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
    sanitize_english_context,
)
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import HypothesisFormulation, ResearchHypothesisBatch
from brain_research.domain.models_research import HypothesisStatus, ResearchHypothesis
from brain_research.graph.nodes.common import (
    logger,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _clean_boundary_truncate,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _build_hypothesis_from_formulation,
    _catalog_backed_intents,
    _fallback_intents_for_packet,
    _fallback_packet_claim,
    _reconcile_formulation_intents,
    _sanitize_fallback_hypothesis_statement,
)
from brain_research.graph.nodes.hypothesis_nodes_queue_intake import (
    _HypothesisStageQueueIntake,
)
from brain_research.graph.nodes.hypothesis_nodes_support import (
    _ensure_horizon_change_reason,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisBatchTask,
    HypothesisInput,
)


class _HypothesisStageContinuation(_HypothesisStageQueueIntake):
    def _formulate_continuation(self) -> None:
        """Continue the active hypothesis or formulate one from the packet."""
        if self.current.current_hypothesis is not None:
            self._continue_active_hypothesis()
        else:
            self._request_continuation_formulation()

            # Novel LLM hypothesis formulations are prioritized to preserve creative research exploration
            self._adopt_continuation_formulation()
            self.current_packet = self.updated_packet
            self.current = self.current.model_copy(
                update={"research_packet": self.updated_packet}
            )

    def _continue_active_hypothesis(self) -> None:
        """Keep the active hypothesis, refreshing allocation and target scope."""
        assert self.current.current_hypothesis is not None
        self.hyp = self.current.current_hypothesis
        if self.allocation_contract:
            self.hyp = _align_hypothesis_to_allocation(
                self.hyp,
                catalog=self.current.catalog,
                allocation=self.allocation_contract,
            )
        self.target_cats = list(
            getattr(self.hyp, "target_categories", [])
            or getattr(self.current_packet, "target_categories", [])
            or []
        )
        self.target_kws = list(
            getattr(self.hyp, "target_field_keywords", [])
            or getattr(self.current_packet, "target_field_keywords", [])
            or []
        )
        self.target_descs = list(
            getattr(self.hyp, "target_data_descriptions", [])
            or getattr(self.current_packet, "target_data_descriptions", [])
            or []
        )
        if not self.target_descs:
            if getattr(self.hyp, "mechanism", None):
                self.target_descs = [str(self.hyp.mechanism)[:256]]
            elif getattr(self.hyp, "statement", None):
                self.target_descs = [str(self.hyp.statement)[:256]]
        if (
            (not getattr(self.hyp, "target_categories", None) and self.target_cats)
            or (
                not getattr(self.hyp, "target_field_keywords", None) and self.target_kws
            )
            or (
                not getattr(self.hyp, "target_data_descriptions", None)
                and self.target_descs
            )
        ):
            self.hyp = self.hyp.model_copy(
                update={
                    "target_categories": self.target_cats,
                    "target_field_keywords": self.target_kws,
                    "target_data_descriptions": self.target_descs,
                }
            )
        self.updated_packet = self.current_packet.model_copy(
            update={
                "hypothesis": self.hyp.statement[:8192],
                "mechanism": self.hyp.mechanism,
                "expected_direction": self.hyp.expected_direction,
                "horizon": self.hyp.horizon,
                "conditioning": list(self.hyp.conditioning)[:64],
                "falsification_criteria": list(self.hyp.falsification_criteria),
                "target_categories": self.target_cats[:16],
                "target_field_keywords": self.target_kws[:32],
                "target_data_descriptions": self.target_descs[:16],
            }
        )
        self.current_packet = self.updated_packet
        self.current = self.current.model_copy(
            update={"research_packet": self.updated_packet}
        )

    def _request_continuation_formulation(self) -> None:
        """Ask the LLM to formulate a hypothesis from the research packet."""
        self.formulation: HypothesisFormulation | None = None
        self.can_call_llm = (
            self.client is not None
            and hasattr(self.client, "complete_json")
            and self.current_packet.has_falsifiable_contract
        )
        if self.can_call_llm and self.client is not None:
            self._build_continuation_prompts()
            self._call_continuation_llm()

        if self.formulation is not None:
            try:
                self.formulation = _ensure_horizon_change_reason(
                    self.formulation, self.current_packet
                )
                self.formulation = normalize_hypothesis_formulation(
                    self.formulation,
                    build_evidence_dossier(self.current_packet),
                    target_universe=self.prompt_target_univ,
                )
                self.formulation = _reconcile_formulation_intents(
                    self.formulation, self.current.catalog
                )
            except ValueError as exc:
                logger.warning("LLM hypothesis proposal rejected: %s", exc)
                self.formulation = None

    def _build_pivot_context(self) -> None:
        """Summarise the previous hypothesis and the catalog-backed intents."""
        self.prev_hyp = self.current.current_hypothesis
        if self.prev_hyp is None and self.current.hypotheses:
            self.prev_hyp = self.current.hypotheses[-1]

        self.prev_statement = (
            self.prev_hyp.statement
            if self.prev_hyp
            else (self.current_packet.hypothesis or "N/A")
        )
        self.prev_mechanism = (
            (self.prev_hyp.mechanism or getattr(self.prev_hyp, "rationale", "") or "")
            if self.prev_hyp
            else (self.current_packet.mechanism or "N/A")
        ) or "N/A"
        self.prev_criteria_list: list[str] = []
        if self.prev_hyp and self.prev_hyp.falsification_criteria:
            for c in self.prev_hyp.falsification_criteria:
                self.prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
        elif self.current_packet.falsification_criteria:
            for c in self.current_packet.falsification_criteria:
                self.prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
        self.prev_criteria_str = (
            ", ".join(self.prev_criteria_list)
            if self.prev_criteria_list
            else (
                "No prior falsification criteria available; active policy thresholds are "
                f"min_sharpe={self.evaluation_policy.min_sharpe}, "
                f"max_turnover={self.evaluation_policy.max_turnover}."
            )
        )
        self.all_available_catalog_intents = _catalog_backed_intents(
            self.current.catalog,
            list(FieldIntentMapper._approved_proxy_names.keys())
            + [
                "returns",
                "volume",
                "adv20",
                "vwap",
                "close",
                "ebitda",
                "net_income",
                "sales",
                "equity",
                "assets",
                "working_capital",
                "target_price",
                "eps_estimate_value",
                "sales_estimate_average",
                "sentiment",
            ],
        )
        self.pivot_catalog_intents = _catalog_backed_intents(
            self.current.catalog,
            list(getattr(self.current_packet, "conditioning", []) or [])
            + self.all_available_catalog_intents,
        )

    def _build_pivot_prompts(self) -> None:
        """Assemble the pivot system and user prompts with diagnostic feedback."""
        self.system_prompt = (
            "You are an elite quantitative finance researcher at WorldQuant Brain formulating rigorous, "
            "economically grounded, falsifiable market hypotheses.\n"
            "Your goal is to formulate a testable alpha hypothesis based on academic findings, economic mechanisms, and market anomalies.\n"
            "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
            "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
            "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
            "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.\n"
            f"AVAILABLE PLATFORM DATASET CATEGORIES: {', '.join(self.prompt_catalog_categories)}\n"
            "SUPPORTED ALPHA CAPABILITIES: Analyst Consensus Estimates & Revisions, Point-in-time Corporate Fundamentals, "
            "Intraday/Interday Price-Volume & Range Volatilities, News Sentiment & Event Shocks, Options Implied Volatility & Skew.\n"
            "EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on 13F Institutional Ownership, Insider Buying/Selling, "
            "Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices), or Securities Lending Borrow Fees.\n"
            "Produce a unique, precise hypothesis title, a sharp single-sentence statement detailing the cross-sectional anomaly and alpha mechanism, "
            "an economic rationale, candidate proxy fields, expected direction, holding horizon (in days), "
            "policy-linked falsification criteria using only active policy thresholds (e.g. Sharpe below hurdle, Turnover above policy limit), "
            "relevant dataset categories chosen strictly from the available platform dataset categories list above, "
            "Use conceptual data intents only; field selection must be resolved later through the active catalog.\n"
            f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(self.pivot_catalog_intents) or 'unspecified'}.\n"
            "Every target_intents value must come from this catalog-backed list; provide 2 to 6 target_intents (strictly at most 8); if a requested concept is unavailable, use a broader listed intent and state that proxy assumption.\n"
            "RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above, or express them as combinations of fundamental base balance-sheet or income-statement concepts so field mapping succeeds.\n"
            "Return one JSON object only, with no Markdown and no prose outside JSON, containing a top-level 'hypotheses' key with a list of 2 to 3 distinct hypothesis objects exploring complementary angles: {\"hypotheses\": [{...}, {...}]}. "
            "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, target_field_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.\n"
            "VECTOR RETRIEVAL DIRECTIVE: Provide target_field_descriptions with 3 to 5 precise English descriptions. ATOMIC VARIABLE PRINCIPLE: Each item MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions ('and', 'alongside', 'as well as') into a single compound description item.\n"
            "CRITICAL CONSTRAINT: You must formulate an investment hypothesis that is distinct and orthogonal "
            "to all prior hypotheses in memory, exploring novel economic mechanisms or complementary market dynamics. "
            "You MUST select target_categories ONLY from the available platform dataset categories list above. "
            "Do NOT invent unsupported categories such as MACROECONOMIC or sovereign asset allocation classes. "
            f"UNIVERSE PARITY MANDATE: All hypotheses must target cross-sectional equity alphas strictly for the active universe ({self.prompt_target_univ}). "
            f"Do NOT formulate for or cite alternative universes (such as TOP200, TOP500, or S&P 500 when active universe is {self.prompt_target_univ})."
        )
        self.diag_feedback_lines = []
        if self.current.reflection_directives:
            self.diag_feedback_lines.append(
                f"- Reflection Directives: {', '.join(str(d) for d in self.current.reflection_directives)}"
            )
        if self.current.diagnostic_culprits:
            self.diag_feedback_lines.append(
                f"- Diagnostic Culprits: {', '.join(str(c) for c in self.current.diagnostic_culprits)}"
            )
        if self.current.failure_context:
            self.fc_val = (
                self.current.failure_context.model_dump_json()
                if hasattr(self.current.failure_context, "model_dump_json")
                else str(self.current.failure_context)
            )
            self.diag_feedback_lines.append(f"- Failure Context: {self.fc_val}")
        self._finish_pivot_prompts()

    def _build_fallback_pivot_hypothesis(self) -> None:
        """Build a packet-derived pivot hypothesis, or re-activate the queued one."""
        if self.next_hyp is None:
            self.fallback_claim = _fallback_packet_claim(self.current_packet)
            self.existing_stmts = {
                h.statement.strip().lower()
                for h in self.current.hypotheses
                if getattr(h, "statement", None)
            }
            self.pkt_hyp_clean = (self.current_packet.hypothesis or "").strip().lower()
            if (
                self.current_packet.hypothesis
                and not self.is_pivot
                and self.pkt_hyp_clean not in self.existing_stmts
            ):
                self.sanitized_title = "Research Packet Hypothesis"
                self.sanitized_stmt = self.current_packet.hypothesis
            else:
                self.claim_text = (
                    self.fallback_claim.text
                    if self.fallback_claim
                    else (self.current_packet.hypothesis or "Default hypothesis")
                )
                self.sanitized_title, self.sanitized_stmt = (
                    _sanitize_fallback_hypothesis_statement(self.claim_text)
                )
            self._derive_fallback_pivot_hypothesis()
        else:
            self.hyp_cats = list(
                getattr(self.next_hyp, "target_categories", [])
                or self.target_cats_source
            )
            self.hyp_kws = list(
                getattr(self.next_hyp, "target_field_keywords", [])
                or self.target_kws_source
            )
            self.hyp_descs = list(
                getattr(self.next_hyp, "target_data_descriptions", [])
                or self.target_descs_source
            )
            self.next_hyp = self.next_hyp.model_copy(
                update={
                    "status": (
                        HypothesisStatus.ACTIVE
                        if self.current_packet.has_falsifiable_contract
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    "target_categories": self.hyp_cats,
                    "target_field_keywords": self.hyp_kws,
                    "target_data_descriptions": self.hyp_descs,
                }
            )

    def _adopt_pivot_hypothesis(self) -> None:
        """Adopt the pivot hypothesis into the packet."""
        assert self.next_hyp is not None
        if self.allocation_contract:
            self.next_hyp = _align_hypothesis_to_allocation(
                self.next_hyp,
                catalog=self.current.catalog,
                allocation=self.allocation_contract,
            )
        self.hyp = self.next_hyp
        self.active_target_cats = list(
            getattr(self.hyp, "target_categories", []) or self.target_cats_source
        )
        self.active_target_kws = list(
            getattr(self.hyp, "target_field_keywords", []) or self.target_kws_source
        )
        self.active_target_descs = list(
            getattr(self.hyp, "target_data_descriptions", [])
            or self.target_descs_source
        )
        self.updated_packet = self.current_packet.model_copy(
            update={
                "hypothesis": self.next_hyp.statement[:8192],
                "mechanism": self.next_hyp.mechanism,
                "expected_direction": self.next_hyp.expected_direction,
                "horizon": self.next_hyp.horizon,
                "conditioning": list(self.next_hyp.conditioning)[:64],
                "falsification_criteria": list(self.next_hyp.falsification_criteria),
                "target_categories": self.active_target_cats[:16],
                "target_field_keywords": self.active_target_kws[:32],
                "target_data_descriptions": self.active_target_descs[:16],
                "supporting_claim_ids": list(self.next_hyp.supporting_claim_ids),
                "target_intents": list(self.next_hyp.target_intents)[:8],
            }
        )
        self.current_packet = self.updated_packet
        self.current = self.current.model_copy(
            update={"research_packet": self.updated_packet}
        )

    def _build_continuation_prompts(self) -> None:
        """Assemble the continuation prompts from the dossier, memory and prior hypotheses."""
        self.packet = self.current_packet
        self.anomaly_name = (
            self.packet.hypothesis_payload.anomaly_name
            if self.packet.hypothesis_payload
            and self.packet.hypothesis_payload.anomaly_name
            else (
                self.packet.title
                if self.packet.title
                else truncate_at_sentence_boundary(
                    self.packet.hypothesis, max_chars=256
                )
            )
        )
        self.dossier = build_evidence_dossier(self.packet)
        self.claims_summary = self.dossier.render()
        self.catalog_backed_intents = _catalog_backed_intents(
            self.current.catalog,
            list(self.dossier.data_intents)
            + list(FieldIntentMapper._approved_proxy_names.keys()),
        )

        self.existing_hyp_texts: list[str] = []
        for h in self.current.hypotheses:
            self.stmt = getattr(h, "statement", "") or ""
            if (
                str(self.stmt)
                .strip()
                .lower()
                .startswith("historical experiment hypothesis lineage")
            ):
                continue
            self.txt = f"'{h.title}': {h.statement}" if h.title else h.statement
            if self.txt and self.txt not in self.existing_hyp_texts:
                self.existing_hyp_texts.append(self.txt)

        if self.memory_payload:
            try:
                self.mem = ResearchMemory.from_payload(self.memory_payload)
                for h in getattr(self.mem, "hypotheses", []):
                    self.stmt = getattr(h, "statement", "") or ""
                    if (
                        str(self.stmt)
                        .strip()
                        .lower()
                        .startswith("historical experiment hypothesis lineage")
                    ):
                        continue
                    self.txt = f"'{h.title}': {h.statement}" if h.title else h.statement
                    if self.txt and self.txt not in self.existing_hyp_texts:
                        self.existing_hyp_texts.append(self.txt)
            except Exception:
                logger.debug(
                    "Suppressed exception in _hypothesis_agent()",
                    exc_info=True,
                )
                pass

        self._finish_continuation_prompts()

    def _call_continuation_llm(self) -> None:
        """Call the LLM for a continuation hypothesis batch and enqueue extras."""
        assert self.client is not None
        try:
            self.batch_res = HypothesisBatchTask().execute_with_fallback(
                self.client,
                HypothesisInput(
                    target_universe=self.prompt_target_univ,
                    target_region=self.prompt_target_reg,
                    target_holding_horizon_days=getattr(
                        self.current_packet, "holding_horizon_days", 20
                    )
                    or 20,
                    custom_system_prompt=self.system_prompt,
                    custom_user_prompt=self.user_prompt,
                    is_pivot=False,
                ),
                metadata=self.hypothesis_llm_metadata,
            )
            if (
                isinstance(self.batch_res, ResearchHypothesisBatch)
                and self.batch_res.hypotheses
            ):
                self.formulation = self.batch_res.hypotheses[0]
                for self.extra_f in self.batch_res.hypotheses[1:]:
                    try:
                        self.extra_f = _ensure_horizon_change_reason(
                            self.extra_f, self.current_packet
                        )
                        self.norm_extra = normalize_hypothesis_formulation(
                            self.extra_f,
                            build_evidence_dossier(self.current_packet),
                            target_universe=self.prompt_target_univ,
                        )
                        self.norm_extra = _reconcile_formulation_intents(
                            self.norm_extra, self.current.catalog
                        )
                        self.extra_h, self._ = _build_hypothesis_from_formulation(
                            self.norm_extra,
                            goal_id=self.goal.goal_id,
                            packet=self.current_packet,
                            tags=[
                                "llm_formulated_hypothesis",
                            ],
                            policy=self.current.evaluation_policy
                            or self.current.policy,
                            valid_categories=self.valid_catalog_categories,
                            allow_active=self.current_packet.sufficient_for_promotion,
                        )
                        if (
                            not self.extra_h.supporting_claim_ids
                            and self.current_packet.claims
                        ):
                            self.extra_claim_ids = [
                                c.claim_id for c in self.current_packet.claims
                            ]
                            self.extra_h = self.extra_h.model_copy(
                                update={"supporting_claim_ids": self.extra_claim_ids}
                            )
                        self.extra_hypotheses_to_enqueue.append(
                            self.extra_h.model_dump(mode="json")
                        )
                    except Exception as exc:
                        logger.warning("Failed to enqueue extra formulation: %s", exc)
            elif isinstance(self.batch_res, HypothesisFormulation):
                self.formulation = self.batch_res
        except Exception as exc:
            logger.warning(
                "LLM hypothesis formulation failed; falling back to packet scaffolding: %s",
                exc,
            )
            self.formulation = None

    def _finish_pivot_prompts(self) -> None:
        """Second half of _build_pivot_prompts."""
        if self.current.excluded_field_names:
            self.diag_feedback_lines.append(
                f"- Excluded Fields: {', '.join(str(f) for f in self.current.excluded_field_names)}"
            )
        self.diag_feedback_str = (
            ("\n" + "\n".join(self.diag_feedback_lines))
            if self.diag_feedback_lines
            else ""
        )

        self.claims_context = ""
        if self.current_packet and self.current_packet.claims:
            self.rendered_claims = []
            for self.claim_item in self.current_packet.claims[:5]:
                self.c_id = (
                    getattr(self.claim_item, "claim_id", "")
                    or getattr(self.claim_item, "id", "")
                    or "claim"
                )
                self.c_text = (
                    getattr(self.claim_item, "text", "")
                    or getattr(self.claim_item, "statement", "")
                    or ""
                )
                if self.c_text:
                    self.rendered_claims.append(f"- [{self.c_id}] {self.c_text}")
            if self.rendered_claims:
                self.claims_context = (
                    "ACADEMIC / EXTERNAL RESEARCH CLAIMS:\n"
                    + "\n".join(self.rendered_claims)
                    + "\n\n"
                )
        elif self.current_packet and getattr(self.current_packet, "summary", None):
            self.claims_context = (
                f"RESEARCH SUMMARY: {getattr(self.current_packet, 'summary', '')}\n\n"
            )

        self.user_prompt = (
            f"Target Universe: {self.prompt_target_univ} ({self.prompt_target_reg})\n"
            f"{self.claims_context}"
            f"{self.allocation_context}"
            f"{self.policy_context}\n"
            f"{self.historical_memory_context}"
            f"Available Platform Categories: {', '.join(self.prompt_catalog_categories)}\n\n"
            f"PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
            f"- Statement: {_clean_boundary_truncate(self.prev_statement, 400)}\n"
            f"- Mechanism: {_clean_boundary_truncate(self.prev_mechanism, 400)}\n"
            f"- Falsification Criteria: {self.prev_criteria_str}"
            f"{self.diag_feedback_str}\n\n"
            f"MANDATE: The prior hypothesis was rejected under empirical simulation. "
            f"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism that resolves prior failure modes "
            f"(e.g. higher signal selectivity, lower turnover, or orthogonal datasets across the available platform categories).\n\n"
        )

    def _derive_fallback_pivot_hypothesis(self) -> None:
        """Create a ResearchHypothesis from the packet for the fallback pivot."""
        self.hyp_id = f"hyp-{hashlib.sha256(f'{self.sanitized_stmt}-{len(self.current.hypotheses)}'.encode()).hexdigest()[:12]}"
        self.raw_fallback_intents = list(
            self.current_packet.target_intents or self.current_packet.conditioning
        )
        if not self.raw_fallback_intents:
            self.raw_fallback_intents = list(
                getattr(self.current_packet, "target_field_keywords", []) or []
            )
        self.fallback_intents = _fallback_intents_for_packet(
            self.current.catalog,
            self.raw_fallback_intents,
        )
        self.claim_ids_set = {claim.claim_id for claim in self.current_packet.claims}
        self.fallback_claim_ids = [
            claim_id
            for claim_id in self.current_packet.supporting_claim_ids
            if claim_id in self.claim_ids_set
        ]
        if not self.fallback_claim_ids:
            if self.fallback_claim:
                self.fallback_claim_ids = [self.fallback_claim.claim_id]
            elif self.current_packet.claims:
                self.fallback_claim_ids = [self.current_packet.claims[0].claim_id]
            else:
                self.fallback_claim_ids = list(self.current_packet.supporting_claim_ids)
        self.next_hyp = ResearchHypothesis(
            hypothesis_id=self.hyp_id,
            packet_id=self.current_packet.packet_id,
            goal_id=self.goal.goal_id,
            title=self.sanitized_title,
            statement=self.sanitized_stmt,
            status=(
                HypothesisStatus.ACTIVE
                if self.current_packet.has_falsifiable_contract
                else HypothesisStatus.EXPLORATION_ONLY
            ),
            lineage_id=self.hyp_id,
            context_snapshot_hash=self.hypothesis_context_hash,
            mechanism=self.current_packet.mechanism,
            expected_direction=self.current_packet.expected_direction,
            horizon=self.current_packet.horizon,
            conditioning=list(self.current_packet.conditioning),
            falsification_criteria=list(self.current_packet.falsification_criteria),
            provenance_refs=list(self.current_packet.provenance_refs),
            target_categories=self.target_cats_source,
            target_field_keywords=self.target_kws_source,
            target_data_descriptions=self.target_descs_source,
            supporting_claim_ids=self.fallback_claim_ids,
            target_intents=self.fallback_intents[:8],
            tags=["pivoted_hypothesis"],
        )

    def _finish_continuation_prompts(self) -> None:
        """Second half of _build_continuation_prompts."""
        self.prior_hyp_context = ""
        if self.existing_hyp_texts:
            self.hyp_list_str = "\n".join(
                [
                    f"- {_clean_boundary_truncate(h, 400)}"
                    for h in self.existing_hyp_texts[-10:]
                ]
            )
            self.prior_hyp_context = f"\nPrior / Existing Hypotheses (DO NOT REPEAT THESE MECHANISMS):\n{self.hyp_list_str}\n"

        self.system_prompt = (
            "You are a quantitative research hypothesis planner. Return one JSON object only; never use Markdown. "
            "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
            "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
            "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
            "Multi-Horizon Signal Dynamics: When evaluating fundamental corporate disclosures, assess whether the economic anomaly operates as a structural multi-day factor or requires complementary liquidity or factor-conditioning to enhance timing. Ensure each factor dimension maintains an independent economic rationale without forcing unnatural factor coupling. "
            "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon. "
            "Use only the Evidence Dossier supplied by the user. Separate sourced evidence from assumptions. "
            f"UNIVERSE PARITY MANDATE: The hypothesis must target cross-sectional equities strictly in {self.prompt_target_univ} ({self.prompt_target_reg}). "
            f"Do NOT formulate for or cite alternative universes (such as TOP200, TOP500, or S&P 500 when targeting {self.prompt_target_univ}). "
            f"Available dataset categories: {', '.join(self.prompt_catalog_categories)}. "
            "GROUNDED CATALOG MANDATE: Ground your hypothesis strictly in the verified data entities provided in user context; do not hallucinate external non-catalog data sources. "
            "Do not use pure macro series as single-stock features. "
            "Return a JSON object containing a top-level 'hypotheses' key with a list of 2 to 3 distinct hypothesis objects exploring complementary angles: {\"hypotheses\": [{...}, {...}]}. "
            "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, "
            "target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, "
            "target_categories, assumptions. "
            "expected_direction must be exactly positive, negative, or null. "
            "Use conceptual data intents only; field selection must be resolved later through the active catalog. "
            "Every target_intents value must come from the catalog-backed list supplied in user context; provide 2 to 6 target_intents (strictly at most 8); if a requested concept is unavailable, use a broader listed intent and state that proxy assumption. "
            "ATOMIC VARIABLE PRINCIPLE: In target_data_descriptions, each item MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions into a single compound description item. "
            "Prefer a distinct and orthogonal mechanism to prior hypotheses."
        )

        self.user_prompt = (
            f"Research Topic / Anomaly: {sanitize_english_context(self.anomaly_name, fallback='UNSPECIFIED_ANOMALY')}\n"
            f"{self.allocation_context}"
            f"{self.historical_memory_context}"
            f"Catalog-backed intent choices: {', '.join(self.catalog_backed_intents) if self.catalog_backed_intents else 'unspecified'}\n\n"
            f"Evidence Dossier (use exact source claim IDs; justify any source-horizon change with horizon_change_reason): {self.claims_summary}\n"
            f"{self.policy_context}\n"
            f"{self.prior_hyp_context}"
            "Preserve the dossier's economic mechanism, cite at least one supporting claim ID, and return JSON only."
        )
