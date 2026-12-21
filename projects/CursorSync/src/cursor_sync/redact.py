from __future__ import annotations

import json
from typing import Any

from cursor_sync.secret_scan import CONTENT_PATTERNS

SECRET_KEYS = {
    "token",
    "password",
    "secret",
    "apikey",
    "api_key",
    "authorization",
    "access_token",
    "refresh_token",
    "client_secret",
    "private_key",
}


def redact_text(text: str) -> str:
    result = text
    for pattern in CONTENT_PATTERNS:
        result = pattern.sub("[已移除敏感信息]", result)
    return result


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower().replace("-", "_") in SECRET_KEYS:
                continue
            cleaned[key] = redact_value(item)
        return cleaned
    return value


def sanitize_mcp(data: Any) -> Any:
    if not isinstance(data, dict):
        return {}
    servers = data.get("mcpServers") or data.get("servers") or {}
    cleaned_servers: dict[str, Any] = {}
    if isinstance(servers, dict):
        for name, server in servers.items():
            if not isinstance(server, dict):
                continue
            item = {
                key: server[key]
                for key in ("command", "args", "url", "cwd")
                if key in server
            }
            cleaned_servers[str(name)] = redact_value(item)
    return {"mcpServers": cleaned_servers}


def dump_json(path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(redact_value(data), ensure_ascii=False, indent=2), encoding="utf-8")
