"""Client for the Heimdall hub MCP endpoint."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import aiohttp

REQUEST_TIMEOUT = 10


class HeimdallError(Exception):
    """Base error for the Heimdall client."""


class HeimdallAuthError(HeimdallError):
    """The token was rejected."""


class HeimdallConnectionError(HeimdallError):
    """The hub could not be reached."""


class HeimdallApiClient:
    """Calls read-only Heimdall MCP tools over stateless JSON-RPC."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        hub_url: str,
        token: str,
        verify_ssl: bool = True,
    ) -> None:
        self._session = session
        self._url = f"{hub_url.rstrip('/')}/mcp"
        self._token = token
        self._verify_ssl = verify_ssl
        self._request_id = 0

    async def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params,
        }
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        try:
            async with self._session.post(
                self._url,
                json=payload,
                headers=headers,
                ssl=self._verify_ssl,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                if resp.status in (401, 403):
                    raise HeimdallAuthError(f"hub rejected the token ({resp.status})")
                if resp.status >= 400:
                    raise HeimdallConnectionError(f"hub returned HTTP {resp.status}")
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HeimdallConnectionError(str(err) or type(err).__name__) from err
        except ValueError as err:
            raise HeimdallError("hub returned invalid JSON") from err

        if "error" in body:
            raise HeimdallError(body["error"].get("message", "JSON-RPC error"))
        return body.get("result", {})

    async def list_tools(self) -> set[str]:
        """Return the tool names this token may call."""
        result = await self._rpc("tools/list", {})
        return {tool["name"] for tool in result.get("tools", [])}

    async def call_tool(self, name: str) -> dict[str, Any]:
        """Call a tool and return its parsed JSON payload."""
        result = await self._rpc("tools/call", {"name": name, "arguments": {}})
        content = result.get("content") or []
        text = content[0].get("text", "") if content else ""
        if result.get("isError"):
            raise HeimdallError(f"{name} failed: {text}")
        try:
            return json.loads(text)
        except ValueError as err:
            raise HeimdallError(f"{name} returned invalid JSON") from err
