from __future__ import annotations

from brain_research.graph.autonomous import autonomous_topology


def test_every_node_is_reachable_and_has_a_successor() -> None:
    nodes, edges = autonomous_topology()
    successors: dict[str, set[str]] = {}
    for source, target, _conditional in edges:
        successors.setdefault(source, set()).add(target)

    seen: set[str] = set()
    stack = ["__start__"]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(successors.get(node, ()))

    assert set(nodes) <= seen, f"unreachable nodes: {sorted(set(nodes) - seen)}"
    dead_ends = [name for name in nodes if not successors.get(name)]
    assert not dead_ends, f"nodes without outgoing edges: {dead_ends}"


def test_routed_edges_reference_declared_nodes() -> None:
    nodes, edges = autonomous_topology()
    known = set(nodes) | {"__start__", "__end__"}
    unknown = {t for _s, t, _c in edges if t not in known}
    assert not unknown, f"edges target undeclared nodes: {sorted(unknown)}"
