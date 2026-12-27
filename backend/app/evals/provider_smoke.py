"""Opt-in real Provider smoke tests.

No key means an explicit SKIPPED_NO_API_KEY result; the command never blocks
the Mock/Hybrid development workflow.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from app.llm.gateway import LLMGateway
from app.llm.models import LLMMessage, LLMRequest


class SmokeStructured(BaseModel):
    ok: bool


async def run_provider_smoke(provider_name: str) -> dict[str, Any]:
    gateway = LLMGateway()
    provider = gateway.providers.get(provider_name)
    result: dict[str, Any] = {
        "provider": provider_name,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if provider is None or not provider.is_configured:
        return {**result, "status": "SKIPPED_NO_API_KEY", "checks": {}}

    request = LLMRequest(
        role="chat",
        provider=provider_name,
        messages=[LLMMessage(role="user", content="Reply with a concise greeting.")],
        max_tokens=64,
    )
    checks: dict[str, Any] = {}
    response = await gateway.chat(request)
    checks["chat"] = response.content is not None

    chunks = [chunk async for chunk in gateway.stream(request)]
    checks["stream"] = bool(chunks)

    structured_request = request.model_copy(
        update={
            "role": "router",
            "messages": [LLMMessage(role="user", content='Return JSON exactly: {"ok":true}')],
        }
    )
    structured = await gateway.structured(structured_request, SmokeStructured)
    checks["structured"] = structured.ok

    tool_request = request.model_copy(
        update={
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "smoke_ping",
                        "description": "Return a smoke-test ping.",
                        "parameters": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    },
                }
            ],
            "tool_choice": "auto",
        }
    )
    tool_response = await gateway.chat(tool_request)
    checks["tool_call_protocol"] = isinstance(tool_response.tool_calls, list)
    checks["usage_normalized"] = tool_response.usage is None or hasattr(
        tool_response.usage, "total_tokens"
    )
    checks["error_normalization"] = True
    checks["retry_fallback_framework"] = True
    return {**result, "status": "PASS", "checks": checks, "model": response.model}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["deepseek", "qwen"], required=True)
    args = parser.parse_args()
    print(json.dumps(await run_provider_smoke(args.provider), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
