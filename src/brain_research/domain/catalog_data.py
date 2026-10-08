"""Comprehensive WorldQuant BRAIN Operator & Field Catalog definitions."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any


class DatasetCategory(str, Enum):
    FUNDAMENTAL_BASIC = "FUNDAMENTAL_BASIC"
    ANALYST_ESTIMATES = "ANALYST_ESTIMATES"
    FINANCIAL_RATIOS = "FINANCIAL_RATIOS"
    ESG_SUSTAINABILITY = "ESG_SUSTAINABILITY"
    NEWS_SENTIMENT = "NEWS_SENTIMENT"
    MICROSTRUCTURE_SHORT = "MICROSTRUCTURE_SHORT"
    PRICE_VOLUME = "PRICE_VOLUME"
    CLASSIFICATION = "CLASSIFICATION"
    MACRO_MARKET = "MACRO_MARKET"
    OPTIONS = "OPTIONS"


BRAIN_OPERATORS_CATALOG: list[dict[str, Any]] = [
    # Time Series Operators
    {
        "name": "ts_rank",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_rank(x, d)",
        "description": "Rank of current x relative to its past d days (0 to 1).",
        "example": "ts_rank(close, 20)",
    },
    {
        "name": "ts_mean",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_mean(x, d)",
        "description": "Rolling arithmetic average of x over the past d days.",
        "example": "ts_mean(returns, 10)",
    },
    {
        "name": "ts_sum",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_sum(x, d)",
        "description": "Rolling sum of x over the past d days.",
        "example": "ts_sum(volume, 5)",
    },
    {
        "name": "ts_std_dev",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_std_dev(x, d)",
        "description": "Rolling standard deviation of x over the past d days.",
        "example": "ts_std_dev(returns, 20)",
    },
    {
        "name": "ts_delta",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_delta(x, d)",
        "description": "Difference: x - ts_delay(x, d).",
        "example": "ts_delta(close, 5)",
    },
    {
        "name": "ts_delay",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_delay(x, d)",
        "description": "Value of x lagged by d days.",
        "example": "ts_delay(close, 1)",
    },
    {
        "name": "ts_min",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_min(x, d)",
        "description": "Minimum value of x over the past d days.",
        "example": "ts_min(low, 20)",
    },
    {
        "name": "ts_max",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_max(x, d)",
        "description": "Maximum value of x over the past d days.",
        "example": "ts_max(high, 20)",
    },
    {
        "name": "ts_argmin",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_argmin(x, d)",
        "description": "Day offset where x reached its minimum over past d days.",
        "example": "ts_argmin(close, 10)",
    },
    {
        "name": "ts_argmax",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_argmax(x, d)",
        "description": "Day offset where x reached its maximum over past d days.",
        "example": "ts_argmax(close, 10)",
    },
    {
        "name": "ts_decay_linear",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_decay_linear(x, d)",
        "description": "Linear weighted moving average of x over d days.",
        "example": "ts_decay_linear(close / open - 1, 10)",
    },
    {
        "name": "ts_decay_exp_window",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 3,
        "signature": "ts_decay_exp_window(x, d, factor)",
        "description": "Exponential moving average with window d and decay factor.",
        "example": "ts_decay_exp_window(returns, 20, 0.5)",
    },
    {
        "name": "ts_corr",
        "category": "Time Series",
        "min_args": 3,
        "max_args": 3,
        "signature": "ts_corr(x, y, d)",
        "description": "Rolling Pearson correlation between x and y over past d days.",
        "example": "ts_corr(close, volume, 20)",
    },
    {
        "name": "ts_covariance",
        "category": "Time Series",
        "min_args": 3,
        "max_args": 3,
        "signature": "ts_covariance(x, y, d)",
        "description": "Rolling covariance between x and y over past d days.",
        "example": "ts_covariance(returns, vwap, 30)",
    },
    {
        "name": "ts_product",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_product(x, d)",
        "description": "Cumulative product of x over past d days.",
        "example": "ts_product(1 + returns, 5)",
    },
    {
        "name": "ts_zscore",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_zscore(x, d)",
        "description": "Z-score: (x - ts_mean(x, d)) / ts_std_dev(x, d).",
        "example": "ts_zscore(close, 20)",
    },
    {
        "name": "ts_kurtosis",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_kurtosis(x, d)",
        "description": "Rolling kurtosis (tailedness) of x over past d days.",
        "example": "ts_kurtosis(returns, 60)",
    },
    {
        "name": "ts_skewness",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_skewness(x, d)",
        "description": "Rolling skewness (asymmetry) of x over past d days.",
        "example": "ts_skewness(returns, 60)",
    },
    {
        "name": "ts_av_diff",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_av_diff(x, d)",
        "description": "Difference from average: x - ts_mean(x, d).",
        "example": "ts_av_diff(close, 20)",
    },
    {
        "name": "ts_step",
        "category": "Time Series",
        "min_args": 1,
        "max_args": 1,
        "signature": "ts_step(d)",
        "description": "Discrete step function counter over time.",
        "example": "ts_step(1)",
    },
    {
        "name": "ts_theilsen",
        "category": "Time Series",
        "min_args": 3,
        "max_args": 3,
        "signature": "ts_theilsen(x, y, d)",
        "description": "Robust Theil-Sen regression estimator slope over d days.",
        "example": "ts_theilsen(close, volume, 30)",
    },
    {
        "name": "ts_regression",
        "category": "Time Series",
        "min_args": 3,
        "max_args": 5,
        "signature": "ts_regression(y, x, d, lag, rettype)",
        "description": "Rolling OLS linear regression of y on x over d days.",
        "example": "ts_regression(returns, adv20, 20, 0)",
    },
    # Cross-Sectional Operators
    {
        "name": "rank",
        "category": "Cross Sectional",
        "min_args": 1,
        "max_args": 1,
        "signature": "rank(x)",
        "description": "Cross-sectional percentile rank across universe (0 to 1).",
        "example": "rank(returns)",
    },
    {
        "name": "scale",
        "category": "Cross Sectional",
        "min_args": 1,
        "max_args": 1,
        "signature": "scale(x)",
        "description": "Rescales x such that sum(abs(x)) = 1.0.",
        "example": "scale(rank(close) - 0.5)",
    },
    {
        "name": "zscore",
        "category": "Cross Sectional",
        "min_args": 1,
        "max_args": 1,
        "signature": "zscore(x)",
        "description": "Cross-sectional normalization: (x - mean(x)) / std(x).",
        "example": "zscore(pe)",
    },
    {
        "name": "quantile",
        "category": "Cross Sectional",
        "min_args": 2,
        "max_args": 2,
        "signature": "quantile(x, buckets)",
        "description": "Discretizes x into equal quantiles across universe.",
        "example": "quantile(market_cap, 5)",
    },
    {
        "name": "normalize",
        "category": "Cross Sectional",
        "min_args": 1,
        "max_args": 1,
        "signature": "normalize(x)",
        "description": "Normalizes x to zero mean across universe.",
        "example": "normalize(roe)",
    },
    {
        "name": "winsorize",
        "category": "Cross Sectional",
        "min_args": 1,
        "max_args": 1,
        "signature": "winsorize(x)",
        "description": "Clips extreme outliers across universe.",
        "example": "winsorize(pe)",
    },
    {
        "name": "truncate",
        "category": "Cross Sectional",
        "min_args": 2,
        "max_args": 2,
        "signature": "truncate(x, max_percent)",
        "description": "Truncates percentiles to limit concentration.",
        "example": "truncate(volume, 0.02)",
    },
    {
        "name": "top",
        "category": "Cross Sectional",
        "min_args": 2,
        "max_args": 2,
        "signature": "top(x, n)",
        "description": "Boolean mask selecting the top n stocks sorted by x.",
        "example": "top(adv20, 500)",
    },
    {
        "name": "bottom",
        "category": "Cross Sectional",
        "min_args": 2,
        "max_args": 2,
        "signature": "bottom(x, n)",
        "description": "Boolean mask selecting the bottom n stocks sorted by x.",
        "example": "bottom(pe, 100)",
    },
    # Group Operators
    {
        "name": "group_rank",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_rank(x, group)",
        "description": "Percentile rank of x evaluated within industry/sector group.",
        "example": "group_rank(pe, subindustry)",
    },
    {
        "name": "group_neutralize",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_neutralize(x, group)",
        "description": "Demorphs x by subtracting group mean.",
        "example": "group_neutralize(rank(close), subindustry)",
    },
    {
        "name": "group_mean",
        "category": "Group",
        "min_args": 3,
        "max_args": 3,
        "signature": "group_mean(x, gross, group)",
        "description": "Computes weighted arithmetic mean of x within each group.",
        "example": "group_mean(roe, 1, sector)",
    },
    {
        "name": "group_median",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_median(x, group)",
        "description": "Computes median of x within each group.",
        "example": "group_median(pe, industry)",
    },
    {
        "name": "group_std_dev",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_std_dev(x, group)",
        "description": "Computes standard deviation of x within each group.",
        "example": "group_std_dev(returns, subindustry)",
    },
    {
        "name": "group_zscore",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_zscore(x, group)",
        "description": "Group Z-score: (x - mean) / std within group.",
        "example": "group_zscore(ebitda, sector)",
    },
    {
        "name": "group_scale",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_scale(x, group)",
        "description": "Scales values within group so sum(abs(w)) = 1.",
        "example": "group_scale(rank(returns), subindustry)",
    },
    {
        "name": "group_sum",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_sum(x, group)",
        "description": "Sum of x within each group.",
        "example": "group_sum(volume, sector)",
    },
    {
        "name": "group_max",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_max(x, group)",
        "description": "Maximum of x within each group.",
        "example": "group_max(market_cap, industry)",
    },
    {
        "name": "group_min",
        "category": "Group",
        "min_args": 2,
        "max_args": 2,
        "signature": "group_min(x, group)",
        "description": "Minimum of x within each group.",
        "example": "group_min(pe, subindustry)",
    },
    # Mathematical Operators
    {
        "name": "add",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "add(x, y)",
        "description": "Element-wise addition: x + y.",
        "example": "add(close, open)",
    },
    {
        "name": "subtract",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "subtract(x, y)",
        "description": "Element-wise subtraction: x - y.",
        "example": "subtract(high, low)",
    },
    {
        "name": "multiply",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "multiply(x, y)",
        "description": "Element-wise multiplication: x * y.",
        "example": "multiply(close, volume)",
    },
    {
        "name": "divide",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "divide(x, y)",
        "description": "Safe element-wise division: x / y.",
        "example": "divide(close, open)",
    },
    {
        "name": "abs",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "abs(x)",
        "description": "Absolute value: |x|.",
        "example": "abs(returns)",
    },
    {
        "name": "log",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "log(x)",
        "description": "Natural logarithm: ln(max(x, 1e-6)).",
        "example": "log(volume)",
    },
    {
        "name": "sign",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "sign(x)",
        "description": "Signum: 1 if x > 0, -1 if x < 0, 0 otherwise.",
        "example": "sign(returns)",
    },
    {
        "name": "signed_power",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "signed_power(x, y)",
        "description": "sign(x) * (|x| ** y).",
        "example": "signed_power(returns, 2)",
    },
    {
        "name": "power",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "power(x, y)",
        "description": "Raises x to power y.",
        "example": "power(rank(close), 2)",
    },
    {
        "name": "exp",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "exp(x)",
        "description": "Exponential function e ** x.",
        "example": "exp(-abs(returns))",
    },
    {
        "name": "sqrt",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "sqrt(x)",
        "description": "Square root of x: sqrt(max(x, 0)).",
        "example": "sqrt(volume)",
    },
    {
        "name": "max",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "max(x, y)",
        "description": "Element-wise maximum of x and y.",
        "example": "max(close, open)",
    },
    {
        "name": "min",
        "category": "Math",
        "min_args": 2,
        "max_args": 2,
        "signature": "min(x, y)",
        "description": "Element-wise minimum of x and y.",
        "example": "min(high, vwap)",
    },
    {
        "name": "floor",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "floor(x)",
        "description": "Rounds down to nearest integer.",
        "example": "floor(pe)",
    },
    {
        "name": "ceiling",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "ceiling(x)",
        "description": "Rounds up to nearest integer.",
        "example": "ceiling(adv20)",
    },
    {
        "name": "round",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "round(x)",
        "description": "Rounds to nearest integer.",
        "example": "round(rank(close) * 10)",
    },
    {
        "name": "clip",
        "category": "Math",
        "min_args": 3,
        "max_args": 3,
        "signature": "clip(x, low, high)",
        "description": "Clamps x within interval [low, high].",
        "example": "clip(pe, 5, 50)",
    },
    # Logical & Conditional Operators
    {
        "name": "if_else",
        "category": "Logical",
        "min_args": 3,
        "max_args": 3,
        "signature": "if_else(condition, true_expr, false_expr)",
        "description": "Returns x where cond is true, otherwise y.",
        "example": "if_else(returns > 0, 1, -1)",
    },
    {
        "name": "is_nan",
        "category": "Logical",
        "min_args": 1,
        "max_args": 1,
        "signature": "is_nan(x)",
        "description": "Returns 1 if x is NaN, 0 otherwise.",
        "example": "if_else(is_nan(pe), 0, pe)",
    },
    {
        "name": "is_finite",
        "category": "Logical",
        "min_args": 1,
        "max_args": 1,
        "signature": "is_finite(x)",
        "description": "Returns 1 if x is valid real number, 0 otherwise.",
        "example": "if_else(is_finite(close), close, 0)",
    },
    {
        "name": "equal",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "equal(x, y)",
        "description": "Returns 1 if x == y, else 0.",
        "example": "equal(subindustry, 101010)",
    },
    {
        "name": "greater",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "greater(x, y)",
        "description": "Returns 1 if x > y, else 0.",
        "example": "greater(close, open)",
    },
    {
        "name": "less",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "less(x, y)",
        "description": "Returns 1 if x < y, else 0.",
        "example": "less(pe, 15)",
    },
    # Vector & Purification Operators
    {
        "name": "vector_neut",
        "category": "Vector",
        "min_args": 2,
        "max_args": 2,
        "signature": "vector_neut(x, y)",
        "description": "Vector orthogonalization: strips component explained by y.",
        "example": "vector_neut(rank(close), rank(market_cap))",
    },
    {
        "name": "purify",
        "category": "Vector",
        "min_args": 1,
        "max_args": 1,
        "signature": "purify(x)",
        "description": "Replaces invalid numbers with neutral zero value.",
        "example": "purify(log(returns))",
    },
    {
        "name": "densify",
        "category": "Group",
        "min_args": 1,
        "max_args": 1,
        "signature": "densify(group)",
        "description": "Converts a grouping variable into dense consecutive integer IDs for group operations. Accepts only Group units (e.g. subindustry, sector, exchange).",
        "example": "densify(subindustry)",
        "input_units": ["Group"],
        "output_unit": "Group",
    },
    {
        "name": "trade_when",
        "category": "Transformational",
        "min_args": 3,
        "max_args": 3,
        "signature": "trade_when(trigger, alpha, exit)",
        "description": "Evaluate alpha on trigger condition; hold position when false; exit when exit condition is met (-1 for indefinite hold).",
        "example": "trade_when(greater(close, open), subtract(close, open), -1)",
    },
    {
        "name": "bucket",
        "category": "Transformational",
        "min_args": 1,
        "max_args": 4,
        "signature": "bucket(x, buckets)",
        "description": "Converts a continuous variable x into discrete buckets.",
        "example": "bucket(rank(close), 10)",
        "output_unit": "Group",
    },
    {
        "name": "reverse",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "reverse(x)",
        "description": "Unary negation of x (-x).",
        "example": "reverse(returns)",
    },
    {
        "name": "inverse",
        "category": "Math",
        "min_args": 1,
        "max_args": 1,
        "signature": "inverse(x)",
        "description": "Reciprocal 1 / x.",
        "example": "inverse(add(pe, 0.001))",
    },
    {
        "name": "ts_scale",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_scale(x, d)",
        "description": "Scales x over lookback window d such that sum of abs values is 1.",
        "example": "ts_scale(returns, 20)",
    },
    {
        "name": "ts_quantile",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 3,
        "signature": "ts_quantile(x, d)",
        "description": "Rolling quantile of x over past d days.",
        "example": "ts_quantile(close, 20)",
    },
    {
        "name": "ts_arg_min",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_arg_min(x, d)",
        "description": "Days since minimum value in window d.",
        "example": "ts_arg_min(low, 20)",
    },
    {
        "name": "ts_arg_max",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_arg_max(x, d)",
        "description": "Days since maximum value in window d.",
        "example": "ts_arg_max(high, 20)",
    },
    {
        "name": "kth_element",
        "category": "Time Series",
        "min_args": 3,
        "max_args": 3,
        "signature": "kth_element(x, d, k)",
        "description": "K-th ranked element of x in past d days.",
        "example": "kth_element(close, 20, 5)",
    },
    {
        "name": "ts_count_nans",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "ts_count_nans(x, d)",
        "description": "Count of NaN values in past d days.",
        "example": "ts_count_nans(returns, 20)",
    },
    {
        "name": "ts_backfill",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 3,
        "signature": "ts_backfill(x, d)",
        "description": "Fills back missing values over past d days.",
        "example": "ts_backfill(volume, 5)",
    },
    {
        "name": "group_backfill",
        "category": "Group",
        "min_args": 3,
        "max_args": 4,
        "signature": "group_backfill(x, group, d)",
        "description": "Backfill missing group values.",
        "example": "group_backfill(sales, subindustry, 5)",
    },
    {
        "name": "hump",
        "category": "Time Series",
        "min_args": 1,
        "max_args": 2,
        "signature": "hump(x, threshold)",
        "description": "Hump function smoothing.",
        "example": "hump(returns, 0.01)",
    },
    {
        "name": "last_diff_value",
        "category": "Time Series",
        "min_args": 2,
        "max_args": 2,
        "signature": "last_diff_value(x, d)",
        "description": "Last different value of x in past d days.",
        "example": "last_diff_value(close, 10)",
    },
    {
        "name": "days_from_last_change",
        "category": "Time Series",
        "min_args": 1,
        "max_args": 1,
        "signature": "days_from_last_change(x)",
        "description": "Days elapsed since last value change.",
        "example": "days_from_last_change(close)",
    },
    {
        "name": "vec_sum",
        "category": "Vector",
        "min_args": 1,
        "max_args": 1,
        "signature": "vec_sum(x)",
        "description": "Vector element sum.",
        "example": "vec_sum(returns)",
    },
    {
        "name": "vec_avg",
        "category": "Vector",
        "min_args": 1,
        "max_args": 1,
        "signature": "vec_avg(x)",
        "description": "Vector element average.",
        "example": "vec_avg(returns)",
    },
    {
        "name": "and",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "and(x, y)",
        "description": "Logical AND: 1 if both x and y are true, 0 otherwise.",
        "example": "and(greater(close, open), greater(volume, adv20))",
    },
    {
        "name": "or",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "or(x, y)",
        "description": "Logical OR: 1 if either x or y is true, 0 otherwise.",
        "example": "or(greater(returns, 0), less(pe, 15))",
    },
    {
        "name": "not",
        "category": "Logical",
        "min_args": 1,
        "max_args": 1,
        "signature": "not(x)",
        "description": "Logical NOT.",
        "example": "not(is_nan(pe))",
    },
    {
        "name": "not_equal",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "not_equal(x, y)",
        "description": "Returns 1 if x != y, else 0.",
        "example": "not_equal(subindustry, 0)",
    },
    {
        "name": "greater_equal",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "greater_equal(x, y)",
        "description": "Returns 1 if x >= y, else 0.",
        "example": "greater_equal(close, open)",
    },
    {
        "name": "less_equal",
        "category": "Logical",
        "min_args": 2,
        "max_args": 2,
        "signature": "less_equal(x, y)",
        "description": "Returns 1 if x <= y, else 0.",
        "example": "less_equal(pe, 20)",
    },
]

BRAIN_FIELDS_CATALOG: list[dict[str, Any]] = [
    # 1. FUNDAMENTAL_BASIC
    {
        "name": "sales",
        "field_name": "sales",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Total sales revenue",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "equity",
        "field_name": "equity",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Total shareholders equity",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "capex",
        "field_name": "capex",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Capital expenditures",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "assets",
        "field_name": "assets",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Total assets",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "inventory",
        "field_name": "inventory",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Total inventory",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "liabilities",
        "field_name": "liabilities",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Total liabilities",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "cashflow_op",
        "field_name": "cashflow_op",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Operating cash flow",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "net_income",
        "field_name": "net_income",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Net income",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "working_capital",
        "field_name": "working_capital",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Working capital",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "ebitda",
        "field_name": "ebitda",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "EBITDA earnings",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    # 2. ANALYST_ESTIMATES
    {
        "name": "est_eps",
        "field_name": "est_eps",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Consensus EPS estimate",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "est_sales",
        "field_name": "est_sales",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Consensus sales estimate",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "est_ebitda",
        "field_name": "est_ebitda",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Consensus EBITDA estimate",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "est_net_income",
        "field_name": "est_net_income",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Consensus Net Income estimate",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "est_recommendation",
        "field_name": "est_recommendation",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Analyst consensus recommendation rating",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "target_price",
        "field_name": "target_price",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Target price",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "target_price_mean",
        "field_name": "target_price_mean",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Consensus 12m target price mean",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "eps_estimate",
        "field_name": "eps_estimate",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "EPS estimate",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "recommendation_mean",
        "field_name": "recommendation_mean",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Mean analyst recommendation",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "eps_revisions",
        "field_name": "eps_revisions",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "EPS revisions count",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "rating_upgrade_ratio",
        "field_name": "rating_upgrade_ratio",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Analyst upgrade ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "eps_est_revision",
        "field_name": "eps_est_revision",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "30-day EPS revision score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    # 3. FINANCIAL_RATIOS
    {
        "name": "fnd_pe",
        "field_name": "fnd_pe",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Price-to-Earnings ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "fnd_pb",
        "field_name": "fnd_pb",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Price-to-Book ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "fnd_roe",
        "field_name": "fnd_roe",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Return on Equity ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "fnd_roa",
        "field_name": "fnd_roa",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Return on Assets ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "fnd_debt_to_equity",
        "field_name": "fnd_debt_to_equity",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Debt-to-Equity ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "fnd_current_ratio",
        "field_name": "fnd_current_ratio",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Current ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "pe",
        "field_name": "pe",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Trailing 12-month P/E ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "pb",
        "field_name": "pb",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Price-to-Book value ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "ps",
        "field_name": "ps",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Price-to-Sales revenue ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "ev_ebitda",
        "field_name": "ev_ebitda",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Enterprise Value to EBITDA",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "book_value",
        "field_name": "book_value",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Shareholder equity per share",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "dividend_yield",
        "field_name": "dividend_yield",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Indicated dividend yield",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "roe",
        "field_name": "roe",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Return on Equity: Net Income / Equity",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "roic",
        "field_name": "roic",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Return on Invested Capital",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "gross_margin",
        "field_name": "gross_margin",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Gross profit / total revenue",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "operating_margin",
        "field_name": "operating_margin",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Operating income / revenue",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "net_margin",
        "field_name": "net_margin",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Net income margin",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "fcf",
        "field_name": "fcf",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Free cash flow",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "asset_turnover",
        "field_name": "asset_turnover",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Total revenue / average assets",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "debt_equity",
        "field_name": "debt_equity",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Total debt to equity",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "current_ratio",
        "field_name": "current_ratio",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Current assets / liabilities",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    # 4. ESG_SUSTAINABILITY
    {
        "name": "esg_score",
        "field_name": "esg_score",
        "category": DatasetCategory.ESG_SUSTAINABILITY.value,
        "data_type": "matrix",
        "description": "Overall ESG rating score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "esg_environmental",
        "field_name": "esg_environmental",
        "category": DatasetCategory.ESG_SUSTAINABILITY.value,
        "data_type": "matrix",
        "description": "ESG environmental sub-score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "esg_social",
        "field_name": "esg_social",
        "category": DatasetCategory.ESG_SUSTAINABILITY.value,
        "data_type": "matrix",
        "description": "ESG social sub-score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "esg_governance",
        "field_name": "esg_governance",
        "category": DatasetCategory.ESG_SUSTAINABILITY.value,
        "data_type": "matrix",
        "description": "ESG governance sub-score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    # 5. NEWS_SENTIMENT
    {
        "name": "sent_buzz",
        "field_name": "sent_buzz",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "News buzz intensity score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "sent_sentiment_score",
        "field_name": "sent_sentiment_score",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "NLP news sentiment score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "news_volume",
        "field_name": "news_volume",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "Daily news article volume",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "sentiment_score",
        "field_name": "sentiment_score",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "NLP sentiment score",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "news_count",
        "field_name": "news_count",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "Daily media mention count",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    # 6. MICROSTRUCTURE_SHORT
    {
        "name": "short_interest",
        "field_name": "short_interest",
        "category": DatasetCategory.MICROSTRUCTURE_SHORT.value,
        "data_type": "matrix",
        "description": "Short interest ratio / volume",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "borrow_fee",
        "field_name": "borrow_fee",
        "category": DatasetCategory.MICROSTRUCTURE_SHORT.value,
        "data_type": "matrix",
        "description": "Stock borrow fee rate",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "turnover_ratio",
        "field_name": "turnover_ratio",
        "category": DatasetCategory.MICROSTRUCTURE_SHORT.value,
        "data_type": "matrix",
        "description": "Share turnover ratio",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "illiquidity",
        "field_name": "illiquidity",
        "category": DatasetCategory.MICROSTRUCTURE_SHORT.value,
        "data_type": "matrix",
        "description": "Amihud illiquidity indicator",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    # 7. OPTIONS
    {
        "name": "iv_skew",
        "field_name": "iv_skew",
        "category": DatasetCategory.OPTIONS.value,
        "data_type": "matrix",
        "description": "30-day implied volatility skew (put IV minus call IV)",
        "unit": "dimensionless",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "implied_volatility_call_30",
        "field_name": "implied_volatility_call_30",
        "category": DatasetCategory.OPTIONS.value,
        "data_type": "matrix",
        "description": "30-day at-the-money call implied volatility",
        "unit": "dimensionless",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "implied_volatility_put_30",
        "field_name": "implied_volatility_put_30",
        "category": DatasetCategory.OPTIONS.value,
        "data_type": "matrix",
        "description": "30-day at-the-money put implied volatility",
        "unit": "dimensionless",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "call_breakeven",
        "field_name": "call_breakeven",
        "category": DatasetCategory.OPTIONS.value,
        "data_type": "matrix",
        "description": "Breakeven stock price implied by 30-day call options",
        "unit": "price",
        "recommended_operators": ["divide", "subtract", "ts_mean"],
    },
    {
        "name": "put_call_ratio",
        "field_name": "put_call_ratio",
        "category": DatasetCategory.OPTIONS.value,
        "data_type": "matrix",
        "description": "Put-to-call trading volume ratio",
        "unit": "dimensionless",
        "recommended_operators": ["group_rank", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "option_volume",
        "field_name": "option_volume",
        "category": DatasetCategory.OPTIONS.value,
        "data_type": "matrix",
        "description": "Total option contracts traded daily",
        "unit": "volume",
        "recommended_operators": ["divide", "ts_mean", "ts_decay_linear"],
    },
    # Price & Volume Core
    {
        "name": "close",
        "field_name": "close",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Adjusted closing price",
        "recommended_operators": ["ts_decay_linear", "ts_delta", "ts_rank"],
    },
    {
        "name": "open",
        "field_name": "open",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Adjusted opening price",
        "recommended_operators": ["ts_decay_linear", "ts_delta"],
    },
    {
        "name": "high",
        "field_name": "high",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Intraday high price",
        "recommended_operators": ["ts_max", "ts_decay_linear"],
    },
    {
        "name": "low",
        "field_name": "low",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Intraday low price",
        "recommended_operators": ["ts_min", "ts_decay_linear"],
    },
    {
        "name": "volume",
        "field_name": "volume",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Daily traded share volume",
        "recommended_operators": ["ts_rank", "ts_mean", "ts_decay_linear"],
    },
    {
        "name": "vwap",
        "field_name": "vwap",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Volume-weighted average price",
        "recommended_operators": ["ts_decay_linear", "group_neutralize"],
    },
    {
        "name": "returns",
        "field_name": "returns",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Daily total return",
        "recommended_operators": ["ts_std_dev", "ts_zscore", "ts_decay_linear"],
    },
    {
        "name": "adv20",
        "field_name": "adv20",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Average daily dollar volume 20d",
        "recommended_operators": ["ts_rank", "group_rank"],
    },
    {
        "name": "adv60",
        "field_name": "adv60",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Average daily dollar volume 60d",
        "recommended_operators": ["ts_rank", "group_rank"],
    },
    {
        "name": "turnover",
        "field_name": "turnover",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Daily share turnover ratio",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "cap",
        "field_name": "cap",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Total market capitalization",
        "recommended_operators": ["group_rank", "group_neutralize"],
    },
    {
        "name": "sharesout",
        "field_name": "sharesout",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Total shares outstanding",
        "recommended_operators": ["group_rank"],
    },
    # Classification & Grouping
    {
        "name": "subindustry",
        "field_name": "subindustry",
        "category": DatasetCategory.CLASSIFICATION.value,
        "data_type": "group",
        "description": "GICS Sub-industry identifier",
        "recommended_operators": ["group_neutralize", "group_rank"],
    },
    {
        "name": "industry",
        "field_name": "industry",
        "category": DatasetCategory.CLASSIFICATION.value,
        "data_type": "group",
        "description": "GICS Industry code",
        "recommended_operators": ["group_neutralize", "group_rank"],
    },
    {
        "name": "sector",
        "field_name": "sector",
        "category": DatasetCategory.CLASSIFICATION.value,
        "data_type": "group",
        "description": "GICS Sector code",
        "recommended_operators": ["group_neutralize", "group_rank"],
    },
    {
        "name": "country",
        "field_name": "country",
        "category": DatasetCategory.CLASSIFICATION.value,
        "data_type": "group",
        "description": "Country code",
        "recommended_operators": ["group_neutralize"],
    },
    {
        "name": "exchange",
        "field_name": "exchange",
        "category": DatasetCategory.CLASSIFICATION.value,
        "data_type": "group",
        "description": "Listing exchange code",
        "recommended_operators": ["group_neutralize"],
    },
    {
        "name": "market",
        "field_name": "market",
        "category": DatasetCategory.CLASSIFICATION.value,
        "data_type": "group",
        "description": "Target investment universe region",
        "recommended_operators": ["group_neutralize"],
    },
    # Macro & Market
    {
        "name": "market_cap",
        "field_name": "market_cap",
        "category": DatasetCategory.MACRO_MARKET.value,
        "data_type": "matrix",
        "description": "Market capitalization",
        "recommended_operators": ["group_rank", "group_neutralize"],
    },
    {
        "name": "beta",
        "field_name": "beta",
        "category": DatasetCategory.MACRO_MARKET.value,
        "data_type": "matrix",
        "description": "Market beta",
        "recommended_operators": ["group_rank", "ts_zscore"],
    },
    {
        "name": "ebit",
        "field_name": "ebit",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "EBIT operating profit",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "eps",
        "field_name": "eps",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Earnings per share",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "gross_profit",
        "field_name": "gross_profit",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Gross profit",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "operating_income",
        "field_name": "operating_income",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Operating income",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "retained_earnings",
        "field_name": "retained_earnings",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Retained earnings",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "debt",
        "field_name": "debt",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Total debt",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "cash",
        "field_name": "cash",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Cash and cash equivalents",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "interest_expense",
        "field_name": "interest_expense",
        "category": DatasetCategory.FUNDAMENTAL_BASIC.value,
        "data_type": "matrix",
        "description": "Interest expense",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "dividend",
        "field_name": "dividend",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Dividend per share",
        "recommended_operators": ["group_rank"],
    },
    {
        "name": "split",
        "field_name": "split",
        "category": DatasetCategory.PRICE_VOLUME.value,
        "data_type": "matrix",
        "description": "Stock split ratio",
        "recommended_operators": ["group_rank"],
    },
    {
        "name": "free_cash_flow",
        "field_name": "free_cash_flow",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Free cash flow",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "bookvalue",
        "field_name": "bookvalue",
        "category": DatasetCategory.FINANCIAL_RATIOS.value,
        "data_type": "matrix",
        "description": "Book value per share",
        "recommended_operators": ["group_rank", "ts_decay_linear"],
    },
    {
        "name": "min_net_income_guidance",
        "field_name": "min_net_income_guidance",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Minimum net income guidance provided by management/analysts",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "dimensionless",
    },
    {
        "name": "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
        "field_name": "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Analyst detailed EPS mean estimate",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "dimensionless",
    },
    {
        "name": "scl12_sentiment",
        "field_name": "scl12_sentiment",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "Social/news sentiment score",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "dimensionless",
    },
    {
        "name": "sales_estimate_average",
        "field_name": "sales_estimate_average",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Consensus average sales estimate in USD",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "currency_usd",
    },
    {
        "name": "sales_estimate_count_2",
        "field_name": "sales_estimate_count_2",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Sales estimate analyst count",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "dimensionless",
    },
    {
        "name": "snt_buzz_bfl",
        "field_name": "snt_buzz_bfl",
        "category": DatasetCategory.NEWS_SENTIMENT.value,
        "data_type": "matrix",
        "description": "News buzz sentiment indicator",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "dimensionless",
    },
    {
        "name": "anl4_fs_detail_estimates_basic_af_v4_nd_eps_number",
        "field_name": "anl4_fs_detail_estimates_basic_af_v4_nd_eps_number",
        "category": DatasetCategory.ANALYST_ESTIMATES.value,
        "data_type": "matrix",
        "description": "Analyst detailed EPS estimate count",
        "recommended_operators": ["group_rank", "ts_zscore"],
        "unit": "dimensionless",
    },
]


def get_all_catalog_operators() -> list[dict[str, Any]]:
    return BRAIN_OPERATORS_CATALOG


TOPIC_CLUSTERS: dict[str, list[str]] = {
    "QUALITY_PROFITABILITY": [
        "sales",
        "equity",
        "assets",
        "operating_income",
        "cogs",
        "capex",
        "ebitda",
        "net_income",
        "cash_flow_from_operations",
        "close",
        "open",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "subindustry",
        "industry",
        "sector",
    ],
    "quality_profitability": [
        "sales",
        "equity",
        "assets",
        "operating_income",
        "cogs",
        "capex",
        "ebitda",
        "net_income",
        "cash_flow_from_operations",
        "close",
        "open",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "subindustry",
        "industry",
        "sector",
    ],
    "FUNDAMENTAL_VALUATION": [
        "sales",
        "equity",
        "assets",
        "liabilities",
        "debt",
        "ebitda",
        "cashflow_op",
        "operating_income",
        "capex",
        "cap",
        "close",
        "open",
        "volume",
        "vwap",
        "returns",
        "subindustry",
        "industry",
        "sector",
    ],
    "fundamental_valuation": [
        "sales",
        "equity",
        "assets",
        "liabilities",
        "debt",
        "ebitda",
        "cashflow_op",
        "operating_income",
        "capex",
        "cap",
        "close",
        "open",
        "volume",
        "vwap",
        "returns",
        "subindustry",
        "industry",
        "sector",
    ],
    "PRICE_MOMENTUM_REVERSAL": [
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "adv60",
        "turnover",
        "cap",
        "subindustry",
        "industry",
        "sector",
    ],
    "price_momentum_reversal": [
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "adv60",
        "turnover",
        "cap",
        "subindustry",
        "industry",
        "sector",
    ],
    "VOLUME_LIQUIDITY": [
        "volume",
        "adv20",
        "adv60",
        "turnover",
        "close",
        "open",
        "vwap",
        "returns",
        "cap",
        "subindustry",
        "industry",
        "sector",
    ],
    "volume_liquidity": [
        "volume",
        "adv20",
        "adv60",
        "turnover",
        "close",
        "open",
        "vwap",
        "returns",
        "cap",
        "subindustry",
        "industry",
        "sector",
    ],
    "VOLATILITY_RISK": [
        "returns",
        "close",
        "high",
        "low",
        "volume",
        "adv20",
        "cap",
        "subindustry",
        "industry",
        "sector",
    ],
    "volatility_risk": [
        "returns",
        "close",
        "high",
        "low",
        "volume",
        "adv20",
        "cap",
        "subindustry",
        "industry",
        "sector",
    ],
    "MACRO_CROSS_ASSET": [
        "sales",
        "equity",
        "assets",
        "debt",
        "close",
        "open",
        "volume",
        "vwap",
        "returns",
        "subindustry",
        "industry",
        "sector",
    ],
    "macro_cross_asset": [
        "sales",
        "equity",
        "assets",
        "debt",
        "close",
        "open",
        "volume",
        "vwap",
        "returns",
        "subindustry",
        "industry",
        "sector",
    ],
    "price_volume": [
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "adv60",
        "turnover",
    ],
    "fundamental_basic": [
        "sales",
        "equity",
        "capex",
        "assets",
        "inventory",
        "liabilities",
        "cashflow_op",
        "net_income",
        "working_capital",
        "ebitda",
    ],
    "fundamental_ratios": [
        "assets",
        "liabilities",
        "equity",
        "cashflow_op",
        "ebitda",
        "sales",
        "capex",
        "retained_earnings",
        "working_capital",
        "fnd_pe",
        "fnd_pb",
        "fnd_roe",
        "fnd_roa",
        "fnd_debt_to_equity",
        "fnd_current_ratio",
        "pe",
        "pb",
        "roe",
        "roic",
    ],
    "analyst_estimates": [
        "est_eps",
        "est_sales",
        "est_ebitda",
        "est_net_income",
        "est_recommendation",
        "target_price",
        "eps_estimate",
        "recommendation_mean",
        "eps_revisions",
    ],
    "analyst_sentiment": [
        "target_price",
        "eps_estimate",
        "recommendation_mean",
        "eps_revisions",
        "est_eps",
        "sent_sentiment_score",
    ],
    "financial_ratios": [
        "fnd_pe",
        "fnd_pb",
        "fnd_roe",
        "fnd_roa",
        "fnd_debt_to_equity",
        "fnd_current_ratio",
        "pe",
        "pb",
        "roe",
        "roic",
    ],
    "esg_sustainability": [
        "esg_score",
        "esg_environmental",
        "esg_social",
        "esg_governance",
    ],
    "news_sentiment": [
        "sent_buzz",
        "sent_sentiment_score",
        "news_volume",
        "sentiment_score",
        "news_count",
    ],
    "microstructure_short": [
        "short_interest",
        "borrow_fee",
        "turnover_ratio",
        "illiquidity",
    ],
    "macro_market": ["market_cap", "sector", "industry", "subindustry", "beta"],
}


def get_catalog_subset(topic: str | None = None, limit: int = 50) -> list[str]:
    """Return a reduced subset of catalog fields filtered by topic cluster or defaults up to limit."""
    if topic:
        topic_key = topic.lower().strip()
        if topic_key in TOPIC_CLUSTERS:
            return TOPIC_CLUSTERS[topic_key][:limit]
        for key, fields in TOPIC_CLUSTERS.items():
            if topic_key in key or key in topic_key:
                return fields[:limit]

    combined: list[str] = []
    for fields in TOPIC_CLUSTERS.values():
        for f in fields:
            if f not in combined:
                combined.append(f)
    return combined[:limit]


def get_all_catalog_fields() -> list[dict[str, Any]]:
    return BRAIN_FIELDS_CATALOG


def infer_field_frequency(name: str) -> str:
    """Heuristically infer data update frequency and noise profile from bare field name tokens."""
    low = name.lower().strip()
    words = set(re.split(r"[^a-zA-Z0-9]+", low))

    quarterly_keywords = {
        "quarterly",
        "eps",
        "fnd6",
        "fnd",
        "saleq",
        "balance",
        "cashflow",
        "asset",
        "income",
        "debt",
        "inventory",
        "accrual",
        "roe",
        "roa",
        "margin",
        "equity",
        "liability",
        "operating_cash",
        "cptmfmq",
        "working_capital",
        "capital",
    }
    if quarterly_keywords.intersection(words) or any(
        k in low
        for k in (
            "quarterly",
            "saleq",
            "eps_value",
            "cptmfmq",
            "working_capital",
            "capital",
        )
    ):
        return "quarterly"

    sentiment_keywords = {
        "snt",
        "social",
        "news",
        "sentiment",
        "buzz",
        "tweet",
        "media",
    }
    if sentiment_keywords.intersection(words) or any(
        k in low for k in ("snt_", "social_value")
    ):
        return "daily_high_noise"

    price_volume_keywords = {
        "returns",
        "close",
        "volume",
        "adv",
        "open",
        "high",
        "low",
        "vwap",
        "price",
        "trades",
    }
    if price_volume_keywords.intersection(words) or any(
        k in low for k in ("adv20", "adv10", "adv30", "adv60")
    ):
        return "daily_market"

    return "daily_matrix"


def infer_field_nature(name: str, category: str = "", data_type: str = "") -> str:
    """Heuristically infer economic data nature (flow vs stock, market daily, options, etc.)."""
    low = name.lower().strip()
    cat_upper = str(getattr(category, "value", category) or "").upper()
    data_type_clean = str(data_type or "").strip().lower()
    words = set(re.split(r"[^a-zA-Z0-9]+", low))

    # 0. Vector Fields
    if data_type_clean == "vector":
        return "VECTOR_AGGREGATE"

    # 1. Group / Classification
    if (
        cat_upper in {"CLASSIFICATION", "GROUP"}
        or data_type_clean in {"group", "classification"}
        or low in {
            "country",
            "exchange",
            "sector",
            "industry",
            "subindustry",
            "market",
            "currency",
        }
    ):
        return "GROUP_CLASSIFICATION"

    # 2. Options & Volatility
    if cat_upper == "OPTIONS" or any(
        k in words
        for k in ("iv", "call", "put", "skew", "volatility", "smile", "implied")
    ):
        return "OPTIONS_IMPLIED_VOLATILITY"

    # 3. News & Sentiment
    if (
        cat_upper == "NEWS_SENTIMENT"
        or any(
            k in words
            for k in ("snt", "social", "news", "sentiment", "buzz", "tweet", "media")
        )
        or any(k in low for k in ("snt_", "social_value"))
    ):
        return "DAILY_HIGH_NOISE"

    # 4. Analyst Estimates
    if cat_upper == "ANALYST_ESTIMATES" or any(
        k in words
        for k in (
            "estimate",
            "recommendation",
            "target",
            "analyst",
            "revisions",
            "consensus",
            "target_price",
        )
    ):
        return "POINT_IN_TIME_ESTIMATE"

    # 5. Financial Ratios
    if cat_upper == "FINANCIAL_RATIOS" or any(
        k in words
        for k in ("fscore", "ratio", "margin", "roe", "roa", "roic", "spread")
    ):
        return "FINANCIAL_RATIO"

    # 6. Fundamental Flows (Income Statement / Cash Flow Statement)
    flow_keywords = {
        "sales",
        "revenue",
        "income",
        "profit",
        "ebit",
        "ebitda",
        "cashflow",
        "operating_cash",
        "capex",
        "expenditure",
        "earnings",
        "eps",
        "cptmfmq",
        "quarterly",
        "saleq",
        "fnd6",
        "net_income",
        "gross_profit",
        "interest_expense",
        "dividend_paid",
        "free_cash_flow",
    }
    if (
        "operating_cash" in low
        or "cashflow" in low
        or "free_cash" in low
        or flow_keywords.intersection(words)
        or any(
            k in low
            for k in (
                "sales",
                "revenue",
                "operating_cash",
                "net_income",
                "capex",
                "earnings",
                "eps_value",
            )
        )
    ):
        return "FLOW_QUARTERLY"

    # Fundamental Stocks (Balance Sheet Point-in-Time)
    stock_keywords = {
        "assets",
        "asset",
        "equity",
        "debt",
        "liabilities",
        "liability",
        "working_capital",
        "capital",
        "inventory",
        "cash",
        "shares",
        "shares_out",
        "retained_earnings",
        "book_value",
        "invested_capital",
    }
    if stock_keywords.intersection(words) or any(
        k in low for k in ("working_capital", "assets", "equity", "debt", "inventory")
    ):
        return "POINT_IN_TIME_STOCK"

    # 7. Price & Volume
    if cat_upper == "PRICE_VOLUME" or any(
        k in words
        for k in (
            "price",
            "volume",
            "high",
            "low",
            "open",
            "close",
            "vwap",
            "adv",
            "returns",
            "turnover",
            "trades",
        )
    ):
        return "MARKET_DAILY"

    if cat_upper == "FUNDAMENTAL_BASIC":
        return "FLOW_QUARTERLY"

    return "MARKET_DAILY"


def infer_field_handling_hint(
    name: str, category: str = "", nature: str = "", data_type: str = ""
) -> str:
    """Generate safe preprocessing and denominator hygiene hints based on field nature."""
    if not nature:
        nature = infer_field_nature(name, category, data_type)

    if nature == "VECTOR_AGGREGATE":
        return "Vector data; aggregate into a continuous matrix series using vec_avg(x) or vec_sum(x) before applying time-series or cross-sectional operators"
    elif nature == "FLOW_QUARTERLY":
        return "Apply ts_backfill for sparse quarterly reporting; normalize by scale denominator or cross-sectional rank"
    elif nature == "POINT_IN_TIME_STOCK":
        return "Apply ts_backfill for point-in-time balance sheet reporting; suitable as scale denominator"
    elif nature in ("OPTIONS_IMPLIED_VOLATILITY", "OPTIONS_MARKET"):
        return "Smooth daily implied volatility surface; normalize cross-sectionally or protect ratio denominator"
    elif nature == "DAILY_HIGH_NOISE":
        return "Apply rolling average smoothing to suppress noise; normalize with rank or group_zscore"
    elif nature == "POINT_IN_TIME_ESTIMATE":
        return "Measure revision momentum with ts_delta or ts_zscore; normalize by scale denominator"
    elif nature == "GROUP_CLASSIFICATION":
        return "Use as classification identifier in group_rank, group_neutralize, or group_mean"
    elif nature == "FINANCIAL_RATIO":
        return "Pre-computed ratio; apply cross-sectional rank or time-series standardization"
    elif nature == "MARKET_DAILY":
        return "Smooth daily noise with ts_decay_linear or ts_mean; normalize cross-sectionally with rank or group_rank"
    else:
        return "Normalize cross-sectionally or protect scale denominator"


def infer_field_metadata(name: str) -> tuple[str, str, str]:
    """Heuristically infer (category, data_type, description) from bare field name tokens.

    Ensures zero 'unknown' fields reach LLM prompts and eliminates hallucinations.
    """
    low = name.lower().strip()
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", low) if w]

    # 1. Classifications & Groups
    if any(
        k in words or low == k
        for k in (
            "country",
            "exchange",
            "sector",
            "industry",
            "subindustry",
            "market",
            "currency",
        )
    ):
        readable = " ".join(words).capitalize()
        return "CLASSIFICATION", "group", f"{readable} grouping code"

    # 2. Options & Volatility
    if any(
        k in words
        for k in ("iv", "call", "put", "skew", "volatility", "smile", "implied")
    ):
        readable = " ".join(words).replace("iv", "implied volatility").capitalize()
        return "OPTIONS", "matrix", readable

    # 3. Analyst Estimates & Recommendations
    if any(
        k in words
        for k in (
            "estimate",
            "recommendation",
            "target",
            "analyst",
            "revisions",
            "consensus",
        )
    ):
        readable = " ".join(words).capitalize()
        return "ANALYST_ESTIMATES", "matrix", readable

    # 4. Financial Ratios & Derived Performance
    if any(
        k in words
        for k in (
            "fscore",
            "ratio",
            "margin",
            "roe",
            "roa",
            "roic",
            "derivative",
            "spread",
            "yield",
        )
    ):
        readable = " ".join(words).capitalize()
        return "FINANCIAL_RATIOS", "matrix", readable

    # 5. Price & Volume
    if any(
        k in words
        for k in (
            "price",
            "volume",
            "high",
            "low",
            "open",
            "close",
            "vwap",
            "adv",
            "returns",
            "turnover",
            "split",
            "dividend",
        )
    ):
        readable = " ".join(words).capitalize()
        return "PRICE_VOLUME", "matrix", readable

    # 6. Fundamental Basic
    if any(
        k in words
        for k in (
            "capex",
            "capital",
            "expenditure",
            "working",
            "debt",
            "equity",
            "assets",
            "liabilities",
            "cash",
            "cashflow",
            "earnings",
            "ebitda",
            "ebit",
            "sales",
            "revenue",
            "income",
            "profit",
            "inventory",
            "retained",
            "interest",
        )
    ):
        readable = " ".join(words).capitalize()
        return "FUNDAMENTAL_BASIC", "matrix", readable

    # Fallback to FUNDAMENTAL_BASIC for financial fields, or OTHER
    readable = " ".join(words).capitalize()
    return "FUNDAMENTAL_BASIC", "matrix", f"{readable} financial indicator"


THEME_CATEGORY_MAPPING: dict[str, dict[str, list[str]]] = {
    "SHORT_INTEREST": {
        "categories": ["OPTION", "PRICE_VOLUME"],
        "keywords": [
            "short_interest_ratio",
            "shares_sold_short",
            "put_call_ratio",
            "options_skew",
            "days_to_cover",
        ],
    },
    "SENTIMENT": {
        "categories": ["NEWS", "SOCIAL_MEDIA"],
        "keywords": [],
    },
    "ESG_SUSTAINABILITY": {
        "categories": ["NEWS", "FUNDAMENTAL"],
        "keywords": [],
    },
    "MARKET_MICROSTRUCTURE": {
        "categories": ["PRICE_VOLUME", "OPTION"],
        "keywords": [],
    },
    "ANALYST_CONSENSUS": {
        "categories": ["ANALYST"],
        "keywords": [],
    },
    "ANALYST_ESTIMATES": {
        "categories": ["ANALYST"],
        "keywords": [],
    },
    "PRICE_VOLUME": {
        "categories": ["PRICE_VOLUME"],
        "keywords": [],
    },
    "PRICE_MOMENTUM_REVERSAL": {
        "categories": ["PRICE_VOLUME"],
        "keywords": [],
    },
    "FUNDAMENTAL_VALUATION": {
        "categories": ["FUNDAMENTAL"],
        "keywords": [],
    },
    "FUNDAMENTAL_BASIC": {
        "categories": ["FUNDAMENTAL"],
        "keywords": [],
    },
}


CATEGORY_ALIASES: dict[str, str] = {
    "analyst": "Analyst",
    "analyst_estimates": "Analyst",
    "analyst_consensus": "Analyst",
    "news": "News",
    "news_sentiment": "News",
    "sentiment": "News",
    "social_media": "News",
    "price_volume": "Price Volume",
    "price": "Price Volume",
    "volume": "Price Volume",
    "technical": "Price Volume",
    "microstructure": "Microstructure",
    "liquidity": "Liquidity",
    "fundamental": "Fundamental",
    "balance_sheet": "Fundamental",
    "cash_flow": "Fundamental",
    "financial_ratios": "Fundamental",
    "valuation": "Fundamental",
    "option": "Option",
    "options": "Option",
    "volatility": "Volatility",
    "model": "Model",
}


def normalize_category_alias(
    raw_category: str, valid_categories: list[str] | None = None
) -> str:
    """Normalize abstract category terms to physical catalog category names."""
    if not raw_category or not str(raw_category).strip():
        return str(raw_category or "")
    raw_str = str(raw_category).strip()
    key = re.sub(r"[^a-z0-9]+", "_", raw_str.lower()).strip("_")

    if valid_categories:
        valid_by_key = {
            re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_"): c
            for c in valid_categories
            if str(c).strip()
        }
        if key in valid_by_key:
            return valid_by_key[key]

    if key in CATEGORY_ALIASES:
        aliased = CATEGORY_ALIASES[key]
        if valid_categories:
            aliased_key = re.sub(r"[^a-z0-9]+", "_", aliased.lower()).strip("_")
            valid_by_key = {
                re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_"): c
                for c in valid_categories
                if str(c).strip()
            }
            if aliased_key in valid_by_key:
                return valid_by_key[aliased_key]
        return aliased

    return raw_str


def normalize_category_list(
    categories: list[str] | None, valid_categories: list[str] | None = None
) -> list[str]:
    """Normalize a list of categories to unique physical category names."""
    if not categories:
        return []
    result: list[str] = []
    for cat in categories:
        norm = normalize_category_alias(cat, valid_categories)
        if norm and norm not in result:
            result.append(norm)
    return result


def is_valid_alpha_matrix_field(
    field_meta: Any,
    min_coverage: float = 0.65,
    max_delay: int | None = None,
) -> bool:
    """Universal Schema-Driven Field Validator (ADR-182).

    Evaluates fields cleanly based on catalog schema attributes (data_type, is_event,
    coverage, delay) instead of fragile string prefixes/regexes.
    """
    if field_meta is None:
        return False

    # 1. Reject event-type fields
    if getattr(field_meta, "is_event", False) is True:
        return False
    data_type = str(getattr(field_meta, "data_type", "") or "").lower().strip()
    if data_type in ("event", "event_type", "event-type", "vector", "group", "classification"):
        return False

    # 2. Check cross-sectional coverage
    cov = getattr(field_meta, "coverage", None)
    if cov is not None:
        try:
            f_name = str(getattr(field_meta, "name", "") or "").lower().strip()
            from brain_research.application.context_compiler import (
                CANONICAL_FUNDAMENTAL_FIELDS,
            )
            eff_cov = (
                0.90
                if f_name in CANONICAL_FUNDAMENTAL_FIELDS and float(cov) >= 0.50
                else float(cov)
            )
            if eff_cov < min_coverage:
                return False
        except (ValueError, TypeError):
            pass

    # 3. Check delay if max_delay specified
    if max_delay is not None:
        del_val = getattr(field_meta, "delay", None)
        if del_val is not None:
            try:
                if int(del_val) > max_delay:
                    return False
            except (ValueError, TypeError):
                pass

    return True

