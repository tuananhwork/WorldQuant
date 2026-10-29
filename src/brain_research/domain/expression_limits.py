"""Single source of truth for FASTEXPR structural limits shared by validators and LLM prompts.

Validators enforce these values and prompt builders render them, so the contract the LLM reads
can never drift from the contract the preflight gate applies.
"""

from __future__ import annotations

from typing import Final

# Hard platform rejection limit for AST depth (see domain.alpha parser).
MAX_AST_DEPTH: Final[int] = 10
# Group operators (group_rank, group_neutralize, group_zscore, group_scale) nesting ceiling.
MAX_GROUP_OPERATOR_NESTING: Final[int] = 2
# Nested rank() depth ceiling and parallel rank() count ceiling (check_rank_hygiene).
MAX_RANK_NESTING: Final[int] = 2
MAX_PARALLEL_RANKS: Final[int] = 5
# check_add_accumulation rejects >= 3 raw accumulated additions.
MAX_RAW_ADD_OPERATORS: Final[int] = 2
# Numeric literals must satisfy 0 <= value <= bound (domain.alpha parser).
NUMERIC_LITERAL_BOUND: Final[int] = 100_000
# Platform Fitness = Sharpe * sqrt(|Returns| / max(Turnover, floor)).
FITNESS_TURNOVER_FLOOR: Final[float] = 0.125
# Field coverage below this marks a datafield as sparse in prompt guidance.
SPARSE_COVERAGE_THRESHOLD: Final[float] = 0.70

# Wording of the denominator rule enforced by ``find_unconstrained_denominators``. Prompts use
# the operator-free wording (no formula priming); feedback on a broken expression may name the
# operator forms. Both describe the same rule so they never disagree.
DENOMINATOR_GUARD_RULE = (
    "every divisor must be explicitly bounded away from zero: the absolute value of the "
    "divisor plus a positive constant on its scale, the maximum of the divisor and such a "
    "constant, or a non-zero constant; rank, zscore and signed offsets do not qualify"
)
DENOMINATOR_GUARD_FORMS = (
    "wrap each listed denominator d as add(abs(d), c) or max(d, c) with a positive "
    "constant c on the scale of d; rank, zscore and signed offsets such as add(d, c) "
    "do not qualify"
)
