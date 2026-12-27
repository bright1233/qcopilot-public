from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.mocks import data


class MockRepository:
    def __init__(self) -> None:
        self.tasks: dict[str, dict] = {}
        self.messages: dict[str, list[dict]] = {}
        self.conversations: dict[str, dict[str, Any]] = {}
        self.events: dict[str, list[dict]] = {}
        self.agent_runs: dict[str, dict[str, Any]] = {}
        self.confirmations: dict[str, dict] = {}
        self.llm_logs: list[dict] = []
        self.tool_calls: list[dict] = []
        self.agent_traces: list[dict] = []
        self.auth_sessions: dict[str, dict[str, Any]] = {}

    def list_projects(
        self,
        keyword: str | None = None,
        project_ids: list[str] | None = None,
        *,
        project_type: str | None = None,
        status: str | None = None,
    ) -> list[dict]:
        items = data.clone(data.PROJECTS)
        return [
            item
            for item in items
            if (not keyword or keyword.lower() in f"{item['name']} {item['description']}".lower())
            and (project_ids is None or item["id"] in project_ids)
            and (not project_type or item.get("type") == project_type.strip())
            and (not status or item.get("status") == status.strip())
        ]

    def get_project(self, project_id: str) -> dict | None:
        return next((item for item in data.clone(data.PROJECTS) if item["id"] == project_id), None)

    def list_project_ids_for_user(self, user_id: str) -> list[str]:
        del user_id
        return [item["id"] for item in data.clone(data.PROJECTS)]

    def get_project_member_role(self, *, user_id: str, project_id: str) -> str | None:
        if not any(item["id"] == project_id for item in data.clone(data.PROJECTS)):
            return None
        return "owner" if user_id == "user_admin" else "member"

    def list_project_members(self, project_id: str) -> list[dict[str, Any]]:
        if not any(item["id"] == project_id for item in data.clone(data.PROJECTS)):
            return []
        return [
            {
                "user_id": item["id"],
                "name": item["name"],
                "email": item["email"],
                "role": "owner" if item["id"] == "user_admin" else "member",
            }
            for item in data.clone(data.USERS)
        ]

    def upsert_project_member(
        self, project_id: str, user_id: str, role: str
    ) -> dict[str, Any] | None:
        user = self.get_user(user_id)
        if user is None or self.get_project(project_id) is None:
            return None
        return {
            "user_id": user_id,
            "name": user["name"],
            "email": user["email"],
            "role": role,
        }

    def remove_project_member(self, project_id: str, user_id: str) -> bool:
        return self.get_project(project_id) is not None and user_id != "user_admin"

    def get_layers(self, project_id: str) -> dict:
        return {"groups": data.clone(data.LAYER_GROUPS), "project_id": project_id}

    def update_layer(self, project_id: str, layer_id: str, changes: dict) -> dict | None:
        del project_id
        for group in data.LAYER_GROUPS:
            for layer in group["children"]:
                if layer["id"] != layer_id:
                    continue
                if changes.get("visible") is not None:
                    layer["visible"] = bool(changes["visible"])
                if changes.get("opacity") is not None:
                    layer["opacity"] = float(changes["opacity"])
                return data.clone(layer)
        return None

    def list_data(
        self,
        keyword: str | None,
        asset_type: str | None,
        source: str | None,
        project_id: str | None,
        status: str | None,
    ) -> list[dict]:
        items = data.clone(data.DATA_ASSETS)
        checks = [
            lambda item: not keyword or keyword.lower() in item["name"].lower(),
            lambda item: not asset_type or item["type"] == asset_type,
            lambda item: not source or item["source"] == source,
            lambda item: not project_id or item.get("project_id") == project_id,
            lambda item: not status or item["status"] == status,
        ]
        selected = [item for item in items if all(check(item) for check in checks)]
        for item in selected:
            item.update(
                {
                    "is_demo": True,
                    "seed_version": "mock-repository-v1",
                    "source_type": "mock",
                    "source_description": "仅开发/演示数据，未连接真实数据源",
                }
            )
        return selected

    def data_summary(self, project_ids: list[str] | None = None) -> dict:
        if project_ids is None:
            return data.clone(data.DATA_SUMMARY)
        items = [
            item for item in data.clone(data.DATA_ASSETS) if item.get("project_id") in project_ids
        ]
        counts = {"vector": 0, "raster": 0, "file": 0, "service": 0}
        for item in items:
            asset_type = {
                "矢量图层": "vector",
                "栅格图层": "raster",
                "文件": "file",
                "服务": "service",
            }.get(str(item.get("type", "")), str(item.get("type", "")).lower())
            if asset_type in counts:
                counts[asset_type] += 1
        return {
            "total": len(items),
            "vector": counts["vector"],
            "raster": counts["raster"],
            "files": counts["file"],
            "services": counts["service"],
        }

    def get_data(self, asset_id: str) -> dict | None:
        item = next((item for item in data.clone(data.DATA_ASSETS) if item["id"] == asset_id), None)
        if item is not None:
            item.update(
                {
                    "is_demo": True,
                    "seed_version": "mock-repository-v1",
                    "source_type": "mock",
                    "source_description": "仅开发/演示数据，未连接真实数据源",
                }
            )
        return item

    def create_project(self, payload: dict) -> dict:
        item = {
            "id": f"project_{uuid4().hex[:12]}",
            "name": payload["name"],
            "description": payload.get("description", ""),
            "type": payload.get("type", "找矿预测"),
            "status": "active",
            "updated_at": datetime.now(UTC).isoformat(),
            "member_count": 0,
            "color": payload.get("color", "#2f80ed"),
        }
        data.PROJECTS.append(item)
        return item.copy()

    def update_project(self, project_id: str, changes: dict) -> dict | None:
        item = next((item for item in data.PROJECTS if item["id"] == project_id), None)
        if item is None:
            return None
        item.update({key: value for key, value in changes.items() if value is not None})
        item["updated_at"] = datetime.now(UTC).isoformat()
        return item.copy()

    def archive_project(self, project_id: str) -> dict | None:
        return self.update_project(project_id, {"status": "archived"})

    def create_data(self, payload: dict) -> dict:
        item = {
            "id": f"asset_{uuid4().hex[:12]}",
            "name": payload["name"],
            "type": payload["type"],
            "source": payload["source"],
            "project": next(
                (
                    project["name"]
                    for project in data.PROJECTS
                    if project["id"] == payload["project_id"]
                ),
                "—",
            ),
            "project_id": payload["project_id"],
            "crs": payload.get("crs", "—"),
            "updated_at": datetime.now(UTC).isoformat(),
            "owner": "admin",
            "status": "已发布",
            "tags": payload.get("tags", []),
            "size": "—",
        }
        data.DATA_ASSETS.append(item)
        return item.copy()

    def update_data(self, asset_id: str, changes: dict) -> dict | None:
        item = next((item for item in data.DATA_ASSETS if item["id"] == asset_id), None)
        if item is None:
            return None
        file_metadata = changes.pop("file_metadata", None)
        if isinstance(file_metadata, dict):
            item.update(file_metadata)
        item.update({key: value for key, value in changes.items() if value is not None})
        item["updated_at"] = datetime.now(UTC).isoformat()
        return item.copy()

    def delete_data(self, asset_id: str) -> bool:
        before = len(data.DATA_ASSETS)
        data.DATA_ASSETS[:] = [item for item in data.DATA_ASSETS if item["id"] != asset_id]
        return len(data.DATA_ASSETS) != before

    def list_data_sources(self) -> list[dict]:
        from app.data_query.catalog import data_source_catalog

        return data_source_catalog.list()

    def get_data_source(self, source_id: str) -> dict | None:
        return next((item for item in self.list_data_sources() if item["id"] == source_id), None)

    def create_data_source(self, payload: dict) -> dict:
        from app.data_query.catalog import data_source_catalog

        return data_source_catalog.upsert(
            source_id=f"source_{uuid4().hex[:12]}",
            name=payload["name"],
            connection_ref=payload["connection_ref"],
            project_scope=payload.get("project_scope", []),
            source_type=payload["type"],
            read_only=payload.get("read_only", True),
        )

    def update_data_source(self, source_id: str, changes: dict) -> dict | None:
        current = self.get_data_source(source_id)
        if current is None:
            return None
        from app.data_query.catalog import data_source_catalog

        return data_source_catalog.upsert(
            source_id=source_id,
            name=changes.get("name", current["name"]),
            connection_ref=changes.get("connection_ref", "stage4-local"),
            project_scope=changes.get("project_scope", current.get("project_scope", [])),
            source_type=changes.get("type", "postgresql_postgis"),
            read_only=changes.get("read_only", current.get("read_only", True)),
        )

    def delete_data_source(self, source_id: str) -> bool:
        raise NotImplementedError("data source deletion requires PostgreSQL persistence")

    def list_users(self) -> list[dict]:
        return data.clone(data.USERS)

    def get_user(self, user_id: str) -> dict | None:
        return next((item for item in data.clone(data.USERS) if item["id"] == user_id), None)

    def get_user_auth(self, identifier: str) -> dict | None:
        user = next(
            (
                item
                for item in data.clone(data.USERS)
                if identifier in {item["id"], item["name"], item["email"]}
            ),
            None,
        )
        if user is None:
            return None
        return {
            **user,
            "status": "enabled" if user["status"] == "启用" else "disabled",
            "password_hash": None,
        }

    def touch_user_login(self, user_id: str, when: datetime | None = None) -> None:
        del user_id, when

    def create_auth_session(
        self,
        user_id: str,
        session_id: str,
        refresh_token_hash: str,
        expires_at: datetime,
    ) -> None:
        now = datetime.now(UTC)
        self.auth_sessions[session_id] = {
            "id": session_id,
            "user_id": user_id,
            "refresh_token_hash": refresh_token_hash,
            "created_at": now,
            "last_used_at": now,
            "expires_at": expires_at,
            "revoked_at": None,
        }

    def get_auth_session_by_hash(self, refresh_token_hash: str) -> dict | None:
        return next(
            (
                item.copy()
                for item in self.auth_sessions.values()
                if item["refresh_token_hash"] == refresh_token_hash
            ),
            None,
        )

    def get_auth_session(self, session_id: str) -> dict | None:
        item = self.auth_sessions.get(session_id)
        return item.copy() if item else None

    def touch_auth_session(self, session_id: str, when: datetime | None = None) -> None:
        if session_id in self.auth_sessions:
            self.auth_sessions[session_id]["last_used_at"] = when or datetime.now(UTC)

    def revoke_auth_session(self, session_id: str, when: datetime | None = None) -> None:
        if session_id in self.auth_sessions:
            self.auth_sessions[session_id]["revoked_at"] = when or datetime.now(UTC)

    def update_user_password(self, user_id: str, password_hash: str) -> bool:
        del password_hash
        return self.get_user(user_id) is not None

    def create_user(self, payload: dict) -> dict:
        item = {
            "id": f"user_{uuid4().hex[:12]}",
            "name": payload["name"],
            "email": payload["email"],
            "role": payload["role"],
            "status": "启用" if payload.get("status", "enabled") == "enabled" else "禁用",
            "last_login": "—",
        }
        data.USERS.append(item)
        return item.copy()

    def update_user(self, user_id: str, changes: dict) -> dict | None:
        return self.update_user_as(user_id, changes)

    def update_user_as(
        self, user_id: str, changes: dict, *, actor_user_id: str | None = None
    ) -> dict | None:
        item = next((item for item in data.USERS if item["id"] == user_id), None)
        if item is None:
            return None
        next_role = str(changes.get("role", item.get("role", "")))
        next_status = str(changes.get("status", "enabled"))
        if actor_user_id == user_id and (
            next_status != "enabled" or not self._is_admin_role(next_role)
        ):
            raise ValueError("当前登录用户不能停用或降级自己的账号")
        if self._is_admin_role(str(item.get("role", ""))) and (
            next_status != "enabled" or not self._is_admin_role(next_role)
        ) and self._enabled_admin_count() <= 1:
            raise ValueError("系统至少需要保留一名启用状态的系统管理员")
        if "status" in changes:
            changes["status"] = "启用" if changes["status"] == "enabled" else "禁用"
        item.update({key: value for key, value in changes.items() if value is not None})
        return item.copy()

    def archive_user(self, user_id: str, *, actor_user_id: str | None = None) -> dict | None:
        if actor_user_id and actor_user_id == user_id:
            raise ValueError("当前登录用户不能停用自己的账号")
        return self.update_user_as(user_id, {"status": "disabled"}, actor_user_id=actor_user_id)

    @staticmethod
    def _is_admin_role(role: str) -> bool:
        if role in {"admin", "administrator", "系统管理员", "role_admin"}:
            return True
        item = next(
            (
                role_item
                for role_item in data.ROLES
                if role_item.get("id") == role or role_item.get("name") == role
            ),
            None,
        )
        return bool(item and "*" in set(item.get("permissions", [])))

    def _enabled_admin_count(self) -> int:
        return sum(
            1
            for item in data.USERS
            if item.get("status") in {"启用", "enabled"}
            and self._is_admin_role(str(item.get("role", "")))
        )

    def list_roles(self) -> list[dict]:
        return data.clone(data.ROLES)

    def get_role(self, role_id: str) -> dict | None:
        return next((item for item in data.clone(data.ROLES) if item["id"] == role_id), None)

    def create_role(self, payload: dict) -> dict:
        item = {
            "id": f"role_{uuid4().hex[:12]}",
            "name": payload["name"],
            "description": payload.get("description", ""),
            "users": 0,
            "permissions": payload.get("permissions", []),
        }
        data.ROLES.append(item)
        return item.copy()

    def update_role(self, role_id: str, changes: dict) -> dict | None:
        return self.update_role_as(role_id, changes)

    def update_role_as(
        self, role_id: str, changes: dict, *, actor_user_id: str | None = None
    ) -> dict | None:
        del actor_user_id
        item = next((item for item in data.ROLES if item["id"] == role_id), None)
        if item is None:
            return None
        next_permissions = changes.get("permissions", item.get("permissions", []))
        current_is_admin = self._is_admin_role(
            str(item.get("id", ""))
        ) or self._is_admin_role(str(item.get("name", "")))
        next_is_admin = (
            item.get("id") in {"admin", "administrator", "role_admin"}
            or item.get("name") in {"admin", "administrator", "系统管理员"}
            or "*" in set(next_permissions)
        )
        if current_is_admin and not next_is_admin:
            assigned_enabled = sum(
                1
                for user in data.USERS
                if user.get("status") in {"启用", "enabled"}
                and user.get("role") in {item.get("id"), item.get("name")}
            )
            if self._enabled_admin_count() <= assigned_enabled:
                raise ValueError("系统至少需要保留一名启用状态的系统管理员")
        item.update({key: value for key, value in changes.items() if value is not None})
        return item.copy()

    def delete_role(self, role_id: str) -> bool | None:
        item = next((item for item in data.ROLES if item["id"] == role_id), None)
        if item is None:
            return None
        if item.get("id") == "role_admin" or item.get("name") == "系统管理员":
            raise ValueError("系统管理员角色不能删除")
        if item.get("users", 0):
            raise ValueError("角色仍被用户引用，不能删除")
        data.ROLES.remove(item)
        return True

    def record_governance_audit(self, **_: object) -> None:
        return None

    def list_knowledge(self, project_id: str | None = None) -> list[dict]:
        if project_id and project_id != "project_001":
            return []
        return data.clone(data.KNOWLEDGE_BASES)

    def get_knowledge(self, knowledge_id: str) -> dict | None:
        return next(
            (item for item in data.clone(data.KNOWLEDGE_BASES) if item["id"] == knowledge_id), None
        )

    def list_documents(self, knowledge_id: str) -> list[dict]:
        if self.get_knowledge(knowledge_id) is None:
            return []
        return data.clone(data.KNOWLEDGE_DOCUMENTS)

    def list_workflows(self) -> list[dict]:
        return data.clone(data.WORKFLOWS)

    def get_workflow(self, workflow_id: str) -> dict | None:
        return next(
            (item for item in data.clone(data.WORKFLOWS) if item["id"] == workflow_id), None
        )

    def list_reports(self) -> list[dict]:
        return data.clone(data.REPORTS)

    def list_report_templates(self) -> list[dict]:
        return data.clone(data.REPORT_TEMPLATES)

    def get_report(self, report_id: str) -> dict | None:
        return next((item for item in data.clone(data.REPORTS) if item["id"] == report_id), None)

    def list_mcp_servers(self) -> list[dict]:
        return data.clone(data.MCP_SERVERS)

    def get_mcp_server(self, server_id: str) -> dict | None:
        return next(
            (item for item in data.clone(data.MCP_SERVERS) if item["id"] == server_id), None
        )

    def create_task(
        self,
        project_id: str,
        task_type: str,
        message: str,
        status: str = "pending",
        conversation_id: str | None = None,
        user_message: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        now = datetime.now(UTC).isoformat()
        conversation_id = conversation_id or f"conv_{uuid4().hex[:12]}"
        self.conversations.setdefault(
            conversation_id,
            {
                "id": conversation_id,
                "project_id": project_id,
                "user_id": user_id,
                "visibility": "private",
                "ownership_status": "resolved" if user_id else "legacy_unresolved",
                "title": "新对话",
                "mode": task_type,
                "status": "active",
                "created_at": now,
                "updated_at": now,
                "last_message_at": now,
                "pinned": False,
                "title_source": "initial",
                "title_status": "pending",
            },
        )
        conversation = self.conversations[conversation_id]
        if conversation.get("project_id") != project_id:
            raise ValueError("conversation project does not match request project")
        if user_id is not None and conversation.get("user_id") != user_id:
            raise ValueError("conversation does not belong to the current user")
        task = {
            "id": f"task_{uuid4().hex[:12]}",
            "project_id": project_id,
            "type": task_type,
            "status": status,
            "progress": 0,
            "message": message,
            "conversation_id": conversation_id,
            "user_id": user_id,
            "user_message": user_message or message,
            "started_at": now,
            "completed_at": None,
        }
        self.tasks[task["id"]] = task
        self.messages.setdefault(conversation_id, []).append(
            {
                "id": f"msg_{uuid4().hex[:12]}",
                "conversation_id": conversation_id,
                "task_id": task["id"],
                "role": "user",
                "message_type": "text",
                "content": user_message or message,
                "payload_json": {},
                "sequence": 1,
                "created_at": now,
            }
        )
        return task.copy()

    def list_tasks(self, user_id: str | None = None) -> list[dict]:
        return [
            task.copy()
            for task in self.tasks.values()
            if user_id is None or task.get("user_id") == user_id
        ]

    def list_tasks_for_conversation(
        self, conversation_id: str, user_id: str | None = None
    ) -> list[dict]:
        return [
            task.copy()
            for task in self.tasks.values()
            if task.get("conversation_id") == conversation_id
            and (user_id is None or task.get("user_id") == user_id)
        ]

    def get_task(self, task_id: str, user_id: str | None = None) -> dict | None:
        task = self.tasks.get(task_id)
        if task and user_id is not None and task.get("user_id") != user_id:
            return None
        return task.copy() if task else None

    def update_task(self, task_id: str, **changes) -> dict | None:
        if task_id not in self.tasks:
            return None
        if "plan" in changes:
            self.tasks[task_id]["plan"] = changes.pop("plan")
        if "route" in changes:
            self.tasks[task_id]["route"] = changes.pop("route")
        self.tasks[task_id].update(changes)
        return self.tasks[task_id].copy()

    def renew_task_lease(self, task_id: str) -> bool:
        task = self.tasks.get(task_id)
        return bool(task and task.get("status") in {"pending", "routing", "planning", "running", "synthesizing"})

    def cancel_task(self, task_id: str) -> dict | None:
        return self.update_task(
            task_id,
            status="cancelled",
            message="任务已停止",
            completed_at=datetime.now(UTC).isoformat(),
        )

    def record_event(self, task_id: str, event_type: str, data: dict[str, Any]) -> int:
        items = self.events.setdefault(task_id, [])
        sequence = len(items) + 1
        items.append(
            {
                "id": f"event_{uuid4().hex[:12]}",
                "task_id": task_id,
                "sequence": sequence,
                "event_type": event_type,
                "data_json": data,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
        return sequence

    def list_events(self, task_id: str, after_sequence: int = 0) -> list[dict]:
        return [
            item.copy()
            for item in self.events.get(task_id, [])
            if item["sequence"] > after_sequence
        ]

    def save_agent_run(self, task_id: str, state: dict[str, Any], status: str) -> str:
        run_id = state.get("agent_run_id") or f"run_{uuid4().hex[:12]}"
        snapshot = dict(state)
        snapshot["agent_run_id"] = run_id
        self.agent_runs[task_id] = {"id": run_id, "task_id": task_id, "status": status, **snapshot}
        return run_id

    def load_agent_run(self, task_id: str) -> dict[str, Any] | None:
        run = self.agent_runs.get(task_id)
        return dict(run) if run else None

    def request_confirmation(self, task_id: str, plan: dict[str, Any]) -> dict:
        existing = next(
            (
                item
                for item in self.confirmations.values()
                if item["task_id"] == task_id and item["status"] == "pending"
            ),
            None,
        )
        if existing:
            return existing.copy()
        item = {
            "id": f"confirm_{uuid4().hex[:12]}",
            "task_id": task_id,
            "status": "pending",
            "decision": None,
            "comment": "",
            "payload_json": plan,
            "requested_at": datetime.now(UTC).isoformat(),
            "resolved_at": None,
        }
        self.confirmations[item["id"]] = item
        self.update_task(task_id, confirmation_id=item["id"], requires_confirmation=True)
        return item.copy()

    def resolve_confirmation(
        self, task_id: str, confirmation_id: str | None, decision: str, comment: str = ""
    ) -> dict | None:
        item = self.confirmations.get(confirmation_id or "")
        if item is None:
            item = next(
                (value for value in self.confirmations.values() if value["task_id"] == task_id),
                None,
            )
        if item is None:
            return None
        if item["status"] == "pending":
            item["status"] = "approved" if decision == "approve" else "rejected"
            item["decision"] = decision
            item["comment"] = comment
            item["resolved_at"] = datetime.now(UTC).isoformat()
        return item.copy()

    def log_llm_call(self, payload: dict[str, Any]) -> None:
        self.llm_logs.append(dict(payload))

    def record_tool_call(self, payload: dict[str, Any]) -> None:
        self.tool_calls.append(dict(payload))

    def record_agent_trace(self, payload: dict[str, Any]) -> None:
        self.agent_traces.append(dict(payload))

    def list_agent_traces(
        self,
        *,
        project_id: str,
        task_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        items = list(reversed(self._filtered_agent_traces(project_id=project_id, task_id=task_id)))
        start = (page - 1) * page_size
        return [dict(item) for item in items[start : start + page_size]]

    def count_agent_traces(self, *, project_id: str, task_id: str | None = None) -> int:
        return len(self._filtered_agent_traces(project_id=project_id, task_id=task_id))

    def summarize_agent_traces(
        self, *, project_id: str, task_id: str | None = None
    ) -> dict[str, int]:
        items = self._filtered_agent_traces(project_id=project_id, task_id=task_id)
        return {
            "completed": sum(1 for item in items if item.get("status") == "completed"),
            "failed": sum(1 for item in items if item.get("status") == "failed"),
            "retries": sum(int(item.get("retry_count") or 0) for item in items),
        }

    def _filtered_agent_traces(self, *, project_id: str, task_id: str | None = None) -> list[dict]:
        items = [item for item in self.agent_traces if item.get("project_id") == project_id]
        if task_id:
            items = [item for item in items if item.get("task_id") == task_id]
        return items

    def list_messages(self, conversation_id: str) -> list[dict]:
        return [item.copy() for item in self.messages.get(conversation_id, [])]

    def add_message(
        self,
        conversation_id: str,
        task_id: str,
        role: str,
        message_type: str,
        content: str = "",
        payload: dict[str, Any] | None = None,
        source_event_id: str | None = None,
    ) -> dict:
        items = self.messages.setdefault(conversation_id, [])
        if source_event_id:
            existing_by_event = next(
                (item for item in items if item.get("source_event_id") == source_event_id), None
            )
            if existing_by_event is not None:
                return existing_by_event.copy()
        if role == "assistant" and message_type == "text":
            existing = next(
                (
                    item
                    for item in items
                    if item.get("task_id") == task_id
                    and item.get("role") == "assistant"
                    and item.get("message_type") == "text"
                ),
                None,
            )
            if existing is not None:
                existing["content"] = content
                existing["payload_json"] = payload or {}
                existing["source_event_id"] = source_event_id
                existing["created_at"] = datetime.now(UTC).isoformat()
                return existing.copy()
        item = {
            "id": f"msg_{uuid4().hex[:12]}",
            "conversation_id": conversation_id,
            "task_id": task_id,
            "role": role,
            "message_type": message_type,
            "content": content,
            "payload_json": payload or {},
            "source_event_id": source_event_id,
            "sequence": len(items) + 1,
            "created_at": datetime.now(UTC).isoformat(),
        }
        items.append(item)
        conversation = self.conversations.get(conversation_id)
        if conversation is not None:
            conversation["updated_at"] = item["created_at"]
            conversation["last_message_at"] = item["created_at"]
        return item.copy()

    def claim_conversation_title(self, conversation_id: str) -> bool:
        item = self.conversations.get(conversation_id)
        if item is None or item.get("title") != "新对话":
            return False
        if item.get("title_source") == "manual" or item.get("title_status") == "generating":
            return False
        item["title_status"] = "generating"
        return True

    def list_steps(self, task_id: str) -> list[dict]:
        plan = self.tasks.get(task_id, {}).get("plan") or {}
        return [dict(step) for step in plan.get("steps", [])]

    def list_tool_calls(self, task_id: str) -> list[dict]:
        return [item.copy() for item in self.tool_calls if item.get("task_id") == task_id]

    def list_confirmations(self, task_id: str) -> list[dict]:
        return [item.copy() for item in self.confirmations.values() if item["task_id"] == task_id]

    def _conversation_dict(self, item: dict[str, Any]) -> dict[str, Any]:
        conversation = dict(item)
        conversation.setdefault("visibility", "private")
        conversation.setdefault(
            "ownership_status",
            "resolved" if conversation.get("user_id") else "legacy_unresolved",
        )
        conversation["message_count"] = len(self.messages.get(item["id"], []))
        conversation["task_count"] = sum(
            task.get("conversation_id") == item["id"] for task in self.tasks.values()
        )
        return conversation

    def list_conversations(
        self,
        project_id: str,
        user_id: str | None = None,
        *,
        include_archived: bool = False,
        keyword: str | None = None,
    ) -> list[dict]:
        items = [
            item
            for item in self.conversations.values()
            if item.get("project_id") == project_id
            and (user_id is None or item.get("user_id") == user_id)
            and (include_archived or item.get("status") != "archived")
            and (not keyword or keyword.lower() in str(item.get("title", "")).lower())
        ]
        return [
            self._conversation_dict(item)
            for item in sorted(items, key=lambda value: value.get("updated_at", ""), reverse=True)
        ]

    def get_conversation(self, conversation_id: str, user_id: str | None = None) -> dict | None:
        item = self.conversations.get(conversation_id)
        if item is None or (user_id is not None and item.get("user_id") != user_id):
            return None
        return self._conversation_dict(item)

    def create_conversation(
        self, project_id: str, user_id: str, title: str = "新对话", mode: str = "auto"
    ) -> dict:
        now = datetime.now(UTC).isoformat()
        conversation_id = f"conv_{uuid4().hex[:12]}"
        self.conversations[conversation_id] = {
            "id": conversation_id,
            "project_id": project_id,
            "user_id": user_id,
            "visibility": "private",
            "ownership_status": "resolved",
            "title": title.strip() or "新对话",
            "mode": mode,
            "status": "active",
            "created_at": now,
            "updated_at": now,
            "last_message_at": None,
            "pinned": False,
            "title_source": "manual" if title.strip() and title.strip() != "新对话" else "initial",
            "title_status": "manual" if title.strip() and title.strip() != "新对话" else "pending",
        }
        return self._conversation_dict(self.conversations[conversation_id])

    def update_conversation(
        self,
        conversation_id: str,
        changes: dict[str, Any],
        user_id: str | None = None,
    ) -> dict | None:
        item = self.conversations.get(conversation_id)
        if item is None or (user_id is not None and item.get("user_id") != user_id):
            return None
        if changes.get("title") is not None:
            item["title"] = str(changes["title"]).strip() or "新对话"
            source = str(changes.get("title_source") or "manual")
            item["title_source"] = source
            item["title_status"] = "generated" if source == "auto" else "manual"
        if changes.get("status") in {"active", "archived"}:
            item["status"] = changes["status"]
        if "pinned" in changes:
            item["pinned"] = bool(changes["pinned"])
        item["updated_at"] = datetime.now(UTC).isoformat()
        return self._conversation_dict(item)


mock_repository = MockRepository()
