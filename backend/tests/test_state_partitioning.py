from typing import get_type_hints

from app.agent.state import CopilotState


def test_copilot_state_has_global_route_and_local_agent_partitions():
    fields = get_type_hints(CopilotState)
    assert {"route_decision", "route_locked", "current_phase", "step_state"}.issubset(fields)
    assert {"agent_local", "step_attempts", "domain_run_refs"}.issubset(fields)
    # Local state is a mapping keyed by agent/domain; it is not a second
    # unstructured conversation history in the global state.
    assert "dict" in str(fields["agent_local"])
