"""Read-only memory context construction for Graph and Agent handoffs."""

from __future__ import annotations

import hashlib
import json
from time import monotonic
from typing import Any
from uuid import uuid4

from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry
from app.memory.contracts import (
    MemoryContext,
    MemoryContextItem,
    MemoryPolicy,
    MemoryReference,
)
from app.memory.release import MemoryReleaseGate
from app.memory.service import MemoryRepository, memory_repository
from app.memory.vector import MemoryVectorService


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _trust(item: dict[str, Any]) -> str:
    if item.get("last_confirmed_at"):
        return "user_confirmed" if item.get("scope_type") == "user" else "project_confirmed"
    if item.get("source_refs"):
        return "evidence_backed"
    return "unconfirmed"


class MemoryContextLoader:
    """Build a bounded, scope-checked and replayable memory context."""

    def __init__(
        self,
        repository: MemoryRepository | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.repository = repository or memory_repository
        self.settings = settings or get_settings()
        self.release_gate = MemoryReleaseGate(self.settings)

    def load(
        self,
        *,
        project_id: str,
        user_id: str | None,
        conversation_id: str | None,
        query: str,
        permissions: list[str] | tuple[str, ...] = (),
        task_id: str | None = None,
        policy: MemoryPolicy | None = None,
    ) -> MemoryContext:
        started = monotonic()
        policy = policy or MemoryPolicy(
            version=self.settings.memory_policy_version,
            max_items=self.settings.memory_max_items,
            max_tokens=self.settings.memory_max_tokens,
            max_chars_per_item=self.settings.memory_max_chars_per_item,
        )
        snapshot_id = f"memory_snapshot_{uuid4().hex[:16]}"
        shadow_read = (
            self.settings.memory_read_enabled
            and self.settings.memory_rollout_stage == "shadow"
            and self.release_gate.project_in_rollout(project_id)
        )
        if not self.release_gate.read_enabled(project_id) and not shadow_read:
            return MemoryContext(
                policy_version=policy.version,
                snapshot_id=snapshot_id,
                digest=_digest({"status": "disabled", "policy": policy.version}),
                status="disabled",
                reason="memory_read_disabled",
            )
        if not user_id:
            return MemoryContext(
                policy_version=policy.version,
                snapshot_id=snapshot_id,
                digest=_digest({"status": "denied", "reason": "missing_user"}),
                status="denied",
                reason="missing_user",
            )
        permission_set = {str(item) for item in permissions}
        if "*" not in permission_set and "memory.read" not in permission_set:
            metrics_registry.inc(
                "qcopilot_memory_read_denied_total", labels={"reason": "permission"}
            )
            return MemoryContext(
                policy_version=policy.version,
                snapshot_id=snapshot_id,
                digest=_digest({"status": "denied", "reason": "permission"}),
                status="denied",
                reason="memory_read_permission_required",
            )

        try:
            snapshot = self.repository.snapshot(
                project_id=project_id,
                session_id=conversation_id or "",
                user_id=user_id,
            )
            all_items: list[dict[str, Any]] = [
                *snapshot.get("working", []),
                *snapshot.get("session", []),
                *snapshot.get("long_term", []),
            ]
            summary = snapshot.get("summary")
            if isinstance(summary, dict) and summary.get("summary"):
                all_items.append(
                    {
                        "id": f"summary:{summary.get('id')}",
                        "project_id": project_id,
                        "session_id": conversation_id,
                        "user_id": user_id,
                        "memory_type": "session",
                        "category": "reflection",
                        "content": str(summary["summary"]),
                        "source_refs": list(summary.get("source_message_ids", [])),
                        "confidence": 0.9,
                        "version": int(summary.get("version") or 1),
                        "status": "active",
                        "scope_type": "user",
                        "visibility": "private",
                        "memory_key": "conversation.summary",
                        "sensitivity": "normal",
                        "last_confirmed_at": summary.get("updated_at"),
                        "updated_at": summary.get("updated_at"),
                    }
                )
            if query.strip():
                recalled, _total = self.repository.recall(
                    project_id=project_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    query=query,
                    limit=max(policy.max_items * 3, 20),
                )
                by_id = {str(item.get("id")): item for item in all_items}
                for item in recalled:
                    by_id[str(item.get("id"))] = item
                all_items = list(by_id.values())
            selected = self._select(all_items, query=query, policy=policy)
            items = [self._to_context_item(item, policy) for item in selected]
            items = [item for item in items if item is not None]
            digest = _digest(
                {
                    "policy": policy.version,
                    "project_id": project_id,
                    "conversation_id": conversation_id,
                    "items": [
                        {
                            "id": item.reference.memory_id,
                            "version": item.reference.version,
                            "digest": item.reference.digest,
                        }
                        for item in items
                    ],
                }
            )
            result = MemoryContext(
                policy_version=policy.version,
                snapshot_id=snapshot_id,
                items=items,
                total_items=len(all_items),
                truncated_items=max(0, len(all_items) - len(items)),
                input_tokens_estimate=sum(max(1, len(item.content) // 4) for item in items),
                digest=digest,
                status="ready",
            )
            if shadow_read:
                metrics_registry.inc(
                    "qcopilot_memory_shadow_read_total",
                    labels={"status": "hit" if items else "empty"},
                )
                result = result.model_copy(
                    update={
                        "items": [],
                        "status": "disabled",
                        "reason": "memory_shadow_only",
                    }
                )
            if items:
                try:
                    self.repository.audit(
                        action="recall",
                        project_id=project_id,
                        user_id=user_id,
                        task_id=task_id,
                        conversation_id=conversation_id,
                        digest=digest,
                        metadata={"count": len(items), "query_present": bool(query.strip())},
                    )
                except Exception:
                    # Older development databases may not have the audit table
                    # until the M0 migration is applied.  Read availability is
                    # retained; production migration verification remains a gate.
                    metrics_registry.inc("qcopilot_memory_audit_degraded_total")
            metrics_registry.inc(
                "qcopilot_memory_recall_total",
                labels={
                    "status": "hit" if items else "empty",
                    "mode": self.settings.memory_recall_mode,
                },
            )
            metrics_registry.observe(
                "qcopilot_memory_recall_latency_ms",
                (monotonic() - started) * 1000,
                labels={"mode": self.settings.memory_recall_mode},
            )
            metrics_registry.observe(
                "qcopilot_memory_context_tokens",
                result.input_tokens_estimate,
                labels={"mode": self.settings.memory_recall_mode},
            )
            return result
        except Exception as exc:  # memory is optional for the main task path
            metrics_registry.inc(
                "qcopilot_memory_recall_degraded_total",
                labels={"error_type": type(exc).__name__},
            )
            return MemoryContext(
                policy_version=policy.version,
                snapshot_id=snapshot_id,
                digest=_digest({"status": "degraded", "error": type(exc).__name__}),
                status="degraded",
                reason="memory_unavailable",
            )

    async def load_async(
        self,
        *,
        project_id: str,
        user_id: str | None,
        conversation_id: str | None,
        query: str,
        permissions: list[str] | tuple[str, ...] = (),
        task_id: str | None = None,
        policy: MemoryPolicy | None = None,
    ) -> MemoryContext:
        """Load the lexical context and merge vector hits when M3 is enabled.

        The synchronous path remains the compatibility baseline. Vector
        failures are deliberately degradable: the lexical/snapshot result is
        returned with the same security filters and budget.
        """

        base = self.load(
            project_id=project_id,
            user_id=user_id,
            conversation_id=conversation_id,
            query=query,
            permissions=permissions,
            task_id=task_id,
            policy=policy,
        )
        if (
            base.status != "ready"
            or not self.release_gate.vector_enabled(project_id)
            or not query.strip()
        ):
            return base
        try:
            vector_items, _ = await MemoryVectorService(
                self.repository, settings=self.settings
            ).recall(
                project_id=project_id,
                user_id=str(user_id),
                conversation_id=conversation_id,
                query=query,
                limit=max(len(base.items), 10),
            )
        except Exception as exc:  # noqa: BLE001 - vector is an optional accelerator
            metrics_registry.inc(
                "qcopilot_memory_vector_degraded_total",
                labels={"error_type": type(exc).__name__},
            )
            return base
        if not vector_items:
            return base
        policy = policy or MemoryPolicy(
            version=self.settings.memory_policy_version,
            max_items=self.settings.memory_max_items,
            max_tokens=self.settings.memory_max_tokens,
            max_chars_per_item=self.settings.memory_max_chars_per_item,
        )
        merged: list[MemoryContextItem] = list(base.items)
        by_id = {item.reference.memory_id: index for index, item in enumerate(merged)}
        for raw in vector_items:
            item = self._to_context_item(raw, policy)
            if item is None:
                continue
            index = by_id.get(item.reference.memory_id)
            if index is None:
                by_id[item.reference.memory_id] = len(merged)
                merged.append(item)
            else:
                merged[index] = merged[index].model_copy(update={"match_method": "hybrid"})
        bounded: list[MemoryContextItem] = []
        used_tokens = 0
        for item in merged:
            item_tokens = max(1, len(item.content) // 4)
            if len(bounded) >= policy.max_items or used_tokens + item_tokens > policy.max_tokens:
                continue
            bounded.append(item)
            used_tokens += item_tokens
        digest = _digest(
            {
                "policy": base.policy_version,
                "snapshot_id": base.snapshot_id,
                "items": [
                    {
                        "id": item.reference.memory_id,
                        "version": item.reference.version,
                        "digest": item.reference.digest,
                        "match_method": item.match_method,
                    }
                    for item in bounded
                ],
            }
        )
        metrics_registry.inc("qcopilot_memory_hybrid_recall_total")
        return base.model_copy(
            update={
                "items": bounded,
                "total_items": max(base.total_items, len(merged)),
                "truncated_items": max(0, max(base.total_items, len(merged)) - len(bounded)),
                "input_tokens_estimate": used_tokens,
                "digest": digest,
            }
        )

    def validate_references(
        self,
        *,
        project_id: str,
        user_id: str | None,
        conversation_id: str | None = None,
        permissions: list[str] | tuple[str, ...],
        references: list[dict[str, Any]] | tuple[dict[str, Any], ...],
        context_items: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    ) -> tuple[list[dict[str, Any]], str]:
        """Re-check scope, version and digest immediately before Handoff."""

        valid, digest, _fresh_context = self.resolve_references(
            project_id=project_id,
            user_id=user_id,
            conversation_id=conversation_id,
            permissions=permissions,
            references=references,
        )
        return valid, digest

    def resolve_references(
        self,
        *,
        project_id: str,
        user_id: str | None,
        conversation_id: str | None = None,
        permissions: list[str] | tuple[str, ...],
        references: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    ) -> tuple[list[dict[str, Any]], str, tuple[dict[str, Any], ...]]:
        """Re-check references against the current database state.

        ``context_items`` from an upstream Agent are intentionally ignored.
        They are untrusted snapshots and must never authorize a deleted,
        corrected, or permission-revoked memory during Handoff.
        """

        if not self.release_gate.read_enabled(project_id) or not user_id:
            return [], _digest({"status": "denied", "reason": "memory_disabled"}), ()
        permission_set = {str(item) for item in permissions}
        if "*" not in permission_set and "memory.read" not in permission_set:
            return [], _digest({"status": "denied", "reason": "permission"}), ()
        valid: list[dict[str, Any]] = []
        fresh_context: list[dict[str, Any]] = []
        for reference in references:
            if not isinstance(reference, dict):
                continue
            memory_id = str(reference.get("memory_id") or "")
            if not memory_id or str(reference.get("project_id")) != project_id:
                continue
            try:
                record = self.repository.get(
                    memory_id,
                    project_id=project_id,
                    user_id=user_id,
                )
            except Exception:
                record = None
            if not record:
                continue
            record_type = str(record.get("memory_type") or "")
            record_session = str(record.get("session_id") or "")
            if record_type in {"working", "session"} and (
                not conversation_id or record_session != conversation_id
            ):
                continue
            if record_type not in {"working", "session", "long_term"}:
                continue
            current_item = self._to_context_item(
                record,
                MemoryPolicy(
                    version=self.settings.memory_policy_version,
                    allow_personal=True,
                    max_chars_per_item=self.settings.memory_max_chars_per_item,
                    max_tokens=self.settings.memory_max_tokens,
                    max_items=self.settings.memory_max_items,
                ),
            )
            if current_item is None:
                continue
            # A fabricated Handoff reference must not be able to opt into
            # sensitive or unconfirmed memory merely by supplying a matching
            # version/digest.  The current policy is authoritative.
            reference_scope = str(
                reference.get("scope_type") or current_item.reference.scope_type
            )
            if (
                current_item.reference.scope_type != reference_scope
                or current_item.reference.sensitivity == "secret"
                or current_item.trust == "unconfirmed"
            ):
                continue
            if (
                current_item.reference.version == int(reference.get("version") or 0)
                and current_item.reference.digest == str(reference.get("digest"))
            ):
                valid.append(dict(reference))
                fresh_context.append(current_item.model_dump(mode="json"))
        return valid, _digest(
            [
                {
                    "memory_id": item.get("memory_id"),
                    "version": item.get("version"),
                    "digest": item.get("digest"),
                }
                for item in valid
            ]
        ), tuple(fresh_context)

    @staticmethod
    def _select(
        items: list[dict[str, Any]], *, query: str, policy: MemoryPolicy
    ) -> list[dict[str, Any]]:
        query_tokens = {token for token in query.casefold().split() if token}
        ranked: list[tuple[float, dict[str, Any]]] = []
        for item in items:
            if item.get("sensitivity") == "secret":
                continue
            if (
                item.get("sensitivity") == "personal"
                and not policy.allow_personal
                and item.get("scope_type") != "user"
            ):
                continue
            if item.get("status") not in {"active", "corrected"}:
                continue
            if _trust(item) == "unconfirmed" and not policy.include_unconfirmed:
                continue
            content = str(item.get("content") or "")
            key = str(item.get("memory_key") or "")
            text = f"{content} {key}".casefold()
            score = 0.0
            if query.strip() and query.casefold() in text:
                score += 10
            score += sum(1 for token in query_tokens if token in text)
            if item.get("last_confirmed_at"):
                score += 2
            if item.get("scope_type") == "project":
                score += 0.5
            ranked.append((score, item))
        ranked.sort(
            key=lambda pair: (
                pair[0],
                str(pair[1].get("updated_at") or ""),
                str(pair[1].get("id") or ""),
            ),
            reverse=True,
        )
        selected: list[dict[str, Any]] = []
        used_keys: set[str] = set()
        used_chars = 0
        max_chars = policy.max_tokens * 4
        for _score_value, item in ranked:
            key = str(item.get("memory_key") or item.get("id") or "")
            if key in used_keys:
                continue
            content = str(item.get("content") or "")[: policy.max_chars_per_item]
            if not content or used_chars + len(content) > max_chars:
                continue
            selected.append({**item, "content": content})
            used_keys.add(key)
            used_chars += len(content)
            if len(selected) >= policy.max_items:
                break
        return selected

    @staticmethod
    def _to_context_item(item: dict[str, Any], policy: MemoryPolicy) -> MemoryContextItem | None:
        memory_id = str(item.get("id") or "")
        project_id = str(item.get("project_id") or "")
        content = str(item.get("content") or "").strip()
        if not memory_id or not project_id or not content:
            return None
        if item.get("sensitivity") == "secret":
            return None
        if _trust(item) == "unconfirmed" and not policy.include_unconfirmed:
            return None
        if len(content) > policy.max_chars_per_item:
            content = content[: policy.max_chars_per_item]
        reference = MemoryReference(
            memory_id=memory_id,
            memory_key=str(item.get("memory_key") or "") or None,
            scope_type=str(item.get("scope_type") or "user"),
            project_id=project_id,
            version=int(item.get("version") or 1),
            source_refs=[str(ref) for ref in item.get("source_refs", [])],
            confidence=item.get("confidence"),
            sensitivity=str(item.get("sensitivity") or "normal"),
            digest=_digest(
                {
                    "id": memory_id,
                    "version": int(item.get("version") or 1),
                    "content": content,
                }
            ),
        )
        return MemoryContextItem(
            reference=reference,
            content=content,
            category=str(item.get("category") or "fact"),
            trust=_trust(item),
            match_method=str(item.get("match_method") or "snapshot"),
            source_refs=reference.source_refs,
        )


__all__ = ["MemoryContextLoader"]
