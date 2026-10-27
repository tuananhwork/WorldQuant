"""Import-direction guard: lower layers must not depend on higher ones."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "src" / "brain_research"

FORBIDDEN_IMPORTS: dict[str, set[str]] = {
    "domain": {
        "application",
        "adapters",
        "persistence",
        "graph",
        "agents",
        "api_routes",
    },
    "llm_contracts": {
        "application",
        "adapters",
        "persistence",
        "graph",
        "agents",
        "api_routes",
    },
    "persistence": {"adapters", "graph", "agents", "api_routes"},
    "adapters": {"graph", "agents", "api_routes"},
    "application": {"graph", "api_routes"},
}

# Composition root: builds and runs the compiled research graph.
ALLOWED_EXCEPTIONS: dict[str, set[str]] = {
    "application/service_run_once.py": {"graph"},
}


def _imported_layers(path: Path) -> set[str]:
    layers: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] == "brain_research" and len(parts) > 1:
                layers.add(parts[1])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "brain_research" and len(parts) > 1:
                    layers.add(parts[1])
    return layers


@pytest.mark.parametrize("layer", sorted(FORBIDDEN_IMPORTS))
def test_layer_does_not_import_higher_layers(layer: str) -> None:
    violations = [
        f"{path.relative_to(ROOT)} -> {sorted(bad)}"
        for path in (ROOT / layer).rglob("*.py")
        if (
            bad := _imported_layers(path)
            & FORBIDDEN_IMPORTS[layer]
            - ALLOWED_EXCEPTIONS.get(path.relative_to(ROOT).as_posix(), set())
        )
    ]
    assert not violations, "\n".join(violations)
