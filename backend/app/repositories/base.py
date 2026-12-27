from __future__ import annotations

from typing import Any, Protocol


class AgentRepository(Protocol):
    """Storage contract consumed by the Agent and Copilot services."""

    def create_task(self, project_id: str, task_type: str, message: str, **kwargs: Any) -> dict: ...

    def get_task(self, task_id: str) -> dict | None: ...

    def list_tasks(self, user_id: str | None = None) -> list[dict]: ...

    def update_task(self, task_id: str, **changes: Any) -> dict | None: ...

    def renew_task_lease(self, task_id: str) -> bool: ...

    def cancel_task(self, task_id: str) -> dict | None: ...

    def record_event(self, task_id: str, event_type: str, data: dict[str, Any]) -> int: ...

    def list_events(self, task_id: str, after_sequence: int = 0) -> list[dict]: ...

    def save_agent_run(self, task_id: str, state: dict[str, Any], status: str) -> str: ...

    def load_agent_run(self, task_id: str) -> dict[str, Any] | None: ...

    def request_confirmation(self, task_id: str, plan: dict[str, Any]) -> dict: ...

    def resolve_confirmation(
        self,
        task_id: str,
        confirmation_id: str | None,
        decision: str,
        comment: str = "",
    ) -> dict | None: ...

    def log_llm_call(self, payload: dict[str, Any]) -> None: ...

    def record_tool_call(self, payload: dict[str, Any]) -> None: ...

    def record_agent_trace(self, payload: dict[str, Any]) -> None: ...

    def list_agent_traces(
        self,
        *,
        project_id: str,
        task_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> list[dict[str, Any]]: ...

    def count_agent_traces(self, *, project_id: str, task_id: str | None = None) -> int: ...

    def summarize_agent_traces(
        self, *, project_id: str, task_id: str | None = None
    ) -> dict[str, int]: ...

    def list_messages(self, conversation_id: str) -> list[dict]: ...

    def list_tasks_for_conversation(
        self, conversation_id: str, user_id: str | None = None
    ) -> list[dict]: ...

    def add_message(
        self,
        conversation_id: str,
        task_id: str,
        role: str,
        message_type: str,
        content: str = "",
        payload: dict[str, Any] | None = None,
        source_event_id: str | None = None,
    ) -> dict: ...

    def claim_conversation_title(self, conversation_id: str) -> bool: ...

    def list_conversations(
        self,
        project_id: str,
        user_id: str | None = None,
        *,
        include_archived: bool = False,
        keyword: str | None = None,
    ) -> list[dict]: ...

    def get_conversation(self, conversation_id: str, user_id: str | None = None) -> dict | None: ...

    def create_conversation(
        self, project_id: str, user_id: str, title: str = "新对话", mode: str = "auto"
    ) -> dict: ...

    def update_conversation(
        self,
        conversation_id: str,
        changes: dict[str, Any],
        user_id: str | None = None,
    ) -> dict | None: ...
