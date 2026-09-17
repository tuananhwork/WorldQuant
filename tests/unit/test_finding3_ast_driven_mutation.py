"""Unit tests for Finding 3: Zero Sample Alpha Hardcoding in candidate mutation/remediation."""

from pathlib import Path


def test_no_hardcoded_formula_templates_in_alpha_agent():
    """Verify that alpha_agent.py contains NO hardcoded formula template strings
    like f"ts_decay_linear(group_neutralize(group_rank(...), subindustry), 4)".
    """
    alpha_agent_path = Path("src/brain_research/agents/alpha_agent.py")
    assert alpha_agent_path.exists()
    content = alpha_agent_path.read_text(encoding="utf-8")

    forbidden_templates = [
        "ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 4)",
        "ts_decay_linear(group_neutralize(group_rank({expression}, subindustry), subindustry), 4)",
        "ts_decay_linear(group_neutralize(group_rank({ratio_core}, subindustry), subindustry), 4)",
        "group_neutralize(group_rank({ratio_core}, subindustry), subindustry)",
        "group_neutralize(group_rank({core_expr}, subindustry), subindustry)",
    ]

    for template in forbidden_templates:
        assert template not in content, f"Found hardcoded formula template in alpha_agent.py: {template}"
