"""Pre-Registered Scientific Verdict Engine & Paired Statistical Evaluation.

Implements paired statistical comparison, exact sign-flip & Monte Carlo permutation tests,
paired rank-biserial effect sizes, Hodges-Lehmann estimators, Holm-Bonferroni multiplicity controls,
explicit bidirectional hypothesis testing (Superiority vs Inferiority), and hardened verdict decision logic.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Sequence

from brain_research.benchmark.metrics import (
    ResearchIntelligenceReport,
    bootstrap_ci,
    compute_mean,
    compute_std,
)
from brain_research.benchmark.protocol import BaselineLevel, PreRegisteredProtocol


class ScientificVerdict(str, Enum):
    """Final pre-registered scientific verdict categories."""

    PASS = "PASS"
    PARTIAL_PASS = "PARTIAL_PASS"
    INCONCLUSIVE = "INCONCLUSIVE"
    FAIL = "FAIL"


@dataclass(frozen=True)
class MetricPairedResult:
    """Statistical summary of a paired metric comparison between Search and Baseline strategies."""

    metric_name: str
    hypothesis_family: (
        str  # PRIMARY_CONFIRMATORY | SUPPORTIVE_CONFIRMATORY | EXPLORATORY
    )
    sample_size: int
    censored_count: int
    mean_auto: float | None
    mean_baseline: float | None
    difference_mean: float | None
    difference_ci95: tuple[float, float] | None
    rank_biserial_r: float | None
    paired_cohens_d: float | None
    hodges_lehmann_diff: float | None
    p_value_raw: float | None
    p_value_superiority: float | None = None
    p_value_inferiority: float | None = None
    p_value_adjusted: float | None = None
    permutation_statistic: str = "MEAN_PAIRED_DIFFERENCE"
    permutation_method: str = "EXACT_SIGN_FLIP"
    permutation_count: int = 0
    hypothesis_direction: str = "BIDIRECTIONAL_SUPERIORITY_AND_INFERIORITY"
    statistically_significant: bool = False
    is_superior: bool = False
    is_inferior: bool = False
    is_defined: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Convert paired metric result to dictionary representation."""
        return asdict(self)


@dataclass
class PairedStatisticalComparison:
    """Container for complete paired statistical analysis between Search and Baseline strategies."""

    auto_strategy: str
    baseline_strategy: str
    baseline_level: str
    sample_size: int
    primary_metric_results: dict[str, MetricPairedResult] = field(default_factory=dict)
    supportive_metric_results: dict[str, MetricPairedResult] = field(
        default_factory=dict
    )
    exploratory_metric_results: dict[str, MetricPairedResult] = field(
        default_factory=dict
    )
    protocol_fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "auto_strategy": self.auto_strategy,
            "baseline_strategy": self.baseline_strategy,
            "baseline_level": self.baseline_level,
            "sample_size": self.sample_size,
            "protocol_fingerprint": self.protocol_fingerprint,
            "primary_metrics": {
                k: v.to_dict() for k, v in self.primary_metric_results.items()
            },
            "supportive_metrics": {
                k: v.to_dict() for k, v in self.supportive_metric_results.items()
            },
            "exploratory_metrics": {
                k: v.to_dict() for k, v in self.exploratory_metric_results.items()
            },
        }


def compute_paired_rank_biserial(differences: Sequence[float]) -> float | None:
    """Compute Rank-Biserial correlation coefficient r_rb for paired differences."""
    valid_diffs = [
        d for d in differences if d is not None and not math.isnan(d) and d != 0.0
    ]
    if not valid_diffs:
        return 0.0 if any(d == 0.0 for d in differences if d is not None) else None

    abs_diffs = [(abs(d), 1 if d > 0 else -1) for d in valid_diffs]
    abs_diffs.sort(key=lambda x: x[0])

    n = len(abs_diffs)
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j < n and abs_diffs[j][0] == abs_diffs[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[k] = avg_rank
        i = j

    w_plus = sum(ranks[k] for k in range(n) if abs_diffs[k][1] > 0)
    w_minus = sum(ranks[k] for k in range(n) if abs_diffs[k][1] < 0)

    total_w = w_plus + w_minus
    if total_w == 0.0:
        return 0.0
    return (w_plus - w_minus) / total_w


def compute_hodges_lehmann_estimator(differences: Sequence[float]) -> float | None:
    """Compute Hodges-Lehmann estimator (median of all paired averages) for paired differences."""
    valid_diffs = [d for d in differences if d is not None and not math.isnan(d)]
    n = len(valid_diffs)
    if n == 0:
        return None

    walsh_averages: list[float] = []
    for i in range(n):
        for j in range(i, n):
            walsh_averages.append((valid_diffs[i] + valid_diffs[j]) / 2.0)

    walsh_averages.sort()
    m = len(walsh_averages)
    if m % 2 == 1:
        return walsh_averages[m // 2]
    return (walsh_averages[m // 2 - 1] + walsh_averages[m // 2]) / 2.0


def compute_paired_cohens_d(differences: Sequence[float]) -> float | None:
    """Compute paired Cohen's d_z (mean difference divided by std of differences)."""
    valid_diffs = [d for d in differences if d is not None and not math.isnan(d)]
    if len(valid_diffs) < 2:
        return None
    mean_d = sum(valid_diffs) / len(valid_diffs)
    std_d = compute_std(valid_diffs)
    if std_d == 0.0:
        return 0.0
    return mean_d / std_d


def paired_permutation_test(
    differences: Sequence[float],
    seed: int = 42,
    alternative: str = "greater",
) -> tuple[float, str, int]:
    """Non-parametric paired permutation test for directional superiority or inferiority hypothesis.

    Returns tuple of (one_sided_p_value, permutation_method, permutation_count).
    Permutation Test Statistic: MEAN_PAIRED_DIFFERENCE under symmetric sign-flip null distribution.
    - Uses Exact Sign-Flip Enumeration when N <= 16.
    - Uses Deterministic Monte Carlo Permutation when N > 16.
    """
    valid_diffs = [d for d in differences if d is not None and not math.isnan(d)]
    n = len(valid_diffs)
    if n == 0:
        return (1.0, "EXACT_SIGN_FLIP", 0)

    observed_mean = sum(valid_diffs) / n

    if n <= 16:
        n_perms = 1 << n
        extreme_count = 0
        for signs in itertools.product((1, -1), repeat=n):
            permuted_mean = sum(s * d for s, d in zip(signs, valid_diffs)) / n
            if alternative == "greater":
                if permuted_mean >= observed_mean - 1e-9:
                    extreme_count += 1
            elif alternative == "less":
                if permuted_mean <= observed_mean + 1e-9:
                    extreme_count += 1
            else:
                if abs(permuted_mean) >= abs(observed_mean) - 1e-9:
                    extreme_count += 1
        return (extreme_count / n_perms, "EXACT_SIGN_FLIP", n_perms)
    else:
        n_perms = 2000
        rng = random.Random(seed)
        extreme_count = 0
        for _ in range(n_perms):
            permuted_mean = (
                sum(d if rng.random() < 0.5 else -d for d in valid_diffs) / n
            )
            if alternative == "greater":
                if permuted_mean >= observed_mean - 1e-9:
                    extreme_count += 1
            elif alternative == "less":
                if permuted_mean <= observed_mean + 1e-9:
                    extreme_count += 1
            else:
                if abs(permuted_mean) >= abs(observed_mean) - 1e-9:
                    extreme_count += 1
        return (extreme_count / n_perms, "MONTE_CARLO", n_perms)


class MultipleComparisonAdjuster:
    """Holm-Bonferroni & Hochberg procedures for controlling Family-Wise Error Rate (FWER)."""

    @staticmethod
    def adjust_holm_bonferroni(
        results: list[MetricPairedResult], alpha: float = 0.05
    ) -> list[MetricPairedResult]:
        """Apply Holm-Bonferroni correction to p-values in place returning updated copies."""
        valid_results = [
            r
            for r in results
            if r.p_value_superiority is not None or r.p_value_raw is not None
        ]
        if not valid_results:
            return results

        sorted_indices = sorted(
            range(len(valid_results)),
            key=lambda i: (
                valid_results[i].p_value_superiority
                if valid_results[i].p_value_superiority is not None
                else (valid_results[i].p_value_raw or 1.0)
            ),
        )
        m = len(valid_results)

        adjusted_map: dict[int, tuple[float, bool]] = {}
        cum_max_p = 0.0

        for rank, idx in enumerate(sorted_indices):
            raw_p = (
                valid_results[idx].p_value_superiority
                if valid_results[idx].p_value_superiority is not None
                else (valid_results[idx].p_value_raw or 1.0)
            )
            adj_p = min(1.0, raw_p * (m - rank))
            adj_p = max(adj_p, cum_max_p)
            cum_max_p = adj_p
            is_sig = adj_p < alpha
            adjusted_map[idx] = (adj_p, is_sig)

        output: list[MetricPairedResult] = []
        valid_idx_counter = 0
        for r in results:
            if r.p_value_raw is None and r.p_value_superiority is None:
                output.append(r)
            else:
                adj_p, is_sig = adjusted_map[valid_idx_counter]
                valid_idx_counter += 1
                output.append(
                    MetricPairedResult(
                        metric_name=r.metric_name,
                        hypothesis_family=r.hypothesis_family,
                        sample_size=r.sample_size,
                        censored_count=r.censored_count,
                        mean_auto=r.mean_auto,
                        mean_baseline=r.mean_baseline,
                        difference_mean=r.difference_mean,
                        difference_ci95=r.difference_ci95,
                        rank_biserial_r=r.rank_biserial_r,
                        paired_cohens_d=r.paired_cohens_d,
                        hodges_lehmann_diff=r.hodges_lehmann_diff,
                        p_value_raw=r.p_value_raw,
                        p_value_superiority=r.p_value_superiority,
                        p_value_inferiority=r.p_value_inferiority,
                        p_value_adjusted=round(adj_p, 4),
                        permutation_statistic=r.permutation_statistic,
                        permutation_method=r.permutation_method,
                        permutation_count=r.permutation_count,
                        hypothesis_direction=r.hypothesis_direction,
                        statistically_significant=is_sig,
                        is_superior=r.is_superior,
                        is_inferior=r.is_inferior,
                        is_defined=r.is_defined,
                    )
                )
        return output


class ScientificVerdictEngine:
    """Evaluates paired experimental results against pre-registered protocol rules."""

    def __init__(self, protocol: PreRegisteredProtocol | None = None) -> None:
        self.protocol = protocol or PreRegisteredProtocol()

    def compare_paired_runs(
        self,
        auto_reports: Sequence[ResearchIntelligenceReport],
        baseline_reports: Sequence[ResearchIntelligenceReport],
    ) -> PairedStatisticalComparison:
        """Perform strict paired statistical comparison on matching (scenario, seed, budget)."""
        baseline_map: dict[tuple[str, int, int], ResearchIntelligenceReport] = {}
        for r in baseline_reports:
            key = (r.scenario_id, r.seed, r.experiment_budget)
            baseline_map[key] = r

        paired_tuples: list[
            tuple[ResearchIntelligenceReport, ResearchIntelligenceReport]
        ] = []
        for auto_r in auto_reports:
            key = (auto_r.scenario_id, auto_r.seed, auto_r.experiment_budget)
            if key in baseline_map:
                paired_tuples.append((auto_r, baseline_map[key]))

        base_name = baseline_reports[0].strategy if baseline_reports else "Baseline"
        auto_name = auto_reports[0].strategy if auto_reports else "Autonomous"
        base_level = self.protocol.baseline_taxonomy.get(
            base_name, BaselineLevel.LEVEL_0_SANITY.value
        )

        if not paired_tuples:
            return PairedStatisticalComparison(
                auto_strategy=auto_name,
                baseline_strategy=base_name,
                baseline_level=base_level,
                sample_size=0,
                protocol_fingerprint=self.protocol.protocol_fingerprint,
            )

        # 1. Primary Endpoint
        primary_name = self.protocol.primary_endpoint
        primary_res = self._compute_single_paired_metric(
            primary_name, paired_tuples, family="PRIMARY_CONFIRMATORY"
        )
        primary_res = MetricPairedResult(
            metric_name=primary_res.metric_name,
            hypothesis_family=primary_res.hypothesis_family,
            sample_size=primary_res.sample_size,
            censored_count=primary_res.censored_count,
            mean_auto=primary_res.mean_auto,
            mean_baseline=primary_res.mean_baseline,
            difference_mean=primary_res.difference_mean,
            difference_ci95=primary_res.difference_ci95,
            rank_biserial_r=primary_res.rank_biserial_r,
            paired_cohens_d=primary_res.paired_cohens_d,
            hodges_lehmann_diff=primary_res.hodges_lehmann_diff,
            p_value_raw=primary_res.p_value_superiority,
            p_value_superiority=primary_res.p_value_superiority,
            p_value_inferiority=primary_res.p_value_inferiority,
            p_value_adjusted=primary_res.p_value_superiority,
            permutation_statistic=primary_res.permutation_statistic,
            permutation_method=primary_res.permutation_method,
            permutation_count=primary_res.permutation_count,
            hypothesis_direction="BIDIRECTIONAL_SUPERIORITY_AND_INFERIORITY",
            statistically_significant=(
                primary_res.p_value_superiority is not None
                and primary_res.p_value_superiority
                < self.protocol.alpha_significance_level
            ),
            is_superior=primary_res.is_superior,
            is_inferior=primary_res.is_inferior,
            is_defined=primary_res.is_defined,
        )

        # 2. Supportive Confirmatory Metrics
        supportive_results: dict[str, MetricPairedResult] = {}
        for m_name in self.protocol.supportive_confirmatory_metrics:
            supportive_results[m_name] = self._compute_single_paired_metric(
                m_name, paired_tuples, family="SUPPORTIVE_CONFIRMATORY"
            )
        adjusted_supportive = MultipleComparisonAdjuster.adjust_holm_bonferroni(
            list(supportive_results.values()),
            alpha=self.protocol.alpha_significance_level,
        )
        adj_supp_map = {r.metric_name: r for r in adjusted_supportive}

        # 3. Exploratory Metrics
        exploratory_results: dict[str, MetricPairedResult] = {}
        for m_name in self.protocol.exploratory_metrics:
            exploratory_results[m_name] = self._compute_single_paired_metric(
                m_name, paired_tuples, family="EXPLORATORY"
            )
        adjusted_exploratory = MultipleComparisonAdjuster.adjust_holm_bonferroni(
            list(exploratory_results.values()),
            alpha=self.protocol.alpha_significance_level,
        )
        adj_exp_map = {r.metric_name: r for r in adjusted_exploratory}

        return PairedStatisticalComparison(
            auto_strategy=auto_name,
            baseline_strategy=base_name,
            baseline_level=base_level,
            sample_size=len(paired_tuples),
            primary_metric_results={primary_name: primary_res},
            supportive_metric_results=adj_supp_map,
            exploratory_metric_results=adj_exp_map,
            protocol_fingerprint=self.protocol.protocol_fingerprint,
        )

    def _compute_single_paired_metric(
        self,
        metric_name: str,
        paired_tuples: list[
            tuple[ResearchIntelligenceReport, ResearchIntelligenceReport]
        ],
        family: str,
    ) -> MetricPairedResult:
        """Compute point estimates, paired rank-biserial effect size, Hodges-Lehmann, and bidirectional permutation p-values."""
        auto_vals: list[float] = []
        base_vals: list[float] = []
        diffs: list[float] = []
        censored_count = 0

        is_speed_metric = metric_name == "simulations_to_first_viable_alpha"
        sup_direction = "less" if is_speed_metric else "greater"
        inf_direction = "greater" if is_speed_metric else "less"

        for auto_r, base_r in paired_tuples:
            v_auto = self._extract_metric_value(auto_r, metric_name)
            v_base = self._extract_metric_value(base_r, metric_name)

            if v_auto is None or v_base is None:
                censored_count += 1
                continue

            auto_vals.append(v_auto)
            base_vals.append(v_base)
            diffs.append(v_auto - v_base)

        n_valid = len(diffs)
        if n_valid == 0:
            return MetricPairedResult(
                metric_name=metric_name,
                hypothesis_family=family,
                sample_size=len(paired_tuples),
                censored_count=censored_count,
                mean_auto=None,
                mean_baseline=None,
                difference_mean=None,
                difference_ci95=None,
                rank_biserial_r=None,
                paired_cohens_d=None,
                hodges_lehmann_diff=None,
                p_value_raw=None,
                p_value_superiority=None,
                p_value_inferiority=None,
                permutation_statistic=self.protocol.permutation_statistic,
                is_defined=False,
            )

        mean_auto = compute_mean(auto_vals)
        mean_base = compute_mean(base_vals)
        mean_diff = compute_mean(diffs)

        ci95 = bootstrap_ci(diffs, stat_fn=compute_mean, seed=42)
        r_rb = compute_paired_rank_biserial(diffs)
        cohens_dz = compute_paired_cohens_d(diffs)
        hl_est = compute_hodges_lehmann_estimator(diffs)

        p_sup, perm_method, perm_count = paired_permutation_test(
            diffs, seed=42, alternative=sup_direction
        )
        p_inf, _, _ = paired_permutation_test(diffs, seed=42, alternative=inf_direction)

        is_superior = p_sup < self.protocol.alpha_significance_level and (
            mean_diff < 0.0 if is_speed_metric else mean_diff > 0.0
        )
        is_inferior = p_inf < self.protocol.alpha_significance_level and (
            mean_diff > 0.0 if is_speed_metric else mean_diff < 0.0
        )

        return MetricPairedResult(
            metric_name=metric_name,
            hypothesis_family=family,
            sample_size=len(paired_tuples),
            censored_count=censored_count,
            mean_auto=round(mean_auto, 4),
            mean_baseline=round(mean_base, 4),
            difference_mean=round(mean_diff, 4),
            difference_ci95=(round(ci95[0], 4), round(ci95[1], 4)),
            rank_biserial_r=round(r_rb, 4) if r_rb is not None else None,
            paired_cohens_d=round(cohens_dz, 4) if cohens_dz is not None else None,
            hodges_lehmann_diff=round(hl_est, 4) if hl_est is not None else None,
            p_value_raw=round(p_sup, 4),
            p_value_superiority=round(p_sup, 4),
            p_value_inferiority=round(p_inf, 4),
            permutation_statistic=self.protocol.permutation_statistic,
            permutation_method=perm_method,
            permutation_count=perm_count,
            hypothesis_direction="BIDIRECTIONAL_SUPERIORITY_AND_INFERIORITY",
            statistically_significant=is_superior or is_inferior,
            is_superior=is_superior,
            is_inferior=is_inferior,
            is_defined=True,
        )

    def _extract_metric_value(
        self, report: ResearchIntelligenceReport, metric_name: str
    ) -> float | None:
        """Safely extract Phase 2 metric scalar from report without zero conversion."""
        if metric_name == "viable_alpha_discovery_rate":
            v_rate = getattr(report, "viable_alpha_discovery_rate", None)
            return v_rate.rate if v_rate else None
        elif metric_name == "simulations_to_first_viable_alpha":
            v_sims = getattr(report, "simulations_to_first_viable_alpha", None)
            if v_sims and not v_sims.censored:
                return (
                    float(v_sims.simulations)
                    if v_sims.simulations is not None
                    else None
                )
            return None
        elif metric_name == "false_discovery_rate":
            v_fdr = getattr(report, "false_discovery_rate", None)
            return v_fdr.rate if v_fdr and v_fdr.is_defined else None
        elif metric_name == "oracle_regret":
            v_reg = getattr(report, "oracle_regret", None)
            return v_reg.regret if v_reg and not v_reg.censored else None
        elif metric_name == "holdout_degradation_gap":
            v_gap = getattr(report, "holdout_degradation_gap", None)
            return v_gap.observed_to_holdout_gap if v_gap else None
        elif metric_name == "robustness_effectiveness":
            v_rob = getattr(report, "robustness_effectiveness", None)
            return v_rob.rejection_precision if v_rob else None
        elif metric_name == "memory_learning_gain":
            v_mem = getattr(report, "memory_learning_gain", None)
            return v_mem.efficiency_gain if v_mem else None
        else:
            val = getattr(report, metric_name, None)
            return float(val) if isinstance(val, (int, float)) else None

    def evaluate_verdict(
        self, comparison: PairedStatisticalComparison
    ) -> tuple[ScientificVerdict, list[str]]:
        """Evaluate deterministic scientific verdict based on pre-registered protocol rules.

        Precedence Rules:
        1. Sample Size Evidence Floor (N < minimum_paired_samples -> INCONCLUSIVE)
        2. Primary Endpoint Availability (undefined -> INCONCLUSIVE)
        3. Guardrail Enforcement (FDR delta > max_fdr -> FAIL)
        4. Statistically Significant Inferiority (p_inferiority < alpha and diff < 0 -> FAIL)
        5. Confirmatory PASS (N >= target_paired_samples, pri_superior, pri_effect_pass, fdr_pass -> PASS)
        6. PARTIAL_PASS (N >= minimum_paired_samples, pri_superior or speed_superior, fdr_pass -> PARTIAL_PASS)
        7. Failure to Reject H0 (neither superiority nor inferiority statistically significant -> INCONCLUSIVE)
        """
        evidence: list[str] = []
        n = comparison.sample_size

        # Precedence Rule 1: Sample Size Evidence Floor
        if n < self.protocol.minimum_paired_samples:
            evidence.append(
                f"INCONCLUSIVE SAMPLE SIZE: Paired sample size N={n} is below evidence floor "
                f"N_floor={self.protocol.minimum_paired_samples}."
            )
            return (ScientificVerdict.INCONCLUSIVE, evidence)

        can_achieve_pass = n >= self.protocol.target_paired_samples

        # Precedence Rule 2: Single Primary Endpoint Availability Check
        pri_res = comparison.primary_metric_results.get(self.protocol.primary_endpoint)
        if not pri_res or not pri_res.is_defined:
            evidence.append(
                f"INCONCLUSIVE PRIMARY ENDPOINT: Primary endpoint '{self.protocol.primary_endpoint}' "
                "is undefined across evaluated paired runs."
            )
            return (ScientificVerdict.INCONCLUSIVE, evidence)

        # Precedence Rule 3: Guardrail Enforcement
        fdr_res = comparison.supportive_metric_results.get("false_discovery_rate")
        fdr_diff = (fdr_res.difference_mean or 0.0) if fdr_res else 0.0
        fdr_pass = fdr_diff <= self.protocol.max_fdr_degradation_guardrail

        if not fdr_pass:
            evidence.append(
                f"GUARDRAIL BREAKDOWN: False Discovery Rate elevated by {fdr_diff:+.2%} "
                f"(exceeds max tolerance +{self.protocol.max_fdr_degradation_guardrail:.2%})."
            )
            return (ScientificVerdict.FAIL, evidence)

        pri_superior = pri_res.is_superior
        pri_inferior = pri_res.is_inferior
        pri_effect_pass = (
            pri_res.rank_biserial_r is not None
            and pri_res.rank_biserial_r >= self.protocol.min_paired_rank_biserial
        )

        speed_res = comparison.supportive_metric_results.get(
            "simulations_to_first_viable_alpha"
        )
        speed_superior = speed_res is not None and speed_res.is_superior

        # Precedence Rule 4: Statistically Significant Inferiority (Auto < Baseline)
        if pri_inferior:
            evidence.append(
                f"STATISTICALLY SIGNIFICANT INFERIORITY DETECTED: Primary endpoint '{self.protocol.primary_endpoint}' "
                f"performed significantly worse than baseline '{comparison.baseline_strategy}' "
                f"(diff={pri_res.difference_mean:+.4f}, p_inferiority={pri_res.p_value_inferiority:.4f}, "
                f"r_rb={pri_res.rank_biserial_r})."
            )
            return (ScientificVerdict.FAIL, evidence)

        # Precedence Rule 5: Confirmatory PASS Verdict
        if can_achieve_pass and pri_superior and pri_effect_pass and fdr_pass:
            evidence.append(
                f"CONFIRMATORY PASS: Primary endpoint '{self.protocol.primary_endpoint}' confirmed superior "
                f"(diff={pri_res.difference_mean:+.4f}, p_superiority={pri_res.p_value_superiority:.4f}, "
                f"paired rank-biserial r_rb={pri_res.rank_biserial_r:.2f} >= {self.protocol.min_paired_rank_biserial})."
            )
            if speed_superior:
                evidence.append(
                    f"SUPPORTIVE H2 CONFIRMED: SimulationsToFirstViableAlpha reduced by {speed_res.difference_mean:.2f} sims (p_adj={speed_res.p_value_adjusted})."
                )
            evidence.append(
                f"GUARDRAIL PASSED: False Discovery Rate delta ({fdr_diff:+.2%}) within tolerance."
            )
            return (ScientificVerdict.PASS, evidence)

        # Precedence Rule 6: PARTIAL_PASS Verdict
        if (pri_superior or speed_superior) and fdr_pass:
            reason_parts = []
            if not can_achieve_pass:
                reason_parts.append(
                    f"sample size N={n} is below pre-registered target sample size N_target={self.protocol.target_paired_samples}"
                )
            if not pri_effect_pass and pri_res.rank_biserial_r is not None:
                reason_parts.append(
                    f"paired effect size r_rb={pri_res.rank_biserial_r:.2f} < threshold {self.protocol.min_paired_rank_biserial}"
                )
            if not pri_superior and speed_superior:
                reason_parts.append(
                    "speed metric H2 significant but primary discovery endpoint H1 not significant"
                )

            evidence.append(
                "PARTIAL ADVANTAGE: Significant improvement detected on primary/supportive endpoint, but "
                + ", ".join(reason_parts)
                + "."
            )
            return (ScientificVerdict.PARTIAL_PASS, evidence)

        # Precedence Rule 7: Failure to Reject H0 (neither superiority nor inferiority statistically significant) -> INCONCLUSIVE
        evidence.append(
            f"INCONCLUSIVE EVIDENCE: Primary endpoint '{self.protocol.primary_endpoint}' showed no statistically "
            f"significant difference over baseline '{comparison.baseline_strategy}' "
            f"(diff={pri_res.difference_mean:+.4f}, p_superiority={pri_res.p_value_superiority}, p_inferiority={pri_res.p_value_inferiority}, r_rb={pri_res.rank_biserial_r}). "
            f"Neither superiority nor inferiority reached statistical significance (p >= alpha={self.protocol.alpha_significance_level})."
        )
        return (ScientificVerdict.INCONCLUSIVE, evidence)
