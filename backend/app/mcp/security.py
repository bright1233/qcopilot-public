from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit


class MCPSSRFBlocked(ValueError):
    """Raised when an MCP endpoint violates the egress policy."""


def canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def schema_fingerprint(
    remote_name: str, input_schema: dict, output_schema: dict | None = None
) -> str:
    payload = {
        "remote_name": remote_name,
        "input_schema": input_schema or {},
        "output_schema": output_schema or {},
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def params_hash(params: dict) -> str:
    return hashlib.sha256(canonical_json(params).encode("utf-8")).hexdigest()


def redact(value: object, sensitive_fields: set[str] | None = None) -> object:
    fields = {
        "password",
        "token",
        "api_key",
        "apikey",
        "secret",
        "authorization",
        "access_token",
        "refresh_token",
        *(sensitive_fields or set()),
    }

    def visit(item: object, key: str | None = None) -> object:
        if key and key.lower() in {field.lower() for field in fields}:
            return "***REDACTED***"
        if isinstance(item, dict):
            return {str(k): visit(v, str(k)) for k, v in item.items()}
        if isinstance(item, list):
            return [visit(v) for v in item]
        if isinstance(item, tuple):
            return [visit(v) for v in item]
        return item

    return visit(copy.deepcopy(value), None)


def validate_http_endpoint_shape(endpoint: str) -> tuple[str, int]:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"}:
        raise MCPSSRFBlocked("MCP endpoint scheme must be http or https")
    if not parsed.hostname or parsed.username or parsed.password:
        raise MCPSSRFBlocked("MCP endpoint must have a host and no embedded credentials")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise MCPSSRFBlocked("MCP endpoint port is invalid") from exc
    if not 1 <= port <= 65535:
        raise MCPSSRFBlocked("MCP endpoint port is invalid")
    return parsed.hostname.lower(), port


def classify_ip(address: str) -> str:
    ip = ipaddress.ip_address(address)
    if ip.is_loopback:
        return "loopback"
    if ip.is_link_local:
        return "link_local"
    if ip.is_private:
        return "private"
    if ip.is_reserved or ip.is_unspecified or ip.is_multicast:
        return "reserved"
    return "public"


@dataclass(frozen=True)
class EgressPolicy:
    allowed_hosts: frozenset[str] = frozenset()
    allowed_networks: tuple[str, ...] = ()
    allow_private: bool = False

    def _allowed_ip(self, address: str) -> bool:
        ip = ipaddress.ip_address(address)
        return any(ip in ipaddress.ip_network(network) for network in self.allowed_networks)

    def validate_resolved_addresses(self, addresses: list[str]) -> list[str]:
        if not addresses:
            raise MCPSSRFBlocked("MCP endpoint DNS resolution returned no address")
        for address in addresses:
            classification = classify_ip(address)
            if classification == "public":
                continue
            if self.allow_private and self._allowed_ip(address):
                continue
            raise MCPSSRFBlocked(f"MCP endpoint resolved to blocked {classification} address")
        return addresses

    async def resolve_and_validate(self, endpoint: str) -> tuple[str, int, list[str]]:
        host, port = validate_http_endpoint_shape(endpoint)
        if host in self.allowed_hosts:
            return host, port, []
        infos = await __import__("asyncio").to_thread(
            socket.getaddrinfo, host, port, type=socket.SOCK_STREAM
        )
        addresses = sorted({str(info[4][0]) for info in infos})
        return host, port, self.validate_resolved_addresses(addresses)
