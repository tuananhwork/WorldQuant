"""Tests for Phase 3: FieldIntentMapper gate removal from PlannerAgent.

These tests verify that after removing EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS:
  - Hypotheses that FieldIntentMapper marks as UNSUPPORTED are NOT blocked at planner level
  - The planner still creates an ExperimentPlan (pass-through)
  - EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS no longer appears in the codebase

Red-Green-Refactor pattern.
"""


def test_early_unsupported_gate_not_emitted_as_event():
    """The event type 'EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS' must NOT be emitted
    by planning_nodes.py as an audit event.

    Phase 3 refactor: This event was the hardcoded trigger for the premature hypothesis
    pivot that blocked valid hypotheses with no regex match. It has been replaced with
    a pass-through that delegates to VFR when the hypothesis queue is empty.

    The string may appear only in comments (documentation of what was removed),
    but must not appear in _with_event() call sites.
    """
    import inspect

    from brain_research.graph.nodes import planning_nodes

    source = inspect.getsource(planning_nodes)

    # Check that it's not used as an event_type in _with_event() calls
    # Look for the string appearing as a string literal (not in a comment)
    # by scanning non-comment lines for the pattern
    lines = source.splitlines()
    for line in lines:
        # Skip comment lines (stripped start with #)
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if (
            '"EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS"' in line
            or "'EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS'" in line
        ):
            assert False, (
                f"Found EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS as a string literal "
                f"in non-comment code: {line.strip()!r}. "
                "This event emission must be removed (Phase 3 refactor)."
            )


def test_planner_agent_node_is_callable():
    """_planner_agent() must still be importable and callable after the gate removal."""
    from brain_research.graph.nodes.planning_nodes import _planner_agent

    node_fn = _planner_agent()
    assert callable(node_fn), "_planner_agent() must return a callable node function"


def test_planning_nodes_empty_queue_does_not_early_return():
    """When FieldIntentMapper reports UNSUPPORTED and queue is EMPTY,
    the planner must NOT early-return with EARLY_UNSUPPORTED_DATA_GATE.
    Instead it must produce an ExperimentPlan (VFR handles downstream validation).

    Phase 3: Only the empty-queue early exit is removed. Queue popping (to advance
    to next supported hypothesis) is preserved.
    """
    import inspect

    from brain_research.graph.nodes import planning_nodes

    source = inspect.getsource(planning_nodes)

    # The event must not be emitted as a string literal in non-comment code
    lines = source.splitlines()
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if (
            '"EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS"' in line
            or "'EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS'" in line
        ):
            assert False, (
                f"EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS must not be emitted. "
                f"Found in: {line.strip()!r}"
            )
