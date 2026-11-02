"""Operator signatures and one-line semantics for LLM prompts, from the official definitions.

The official ``definition`` (``data/operators/operators.json``) names optional parameters as
keyword defaults (``hump(x, hump = 0.01)``), while the FASTEXPR validator accepts positional
arguments only and no string literals. The prompt view therefore shows required parameters
positionally, optional numeric parameters in brackets (passed positionally, in order), and
omits optional string or boolean parameters that the validator cannot express.
"""

from __future__ import annotations

import re
from typing import Any

__all__ = ["operator_reference", "prompt_description", "prompt_signature"]

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
_MAX_DESCRIPTION_CHARS = 140
# The validator accepts these operators with one argument only (live preflight rejections).
_SINGLE_ARGUMENT = frozenset({"winsorize", "scale"})


def _attr(op: Any, name: str) -> Any:
    return op.get(name) if isinstance(op, dict) else getattr(op, name, None)


def _official_call(name: str, definition: str) -> list[str] | None:
    """Argument tokens of ``name(...)`` in the official definition, or None if absent."""
    match = re.search(rf"\b{re.escape(name)}\s*\(", definition)
    if match is None:
        return None
    depth, start = 1, match.end()
    for index in range(start, len(definition)):
        char = definition[index]
        depth += char == "("
        depth -= char == ")"
        if depth == 0:
            body = re.sub(r"[\"“”][^\"“”]*[\"“”]", "'s'", definition[start:index])
            body = re.sub(r"\s*\.\.\.?\s*", ", ...", body).replace(", , ...", ", ...")
            return [part.strip() for part in body.split(",") if part.strip()]
    return None


def _render_arguments(tokens: list[str], max_args: int | None) -> list[str] | None:
    rendered: list[str] = []
    for token in tokens:
        if token in ("...", ".."):
            rendered.append("...")
            continue
        if "=" in token:
            key, _, default = (part.strip() for part in token.partition("="))
            if re.fullmatch(r"[a-z]", default):
                rendered.append(default)  # lookback = d: a required positional d
                continue
            if _IDENT.match(key) and _NUMBER.match(default):
                rendered.append(f"[{key}]")
                continue
            # A string or boolean default cannot be written; later optional parameters
            # would shift position, so the signature stops here.
            break
        if not (_IDENT.match(token) or re.match(r"^[a-z_]+\(\w+\)$", token)):
            return None  # e.g. ts_step(1): keep the local signature
        rendered.append(token)
    positional = [a for a in rendered if a != "..."]
    if max_args is not None and "..." not in rendered and len(positional) > max_args:
        return None
    return rendered


def prompt_signature(op: Any) -> str:
    """Positional signature of ``op`` for prompts (official definition first)."""
    name = str(_attr(op, "name") or "")
    if name in _SINGLE_ARGUMENT:
        return f"{name}(x)"
    definition = str(_attr(op, "definition") or "").split("\n")[0]
    tokens = _official_call(name, definition) if definition else None
    max_args = _attr(op, "max_args")
    arguments = _render_arguments(tokens, max_args) if tokens is not None else None
    if arguments is not None:
        return f"{name}({', '.join(arguments)})"
    local = _attr(op, "signature")
    return str(local).strip() if local else f"{name}(...)"


def prompt_description(op: Any) -> str | None:
    """First sentence of the official description, bounded; None when there is none."""
    text = " ".join(str(_attr(op, "description") or "").split())
    if not text:
        return None
    sentence = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    if len(sentence) > _MAX_DESCRIPTION_CHARS:
        sentence = sentence[: _MAX_DESCRIPTION_CHARS - 3].rstrip() + "..."
    return sentence


def operator_reference(catalog: Any, names: list[str]) -> dict[str, str]:
    """``name -> "signature: description"`` for the catalog operators in ``names``."""
    op_map = getattr(catalog, "operator_map", None) or {}
    out: dict[str, str] = {}
    for name in names:
        op = op_map.get(name)
        if op is None:
            continue
        description = prompt_description(op)
        signature = prompt_signature(op)
        out[name] = f"{signature}: {description}" if description else signature
    return out
