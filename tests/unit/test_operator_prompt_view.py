"""Prompt signatures follow the official operator definitions in a form the validator accepts.

The prompt used locally built signatures that disagreed with ``data/operators/operators.json``
(``hump(x, threshold=0.01)``, ``quantile(x, buckets)``, ``group_mean(x, gross, group)``,
``bucket(x, buckets=5)``) and showed keyword arguments the system prompt forbids. Optional
numeric parameters are now bracketed and positional; string or boolean ones, which the
validator cannot express, end the signature so later positions never shift.
"""

from __future__ import annotations

import re

import pytest

from brain_research.domain.alpha_default_catalog import CatalogOperator
from brain_research.domain.operator_prompt_view import (
    prompt_description,
    prompt_signature,
)
from brain_research.llm_contracts.refinement.prompts import (
    build_syntax_repair_user_prompt,
)
from brain_research.llm_contracts.refinement.schemas import SyntaxRepairInput


def _op(
    name: str, definition: str, max_args: int = 16, **kw: object
) -> CatalogOperator:
    return CatalogOperator(name=name, definition=definition, max_args=max_args, **kw)


@pytest.mark.parametrize(
    ("name", "definition", "expected"),
    [
        ("hump", "hump(x, hump = 0.01)", "hump(x, [hump])"),
        ("group_mean", "group_mean(x, weight, group)", "group_mean(x, weight, group)"),
        ("quantile", "quantile(x, driver = gaussian, sigma = 1.0)", "quantile(x)"),
        ("normalize", "normalize(x, useStd = false, limit = 0.0)", "normalize(x)"),
        ("ts_backfill", "ts_backfill(x,lookback = d, k=1)", "ts_backfill(x, d, [k])"),
        (
            "bucket",
            "bucket(rank(x), range=“0, 1, 0.1”, skipBoth=False, NaNGroup=False)",
            "bucket(rank(x))",
        ),
        (
            "multiply",
            "multiply(x ,y, ... , filter=false), x * y",
            "multiply(x, y, ...)",
        ),
    ],
)
def test_official_definitions_become_positional_signatures(
    name: str, definition: str, expected: str
) -> None:
    assert prompt_signature(_op(name, definition)) == expected


def test_no_rendered_signature_carries_a_keyword_argument() -> None:
    sig = prompt_signature(
        _op("ts_regression", "ts_regression(y, x, d, lag = 0, rettype = 0)")
    )

    assert "=" not in sig
    assert sig == "ts_regression(y, x, d, [lag], [rettype])"


def test_infix_definitions_keep_the_functional_signature() -> None:
    op = _op("greater", "input1 > input2", signature="greater(x, y)")

    assert prompt_signature(op) == "greater(x, y)"


def test_descriptions_are_one_bounded_sentence() -> None:
    op = _op(
        "hump",
        "hump(x, hump = 0.01)",
        description="Limits amount and magnitude of changes in input. " + "More " * 80,
    )

    text = prompt_description(op)
    assert text == "Limits amount and magnitude of changes in input."


def test_syntax_repair_receives_the_signatures_of_the_operators_it_must_fix() -> None:
    prompt = build_syntax_repair_user_prompt(
        SyntaxRepairInput(
            broken_expression="hump(rank(close), 0.01, 3)",
            syntax_error_message="ARITY_MISMATCH: hump expects 1..2 arguments",
            operator_signatures={"hump": "hump(x, [hump]): Limits changes in input."},
        )
    )

    assert re.search(r"^- hump\(x, \[hump\]\)", prompt, flags=re.M)
