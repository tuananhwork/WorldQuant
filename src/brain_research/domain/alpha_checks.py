"""Alpha checks: _ExpressionValidatorChecks."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.domain.alpha_base import _ExpressionValidatorBase
from brain_research.domain.alpha_support import (
    EVENT_CONVERTER_OPERATORS,
    GROUP_ARGUMENT_POSITIONS,
    GROUP_FIELDS_ALLOWLIST,
    GROUP_OPERATORS,
    TS_OPERATORS,
    UNIT_DIMENSIONLESS,
    _numeric_literal,
    _Parsed,
    _semantic_failure,
    _single_field,
)
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.llm_contracts.refinement import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)

logger = logging.getLogger(__name__)


class _ExpressionValidatorChecks(_ExpressionValidatorBase):
    def _open_operator_call(
        self, depth: int, inside_ts: bool, token: Any
    ) -> tuple[Any, Any, Any, Any, Any]:
        """Resolve the operator bounds, depth and rank-nesting limits for a call."""
        op_bounds = self.operator_map.get(token.value)
        if op_bounds is None:
            raise ValueError(f"operator is not in catalog: {token.value}")
        min_args, max_args, input_units, output_unit = op_bounds
        self.operators.append(token.value)
        new_depth = depth + 1
        if new_depth > self.max_observed_depth:
            self.max_observed_depth = new_depth
        if new_depth > self.max_depth:
            raise ValueError(
                f"expression depth {new_depth} exceeds limit {self.max_depth}"
            )
        is_ts_op = token.value in TS_OPERATORS
        child_inside_ts = inside_ts or is_ts_op
        if token.value == "rank":
            self.rank_nesting_count += 1
            if self.rank_nesting_count > self.max_rank_nesting:
                raise ValueError(
                    f"rank nesting count {self.rank_nesting_count} "
                    f"exceeds limit {self.max_rank_nesting}; "
                    f"deep rank stacking dilutes signal"
                )
        return child_inside_ts, max_args, min_args, new_depth, output_unit

    def _check_arity(
        self, count: Any, max_args: Any, min_args: Any, token: Any
    ) -> None:
        """Reject calls whose argument count violates the operator signature."""
        if not min_args <= count <= max_args:
            remediation = (
                f"Rewrite '{token.value}' with exactly {min_args} positional argument: {token.value}(x). "
                "For custom clipping bounds, use 'clip(x, low, high)'."
                if token.value == "winsorize"
                else f"Operator '{token.value}' on WorldQuant Brain Direct API strictly expects {min_args} argument(s), but received {count}. Provide exactly {min_args} argument(s) for '{token.value}'."
                if min_args == max_args
                else f"Check operator signature for '{token.value}' and provide between {min_args} and {max_args} arguments."
            )
            raise _semantic_failure(
                operator=token.value,
                rule_code="ARITY_MISMATCH",
                message=f"ARITY_MISMATCH: Operator '{token.value}' on WorldQuant Brain Direct API strictly expects {min_args} argument(s), but received {count}."
                if min_args == max_args
                else f"ARITY_MISMATCH: Operator '{token.value}' expects {min_args}..{max_args} arguments, but received {count}.",
                remediation=remediation,
            )

    def _check_group_argument_positions(self, arguments: Any, token: Any) -> None:
        """Reject Group-unit inputs outside the operator's grouping slot."""
        group_positions = {
            index
            for index, argument in enumerate(arguments)
            if argument.unit == "Group"
        }
        is_catalog_group_op = (
            token.value in GROUP_OPERATORS
            or token.value.startswith("group_")
            or token.value.startswith("custom_group")
            or "neutralize" in token.value
        )
        allowed_g_positions = GROUP_ARGUMENT_POSITIONS.get(
            token.value,
            frozenset({1}) if is_catalog_group_op else frozenset(),
        )
        invalid_group_positions = group_positions - allowed_g_positions
        if invalid_group_positions:
            position_label = ", ".join(
                str(index + 1) for index in sorted(invalid_group_positions)
            )
            raise _semantic_failure(
                operator=token.value,
                rule_code="SEMANTIC_GROUP_UNIT_INCOMPATIBLE",
                message=(
                    f"Operator '{token.value}' cannot use a Group input "
                    f"at argument position {position_label}; Group fields "
                    "are only valid in an operator's grouping slot."
                ),
                remediation=(
                    "Use a matrix field for numeric/logical inputs, or pass "
                    "the Group field only as the grouping argument of a "
                    "group operator."
                ),
            )

    def _check_scalar_clamp_on_normalized_signal(
        self, arguments: Any, token: Any
    ) -> None:
        """Reject scalar clamps applied to already normalized signals."""
        if token.value in {"max", "min"} and len(arguments) == 2:
            numeric_args = [
                (idx, _numeric_literal(arg.text)) for idx, arg in enumerate(arguments)
            ]
            literal_args = [
                (idx, value) for idx, value in numeric_args if value is not None
            ]
            if len(literal_args) == 1:
                literal_idx, literal_value = literal_args[0]
                signal_text = arguments[1 - literal_idx].text
                signal_ops = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", signal_text))
                normalized_ops = {
                    "rank",
                    "group_rank",
                    "zscore",
                    "group_zscore",
                    "ts_rank",
                    "ts_zscore",
                    "quantile",
                    "ts_quantile",
                    "normalize",
                }
                if (
                    literal_value is not None
                    and (
                        (token.value == "max" and literal_value >= 3)
                        or (token.value == "min" and literal_value <= -3)
                    )
                    and signal_ops & normalized_ops
                ):
                    raise _semantic_failure(
                        operator=token.value,
                        rule_code="SEMANTIC_SCALAR_CLAMP_NORMALIZED_SIGNAL",
                        message=(
                            f"Operator '{token.value}' applies scalar {literal_value:g} "
                            "to a normalized signal and can collapse cross-sectional variance."
                        ),
                        remediation=(
                            "Use a catalog-supported time-series operator such as ts_max, "
                            "ts_mean, or a decay operator with a positive lookback instead "
                            "of a scalar clamp."
                        ),
                    )

    def _check_event_inputs(self, arguments: Any, token: Any) -> None:
        """Reject event inputs passed to non-converter operators."""
        is_event_converter = token.value in EVENT_CONVERTER_OPERATORS
        if not is_event_converter:
            for arg in arguments:
                if arg.is_event:
                    raise _semantic_failure(
                        field=_single_field(arg.text),
                        operator=token.value,
                        rule_code="SEMANTIC_EVENT_TYPE_INCOMPATIBLE",
                        message=(
                            f"Operator '{token.value}' does not support event inputs. "
                            f"Input '{arg.text}' resolves to EVENT data type."
                        ),
                        remediation=(
                            "Use 'ts_backfill(event_field, lookback)' or "
                            "'days_from_last_change(event_field)' to convert event data "
                            "to a regular matrix series before passing to this operator."
                        ),
                    )

    def _check_additive_and_divide_units(self, arguments: Any, token: Any) -> None:
        """Check unit compatibility for add/subtract/divide."""
        if token.value in {"add", "subtract"} and len(arguments) == 2:
            arg1, arg2 = arguments[0], arguments[1]
            u1, u2 = arg1.unit, arg2.unit
            is_lit1 = (
                _numeric_literal(arg1.text) is not None
                or arg1.unit == UNIT_DIMENSIONLESS
            )
            is_lit2 = (
                _numeric_literal(arg2.text) is not None
                or arg2.unit == UNIT_DIMENSIONLESS
            )

            if is_lit1 ^ is_lit2:
                # Combining matrix with numeric scalar preserves matrix unit
                pass
            # When both operands have explicit non-literal units, they must match
            elif not is_lit1 and not is_lit2 and u1 is not None and u2 is not None:
                if u1 != u2:
                    raise _semantic_failure(
                        operator=token.value,
                        rule_code="UNIT_INCOMPATIBLE",
                        message=f"operator '{token.value}' cannot combine conflicting operand units: {u1!r} and {u2!r}",
                        remediation="Use operands with compatible authoritative units.",
                    )

        if token.value == "divide" and len(arguments) == 2:
            denom_val = _numeric_literal(arguments[1].text)
            if denom_val == 0.0:
                raise _semantic_failure(
                    operator="divide",
                    rule_code="STATIC_DIVISION_BY_ZERO",
                    message="Static division by zero detected in 'divide' operator: denominator is literal 0.",
                    remediation="Ensure denominator is a non-zero quantity or add a positive guard.",
                )

    def _check_densify(self, arguments: Any, token: Any) -> None:
        """Validate densify's single grouping-field argument."""
        if token.value == "densify":
            if len(arguments) != 1:
                raise _semantic_failure(
                    operator="densify",
                    rule_code="ARITY_MISMATCH",
                    message="operator 'densify' requires exactly 1 group operand",
                    remediation="Use densify(group) where group is a categorical classification field.",
                )
            arg = arguments[0]
            arg_field = _single_field(arg.text)
            if arg_field is not None:
                field_meta = self.metadata.get(
                    arg_field, ("unknown", (), None, None, None, None, None)
                )
                field_type = str(field_meta[0] or "").strip().lower()
                field_unit = str(field_meta[6] or "").strip().lower()
                is_group_field = (
                    field_type in {"group", "classification"}
                    or "group" in field_unit
                    or arg_field in GROUP_FIELDS
                )
                if not is_group_field:
                    raise _semantic_failure(
                        field=arg_field,
                        operator="densify",
                        rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                        message=(
                            f"SEMANTIC_DENSIFY_UNIT_MISMATCH: operator 'densify' requires a Group unit (e.g. subindustry, sector, exchange), "
                            f"but found continuous/matrix input '{arg_field}' (type={field_type}, unit={field_unit})"
                        ),
                        remediation=(
                            f"Use 'ts_backfill({arg_field}, 250)' or 'group_backfill({arg_field}, subindustry)' "
                            f"for matrix backfilling, or pass a group field like 'densify(subindustry)'."
                        ),
                    )
            else:
                arg_unit = str(arg.unit or "").strip().lower()
                if "group" not in arg_unit:
                    raise _semantic_failure(
                        operator="densify",
                        rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                        message=(
                            f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit (e.g. subindustry, sector, exchange), "
                            f"but found continuous/matrix input '{arg.text}'"
                        ),
                        remediation="Use 'ts_backfill(x, lookback)' or 'group_backfill(x, group)' for matrix backfilling, or pass a group field like 'densify(subindustry)'.",
                    )

    def _resolve_result_unit(
        self, arguments: Any, output_unit: Any, token: Any
    ) -> _Parsed:
        """Resolve the result unit of the call and build the parsed result."""
        result_unit = output_unit
        if token.value == "bucket":
            result_unit = "Group"
        elif result_unit == "propagate" and arguments:
            result_unit = arguments[0].unit

        # Multiplicative and ratio unit inference for dimensionless quantities
        if token.value in {
            "rank",
            "group_rank",
            "zscore",
            "group_zscore",
            "ts_rank",
            "ts_zscore",
            "quantile",
            "normalize",
            "winsorize",
        }:
            if arguments and arguments[0].unit == UNIT_DIMENSIONLESS:
                result_unit = UNIT_DIMENSIONLESS
        elif token.value == "divide" and len(arguments) == 2:
            if arguments[0].unit is not None and arguments[0].unit == arguments[1].unit:
                result_unit = UNIT_DIMENSIONLESS
        elif token.value == "multiply" and len(arguments) == 2:
            if (
                arguments[0].unit == UNIT_DIMENSIONLESS
                and arguments[1].unit == UNIT_DIMENSIONLESS
            ):
                result_unit = UNIT_DIMENSIONLESS

        if token.value in {"add", "subtract"} and len(arguments) == 2:
            is_lit1 = (
                _numeric_literal(arguments[0].text) is not None
                or arguments[0].unit == UNIT_DIMENSIONLESS
            )
            is_lit2 = (
                _numeric_literal(arguments[1].text) is not None
                or arguments[1].unit == UNIT_DIMENSIONLESS
            )
            if is_lit1 and not is_lit2:
                result_unit = arguments[1].unit
            elif is_lit2 and not is_lit1:
                result_unit = arguments[0].unit
            elif arguments[0].unit:
                result_unit = arguments[0].unit
            elif arguments[1].unit:
                result_unit = arguments[1].unit
        parsed_result = _Parsed(
            f"{token.value}({','.join(argument.text for argument in arguments)})",
            result_unit,
            is_event=False,
        )
        return parsed_result

    def _check_bucket(self, arguments: Any, token: Any) -> None:
        """Validate bucket() argument shapes."""
        if token.value == "bucket":
            if len(arguments) > 4:
                raise _semantic_failure(
                    operator="bucket",
                    rule_code="SEMANTIC_BUCKET_SIGNATURE_MISMATCH",
                    message=(
                        f"Operator 'bucket' converts a continuous variable into discrete buckets "
                        f"(e.g. bucket(rank(x), 5) or bucket(rank(x), range='0,1,0.1')); "
                        f"received {len(arguments)} arguments. For conditional branching, use "
                        f"if_else(condition, true_val, false_val)."
                    ),
                    remediation="Use bucket(rank(x), 5) or replace with if_else(condition, true_val, false_val).",
                )
            if len(arguments) == 2:
                arg1_text = arguments[1].text.strip()
                is_num = _numeric_literal(arg1_text) is not None
                is_str = arg1_text.startswith('"') and arg1_text.endswith('"')
                if not is_num and not is_str:
                    raise _semantic_failure(
                        operator="bucket",
                        rule_code="SEMANTIC_BUCKET_BOUNDARY_TYPE",
                        message=(
                            "Operator 'bucket' requires a numeric bucket count or range string "
                            f"as its second argument, but received '{arguments[1].text}'."
                        ),
                        remediation=(
                            'Use a numeric literal such as bucket(rank(x), 5), a range string such as bucket(rank(x), "0, 1, 0.1"), '
                            "or use if_else for conditional branching."
                        ),
                    )
            elif len(arguments) in (3, 4):
                arg1_text = arguments[1].text.strip()
                is_num = _numeric_literal(arg1_text) is not None
                is_str = arg1_text.startswith('"') and arg1_text.endswith('"')
                arg2_bool = arguments[2].text.strip().lower() in {
                    "true",
                    "false",
                }
                arg3_bool = len(arguments) == 3 or arguments[
                    3
                ].text.strip().lower() in {"true", "false"}
                if not (is_num or is_str) or not arg2_bool or not arg3_bool:
                    raise _semantic_failure(
                        operator="bucket",
                        rule_code="SEMANTIC_BUCKET_SIGNATURE_MISMATCH",
                        message=(
                            f"Operator 'bucket' converts a continuous variable into discrete buckets "
                            f"(e.g. bucket(rank(x), 5) or bucket(rank(x), range='0,1,0.1')); "
                            f"received {len(arguments)} arguments. For conditional branching, use "
                            f"if_else(condition, true_val, false_val)."
                        ),
                        remediation="Use bucket(rank(x), 5) or replace with if_else(condition, true_val, false_val).",
                    )

    def _check_group_and_regression_arguments(self, arguments: Any, token: Any) -> None:
        """Validate group operator and ts_regression arguments."""
        if token.value in GROUP_OPERATORS:
            grp_idx = 2 if token.value == "group_mean" else 1
            if grp_idx < len(arguments):
                grp_arg = arguments[grp_idx]
                grp_field = _single_field(grp_arg.text)
                if grp_field is not None:
                    field_meta = self.metadata.get(
                        grp_field,
                        ("unknown", (), None, None, None, None, None),
                    )
                    field_type = str(field_meta[0] or "").strip().lower()
                    field_unit = str(field_meta[6] or "").strip().lower()
                    is_group = (
                        field_type in {"group", "classification"}
                        or "group" in field_unit
                        or grp_field in GROUP_FIELDS_ALLOWLIST
                    )
                    if not is_group:
                        raise _semantic_failure(
                            field=grp_field,
                            operator=token.value,
                            rule_code="SEMANTIC_INVALID_GROUPING_FIELD",
                            message=(
                                f"Operator '{token.value}' expects a valid group classification field "
                                f"(subindustry, industry, sector, market, exchange, country), "
                                f"but received continuous/matrix field '{grp_field}'."
                            ),
                            remediation=f"Change group parameter in {token.value}(x, group) to a valid classification field (e.g. subindustry, sector, industry).",
                        )

        # Strict ts_regression parameter validation:
        if token.value == "ts_regression" and len(arguments) >= 5:
            num_rettype = _numeric_literal(arguments[4].text)
            if num_rettype is not None and int(num_rettype) not in {
                0,
                1,
                2,
            }:
                raise _semantic_failure(
                    operator="ts_regression",
                    rule_code="SEMANTIC_TS_REGRESSION_INVALID_RETTYPE",
                    message=f"ts_regression rettype parameter must be 0 (residual), 1 (beta), or 2 (alpha); got {arguments[4].text}.",
                    remediation="Set rettype to 0 for residual, 1 for beta, or 2 for alpha.",
                )

        # Lookback / window / lag parameter validation:
        # Rolling windows and horizons must be strictly positive integers (> 0).
        if token.value == "ts_regression" and len(arguments) >= 4:
            lag_num = _numeric_literal(arguments[3].text)
            if lag_num is not None and lag_num < 0:
                raise _semantic_failure(
                    operator="ts_regression",
                    rule_code="SEMANTIC_TS_REGRESSION_INVALID_LAG",
                    message=f"ts_regression lag parameter must be a non-negative integer (>= 0); got {arguments[3].text}.",
                    remediation="Set ts_regression lag parameter to a non-negative integer (e.g. 0, 1, or 5), or omit lag to use default.",
                )

    def _check_lookback_arguments(self, arguments: Any, token: Any) -> None:
        """Validate lookback-window arguments of time-series operators."""
        lookback_arg_indices: list[int] = []
        if token.value in {"ts_regression", "ts_corr", "ts_covariance"}:
            lookback_arg_indices = [2]
        elif token.value in {
            "ts_backfill",
            "delay",
            "delta",
            "decay_linear",
            "jump_decay",
            "last_diff_value",
            "hump",
        }:
            lookback_arg_indices = [1]
        elif token.value == "group_backfill":
            lookback_arg_indices = [2]
        elif token.value in TS_OPERATORS:
            lookback_arg_indices = [1]

        for lb_idx in lookback_arg_indices:
            if lb_idx < len(arguments):
                num_val = _numeric_literal(arguments[lb_idx].text)
                if num_val is None:
                    raise _semantic_failure(
                        operator=token.value,
                        rule_code="LOOKBACK_MUST_BE_CONSTANT_SCALAR",
                        message=(
                            f"Operator '{token.value}' requires a constant scalar integer/numeric argument "
                            f"for lookback/threshold at argument {lb_idx + 1}, but received non-constant expression '{arguments[lb_idx].text}'."
                        ),
                        remediation=(
                            f"Pass a constant numeric literal (e.g. 10, 20, 60) as argument {lb_idx + 1} to '{token.value}'."
                        ),
                    )
                if num_val <= 0:
                    val_display = int(num_val) if num_val.is_integer() else num_val
                    raise _semantic_failure(
                        operator=token.value,
                        rule_code="SEMANTIC_LOOKBACK_POSITIVE_REQUIRED",
                        message=(
                            f"Operator '{token.value}' requires a positive integer (> 0) "
                            f"for lookback/window/lag parameter, but got {val_display}."
                        ),
                        remediation=(
                            "Ensure all rolling window, lookback, and lag parameters "
                            "are strictly positive integers (>= 1)."
                        ),
                    )

    def _check_conditional_and_delay_operators(
        self, arguments: Any, token: Any
    ) -> None:
        """Validate trade_when, time-series window and delay operators."""
        if token.value == "trade_when" and len(arguments) >= 3:
            exit_num = _numeric_literal(arguments[2].text)
            if exit_num is not None and exit_num > 0:
                val_display = int(exit_num) if exit_num.is_integer() else exit_num
                raise _semantic_failure(
                    operator="trade_when",
                    rule_code="SEMANTIC_TRADE_WHEN_INVALID_EXIT",
                    message=(
                        f"trade_when exit condition received positive numeric constant {val_display}. "
                        "In FASTEXPR, a positive constant evaluates to true (causing immediate NaN liquidation); "
                        "use -1 for indefinite hold or provide a boolean exit condition."
                    ),
                    remediation="Use -1 for indefinite hold or provide a boolean exit condition (e.g. less(close, open)).",
                )

        # Rich catalogs may describe horizon/delay and denominator contracts.
        # Missing metadata remains permissive for backward-compatible custom catalogs.
        if token.value in TS_OPERATORS and len(arguments) >= 2:
            h_idx = (
                2 if token.value in {"ts_corr", "ts_covariance", "ts_regression"} else 1
            )
            if h_idx < len(arguments):
                window = _numeric_literal(arguments[h_idx].text)
                if window is not None and window > 0:
                    source_field = _single_field(arguments[0].text)
                    if source_field is not None:
                        source_meta = self.metadata.get(
                            source_field,
                            ("unknown", (), None, None, None, None, None),
                        )
                        horizons = source_meta[1]
                        if horizons and int(window) not in set(horizons):
                            raise _semantic_failure(
                                field=source_field,
                                operator=token.value,
                                rule_code="SEMANTIC_HORIZON_UNSUPPORTED",
                                message=f"field '{source_field}' does not support horizon {int(window)}",
                                remediation=f"Use one of the catalog horizons: {', '.join(str(x) for x in horizons)}.",
                            )
        if token.value == "ts_delay" and len(arguments) >= 2:
            delay = _numeric_literal(arguments[1].text)
            source_field = _single_field(arguments[0].text)
            if delay is not None and source_field is not None:
                source_meta = self.metadata.get(
                    source_field,
                    ("unknown", (), None, None, None, None, None),
                )
                min_delay, max_delay = source_meta[2], source_meta[3]
                if (
                    min_delay is not None
                    and delay < min_delay
                    or max_delay is not None
                    and delay > max_delay
                ):
                    raise _semantic_failure(
                        field=source_field,
                        operator=token.value,
                        rule_code="SEMANTIC_DELAY_UNSUPPORTED",
                        message=f"field '{source_field}' does not support delay {int(delay)}",
                        remediation="Use a delay within the field's catalog min_delay/max_delay range.",
                    )
        if token.value == "divide" and len(arguments) >= 2:
            denominator = _single_field(arguments[1].text)
            if denominator is not None:
                denominator_meta = self.metadata.get(
                    denominator,
                    ("unknown", (), None, None, None, None, None),
                )
                if denominator_meta[5] is False:
                    raise _semantic_failure(
                        field=denominator,
                        operator=token.value,
                        rule_code="SEMANTIC_DENOMINATOR_UNSAFE",
                        message=f"field '{denominator}' is not approved as a denominator",
                        remediation="Use a catalog field marked denominator_safe or add a bounded epsilon guard.",
                    )
