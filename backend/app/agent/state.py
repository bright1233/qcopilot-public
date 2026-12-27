from typing import Any, TypedDict


class CopilotState(TypedDict, total=False):
    request_id: str
    task_id: str
    conversation_id: str
    project_id: str
    user_id: str | None
    agent_run_id: str
    requested_mode: str
    effective_mode: str
    user_message: str
    selected_layer_ids: list[str]
    # Server-resolved descriptors for the selected project layers.  These are
    # intentionally kept separate from client supplied ids so workflow tools
    # never receive untrusted storage metadata from the browser.
    selected_layers: list[dict[str, Any]]
    client_context: dict[str, Any]
    route: dict[str, Any]
    route_decision: dict[str, Any]
    route_locked: bool
    execution_mode: str
    current_phase: str
    supervisor_decision: dict[str, Any]
    # Mutable per-agent scratch space is intentionally kept separate from the
    # durable global state.  It is bounded and may be discarded on recovery.
    agent_local: dict[str, dict[str, Any]]
    step_state: dict[str, str]
    step_attempts: dict[str, int]
    recovery_count: int
    domain_run_refs: list[dict[str, Any]]
    plan: dict[str, Any]
    validation: dict[str, Any]
    current_step_id: str
    step_results: dict[str, dict[str, Any]]
    tool_results: list[dict[str, Any]]
    final_answer: str
    status: str
    progress: int
    requires_confirmation: bool
    confirmed: bool
    resume: bool
    errors: list[str]
    event_batch: list[dict[str, Any]]
    # Memory is represented in the durable graph state by references and a
    # digest only.  The bounded context is rebuilt/validated on resume.
    memory_refs: list[dict[str, Any]]
    memory_digest: str
    memory_policy_version: str
    memory_load_status: str
