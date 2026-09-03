"""Signal Taxonomy & Auto-Mutator Helper Script.

Defines 3 independent Signal Families and an Auto-Mutation engine
that combines signal family elements with fundamental factors to create diverse,
statistically distinct Alpha candidates for quantitative research.

Signal Families:
1. Volume & Market Microstructure:
   - divide(volume, add(ts_mean(volume, N), 1e-4))
   - volume_trend
   - ts_corr(close, volume, N)
2. Volatility & Intraday Price Range:
   - divide(subtract(close, low), add(subtract(high, low), 1e-4))
   - divide(subtract(high, low), add(close, 1e-4))
   - ts_std_dev(returns, N)
3. Financial Health & Earnings Quality:
   - divide(cashflow_op, add(net_income, 1e-4))
   - divide(working_capital, add(equity, 1e-4))
   - divide(sales, add(inventory, 1e-4))
   - divide(operating_income, add(liabilities, 1e-4))
"""

import argparse
import json
import random
import re
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class SignalFamilyCode(str, Enum):
    VOLUME_MICROSTRUCTURE = "VOLUME_MICROSTRUCTURE"
    VOLATILITY_PRICE_RANGE = "VOLATILITY_PRICE_RANGE"
    FINANCIAL_HEALTH_EARNINGS_QUALITY = "FINANCIAL_HEALTH_EARNINGS_QUALITY"


@dataclass
class SignalFamilyDefinition:
    code: SignalFamilyCode
    name: str
    description: str
    base_templates: List[Dict[str, Any]]


SIGNAL_FAMILIES: Dict[SignalFamilyCode, SignalFamilyDefinition] = {
    SignalFamilyCode.VOLUME_MICROSTRUCTURE: SignalFamilyDefinition(
        code=SignalFamilyCode.VOLUME_MICROSTRUCTURE,
        name="Volume & Market Microstructure",
        description="Captures market liquidity dynamics, volume surges, and price-volume correlations.",
        base_templates=[
            {
                "id": "vol_rel_ratio",
                "name": "Volume Relative Ratio",
                "formula": "divide(volume, add(ts_mean(volume, {window}), 1e-4))",
                "default_window": 20,
                "description": "Short-term trading volume relative to its moving average."
            },
            {
                "id": "vol_trend",
                "name": "Volume Trend",
                "formula": "divide(subtract(volume, ts_mean(volume, {window})), add(ts_std_dev(volume, {window}), 1e-4))",
                "default_window": 20,
                "description": "Standardized volume trend momentum over N days."
            },
            {
                "id": "price_vol_corr",
                "name": "Price-Volume Correlation",
                "formula": "ts_corr(close, volume, {window})",
                "default_window": 10,
                "description": "Rolling correlation between daily close price and trading volume."
            }
        ]
    ),
    SignalFamilyCode.VOLATILITY_PRICE_RANGE: SignalFamilyDefinition(
        code=SignalFamilyCode.VOLATILITY_PRICE_RANGE,
        name="Volatility & Intraday Price Range",
        description="Measures intraday price intensity, buying pressure ratio, and return dispersion.",
        base_templates=[
            {
                "id": "intraday_pos",
                "name": "Intraday Position / Buying Pressure",
                "formula": "divide(subtract(close, low), add(subtract(high, low), 1e-4))",
                "default_window": 1,
                "description": "Location of close price relative to intraday high-low range."
            },
            {
                "id": "intraday_range",
                "name": "Normalized Intraday Range",
                "formula": "divide(subtract(high, low), add(close, 1e-4))",
                "default_window": 1,
                "description": "Intraday price spread normalized by close price."
            },
            {
                "id": "return_volatility",
                "name": "Return Volatility",
                "formula": "ts_std_dev(returns, {window})",
                "default_window": 20,
                "description": "Rolling historical standard deviation of daily asset returns."
            }
        ]
    ),
    SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY: SignalFamilyDefinition(
        code=SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY,
        name="Financial Health & Earnings Quality",
        description="Assesses balance sheet strength, operational cash flow quality, solvency, and turnover efficiency.",
        base_templates=[
            {
                "id": "cf_quality",
                "name": "Cash Flow to Net Income Ratio",
                "formula": "divide(cashflow_op, add(net_income, 1e-4))",
                "default_window": 1,
                "description": "Operating cash flow relative to reported net income (earnings quality)."
            },
            {
                "id": "wc_efficiency",
                "name": "Working Capital to Equity",
                "formula": "divide(working_capital, add(equity, 1e-4))",
                "default_window": 1,
                "description": "Working capital normalized by shareholders' equity."
            },
            {
                "id": "inventory_turnover",
                "name": "Sales to Inventory Turnover",
                "formula": "divide(sales, add(inventory, 1e-4))",
                "default_window": 1,
                "description": "Operational inventory turnover efficiency."
            },
            {
                "id": "operating_coverage",
                "name": "Operating Coverage Ratio",
                "formula": "divide(operating_income, add(liabilities, 1e-4))",
                "default_window": 1,
                "description": "Operating income coverage relative to total liabilities."
            }
        ]
    )
}

FUNDAMENTAL_FACTORS: List[Dict[str, str]] = [
    {
        "name": "net_income",
        "category": "Profitability",
        "description": "Bottom-line net earnings of the firm."
    },
    {
        "name": "gross_margin",
        "category": "Profitability",
        "description": "Gross profit margin ratio."
    },
    {
        "name": "operating_income",
        "category": "Profitability",
        "description": "Operating earnings before interest and tax."
    },
    {
        "name": "equity",
        "category": "Balance Sheet",
        "description": "Total shareholders' equity."
    },
    {
        "name": "assets",
        "category": "Balance Sheet",
        "description": "Total firm assets."
    },
    {
        "name": "returns",
        "category": "Market Performance",
        "description": "Asset return metric."
    },
    {
        "name": "sales",
        "category": "Operational",
        "description": "Total top-line revenue/sales."
    },
    {
        "name": "pb",
        "category": "Valuation",
        "description": "Price to book valuation ratio."
    }
]


class MutationPattern(str, Enum):
    RANK_INTERACTION = "RANK_INTERACTION"
    MOMENTUM_ZSCORE_OVERLAY = "MOMENTUM_ZSCORE_OVERLAY"
    NEUTRALIZED_RATIO = "NEUTRALIZED_RATIO"
    CONDITIONAL_ACTIVATION = "CONDITIONAL_ACTIVATION"
    DECAY_SMOOTHED_PRODUCT = "DECAY_SMOOTHED_PRODUCT"
    VOLATILITY_STANDARDIZED = "VOLATILITY_STANDARDIZED"


MUTATION_RULES: Dict[MutationPattern, Dict[str, Any]] = {
    MutationPattern.RANK_INTERACTION: {
        "pattern": "ts_decay_linear(group_neutralize(multiply(rank({signal}), rank({fundamental})), subindustry), {w2})",
        "description": "Cross-sectional rank product amplifying assets with both high technical signal and strong fundamental factor.",
        "statistical_effect": "Enhances signal alignment by filtering technical anomalies with fundamental quality ranking."
    },
    MutationPattern.MOMENTUM_ZSCORE_OVERLAY: {
        "pattern": "ts_decay_linear(group_neutralize(multiply(ts_zscore({signal}, {w1}), ts_delta({fundamental}, {w2})), subindustry), {w2})",
        "description": "Standardized short-term technical anomaly weighted by fundamental delta growth momentum.",
        "statistical_effect": "Combines high-frequency market microstructure shocks with lower-frequency fundamental growth trends."
    },
    MutationPattern.NEUTRALIZED_RATIO: {
        "pattern": "ts_decay_linear(group_neutralize(divide(rank({signal}), add(rank({fundamental}), 1e-4)), subindustry), {w2})",
        "description": "Subindustry-neutralized ratio of technical signal rank to fundamental valuation/factor rank.",
        "statistical_effect": "Removes sector-wide factor exposure while capturing intra-industry mispricing."
    },
    MutationPattern.CONDITIONAL_ACTIVATION: {
        "pattern": "ts_decay_linear(group_neutralize(if_else({fundamental} > ts_mean({fundamental}, {w1}), {signal}, multiply({signal}, -1)), subindustry), {w2})",
        "description": "Asymmetric conditional execution: long signal when fundamental exceeds mean, short otherwise.",
        "statistical_effect": "Introduces regime-switching behavior conditioned on fundamental strength."
    },
    MutationPattern.DECAY_SMOOTHED_PRODUCT: {
        "pattern": "ts_decay_linear(group_neutralize(multiply(rank({signal}), rank(ts_delta({fundamental}, {w1}))), subindustry), {w2})",
        "description": "Linear time decay applied to the rank product of signal and fundamental change.",
        "statistical_effect": "Reduces signal turnover and smoothes transient execution noise."
    },
    MutationPattern.VOLATILITY_STANDARDIZED: {
        "pattern": "ts_decay_linear(group_neutralize(divide({signal}, add(ts_std_dev({fundamental}, {w1}), 1e-4)), subindustry), {w2})",
        "description": "Signal expression scaled inversely by the historical volatility of the fundamental factor.",
        "statistical_effect": "Adjusts for fundamental uncertainty and earnings variability noise."
    }
}


@dataclass
class AlphaCandidate:
    candidate_id: str
    name: str
    family: str
    family_code: str
    signal_component: str
    fundamental_factor: str
    mutation_rule: str
    expression: str
    hypothesis: str
    parameters: Dict[str, Any]
    tags: List[str]


class SignalTaxonomy:
    """Taxonomy classifier and validator for Alpha signals."""

    @staticmethod
    def get_families() -> List[SignalFamilyDefinition]:
        return list(SIGNAL_FAMILIES.values())

    @staticmethod
    def classify_expression(expression: str) -> Dict[str, Any]:
        """Classifies a given Alpha expression into signal families based on contained syntax."""
        detected_families: List[str] = []

        # Family 1 detection: Volume & Market Microstructure
        if re.search(r"\bvolume\b", expression, re.IGNORECASE) or "ts_corr(close, volume" in expression:
            detected_families.append(SignalFamilyCode.VOLUME_MICROSTRUCTURE.value)

        # Family 2 detection: Volatility & Intraday Price Range
        if (
            re.search(r"high\s*-\s*low", expression, re.IGNORECASE)
            or "close - low" in expression
            or "subtract(high, low)" in expression
            or "subtract(close, low)" in expression
            or "ts_std_dev(returns" in expression
        ):
            detected_families.append(SignalFamilyCode.VOLATILITY_PRICE_RANGE.value)

        # Family 3 detection: Financial Health & Earnings Quality
        if any(
            term in expression
            for term in [
                "cashflow_op",
                "net_income",
                "working_capital",
                "inventory",
                "operating_income",
                "liabilities",
            ]
        ):
            detected_families.append(SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY.value)

        primary_family = detected_families[0] if detected_families else "UNCLASSIFIED"

        return {
            "primary_family": primary_family,
            "detected_families": detected_families,
            "is_hybrid": len(detected_families) > 1,
            "has_fundamental": any(f["name"] in expression for f in FUNDAMENTAL_FACTORS),
        }


class AutoMutator:
    """Engine for generating and mutating Alpha candidates across signal families."""

    def __init__(self, seed: Optional[int] = None) -> None:
        if seed is not None:
            random.seed(seed)

    def mutate(
        self,
        family_code: SignalFamilyCode,
        template_id: Optional[str] = None,
        fundamental_factor: Optional[str] = None,
        mutation_pattern: Optional[MutationPattern] = None,
        w1: int = 20,
        w2: int = 10,
        candidate_idx: int = 1
    ) -> AlphaCandidate:
        family_def = SIGNAL_FAMILIES[family_code]

        # Select base template
        if template_id:
            template = next((t for t in family_def.base_templates if t["id"] == template_id), family_def.base_templates[0])
        else:
            template = random.choice(family_def.base_templates)

        # Format base signal expression
        signal_expr = template["formula"].format(window=w1)

        # Select fundamental factor
        if not fundamental_factor:
            fundamental_factor = random.choice(FUNDAMENTAL_FACTORS)["name"]

        # Select mutation pattern
        if not mutation_pattern:
            mutation_pattern = random.choice(list(MutationPattern))

        rule_def = MUTATION_RULES[mutation_pattern]
        raw_pattern = rule_def["pattern"]

        # Construct full mutated expression
        expression = raw_pattern.format(
            signal=signal_expr,
            fundamental=fundamental_factor,
            w1=w1,
            w2=w2
        )

        name = f"Alpha_{family_code.value}_{template['id']}_{fundamental_factor}_{mutation_pattern.value}"
        candidate_id = f"ALPHA_TAX_{candidate_idx:03d}"

        hypothesis = (
            f"Combines {family_def.name} element ('{template['name']}') with fundamental factor '{fundamental_factor}' "
            f"using mutation pattern '{mutation_pattern.value}'. {rule_def['statistical_effect']}"
        )

        tags = [
            family_code.value.lower(),
            template["id"],
            fundamental_factor,
            mutation_pattern.value.lower()
        ]

        return AlphaCandidate(
            candidate_id=candidate_id,
            name=name,
            family=family_def.name,
            family_code=family_code.value,
            signal_component=signal_expr,
            fundamental_factor=fundamental_factor,
            mutation_rule=mutation_pattern.value,
            expression=expression,
            hypothesis=hypothesis,
            parameters={"w1": w1, "w2": w2},
            tags=tags
        )

    def generate_candidate_pool(self, count: int = 10) -> List[AlphaCandidate]:
        """Generates a balanced pool of candidates across all 3 signal families."""
        candidates: List[AlphaCandidate] = []
        families = list(SignalFamilyCode)

        # Pre-defined explicit combinations to guarantee diversity across all 3 families
        predefined_specs: List[Tuple[SignalFamilyCode, str, str, MutationPattern, int, int]] = [
            # Family 1: Volume & Market Microstructure
            (SignalFamilyCode.VOLUME_MICROSTRUCTURE, "vol_rel_ratio", "net_income", MutationPattern.RANK_INTERACTION, 20, 10),
            (SignalFamilyCode.VOLUME_MICROSTRUCTURE, "vol_trend", "operating_income", MutationPattern.MOMENTUM_ZSCORE_OVERLAY, 20, 5),
            (SignalFamilyCode.VOLUME_MICROSTRUCTURE, "price_vol_corr", "gross_margin", MutationPattern.NEUTRALIZED_RATIO, 10, 10),
            (SignalFamilyCode.VOLUME_MICROSTRUCTURE, "vol_rel_ratio", "returns", MutationPattern.CONDITIONAL_ACTIVATION, 15, 20),

            # Family 2: Volatility & Intraday Price Range
            (SignalFamilyCode.VOLATILITY_PRICE_RANGE, "intraday_pos", "equity", MutationPattern.RANK_INTERACTION, 1, 10),
            (SignalFamilyCode.VOLATILITY_PRICE_RANGE, "intraday_range", "sales", MutationPattern.VOLATILITY_STANDARDIZED, 1, 20),
            (SignalFamilyCode.VOLATILITY_PRICE_RANGE, "return_volatility", "pb", MutationPattern.DECAY_SMOOTHED_PRODUCT, 20, 10),

            # Family 3: Financial Health & Earnings Quality
            (SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY, "cf_quality", "assets", MutationPattern.RANK_INTERACTION, 1, 10),
            (SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY, "wc_efficiency", "returns", MutationPattern.CONDITIONAL_ACTIVATION, 1, 20),
            (SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY, "operating_coverage", "gross_margin", MutationPattern.NEUTRALIZED_RATIO, 1, 10),
        ]

        for idx, spec in enumerate(predefined_specs[:count], start=1):
            fam, tmpl, fund, pattern, w1, w2 = spec
            cand = self.mutate(
                family_code=fam,
                template_id=tmpl,
                fundamental_factor=fund,
                mutation_pattern=pattern,
                w1=w1,
                w2=w2,
                candidate_idx=idx
            )
            candidates.append(cand)

        # Fill remaining if count > len(predefined_specs)
        for idx in range(len(candidates) + 1, count + 1):
            fam = families[(idx - 1) % len(families)]
            cand = self.mutate(
                family_code=fam,
                w1=20,
                w2=10,
                candidate_idx=idx
            )
            candidates.append(cand)

        return candidates


def main() -> None:
    parser = argparse.ArgumentParser(description="Signal Taxonomy & Auto-Mutator CLI")
    parser.add_argument("--count", type=int, default=10, help="Number of candidates to generate")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for mutator")
    parser.add_argument("--output", type=str, default="scripts/candidate_taxonomy_pool.json", help="Output JSON path")
    parser.add_argument("--classify", type=str, default=None, help="Expression to classify")

    args = parser.parse_args()

    if args.classify:
        classification = SignalTaxonomy.classify_expression(args.classify)
        print(f"Classification for '{args.classify}':")
        print(json.dumps(classification, indent=2))
        return

    mutator = AutoMutator(seed=args.seed)
    pool = mutator.generate_candidate_pool(count=args.count)

    pool_data = [asdict(c) for c in pool]

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump({"pool_size": len(pool_data), "candidates": pool_data}, f, indent=2, ensure_ascii=False)

    print(f"Successfully generated {len(pool_data)} candidates and saved to {output_path}")
    for cand in pool:
        print(f"[{cand.candidate_id}] Family: {cand.family} | Name: {cand.name}")
        print(f"  Expr: {cand.expression}")


if __name__ == "__main__":
    main()
