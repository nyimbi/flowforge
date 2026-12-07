"""Agentic tool calling over the Model Context Protocol (P3).

The transport speaks JSON-RPC 2.0 over newline-delimited stdio, which is
the MCP stdio binding. Hosts can supply any transport implementing the
same protocol (HTTP SSE gateways, in-process tool registries, ...).
"""

from __future__ import annotations

import asyncio
import inspect
import json
import sys
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class McpError(RuntimeError):
    """Raised for transport failures or MCP error responses."""


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    name: str = Field(min_length=1)
    description: str = ""
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object"},
        validation_alias=AliasChoices("input_schema", "inputSchema"),
    )


@dataclass(frozen=True)
class ToolCallResult:
    tool: str
    content: tuple[dict[str, Any], ...]
    is_error: bool = False

    def as_text(self) -> str:
        return "\n".join(str(item.get("text", "")) for item in self.content)


@dataclass(frozen=True)
class McpResource:
    uri: str
    name: str
    mime_type: str | None = None


@dataclass(frozen=True)
class McpPrompt:
    name: str
    description: str = ""


@runtime_checkable
class McpTransport(Protocol):
    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]: ...

    async def close(self) -> None: ...


class StdioMcpTransport:
    """Launch an MCP server process and exchange JSON-RPC messages."""

    def __init__(self, command: list[str], *, cwd: str | None = None) -> None:
        if not command:
            raise McpError("command must not be empty")
        self._command = command
        self._cwd = cwd
        self._process: asyncio.subprocess.Process | None = None
        self._request_id = 0
        self.notifications: list[dict[str, Any]] = []

    async def start(self) -> None:
        if self._process is not None:
            return
        self._process = await asyncio.create_subprocess_exec(
            *self._command, cwd=self._cwd,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )

    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        await self.start()
        process = self._process
        if process is None or process.stdin is None or process.stdout is None:
            raise McpError("stdio transport is closed")
        self._request_id += 1
        message = {"jsonrpc": "2.0", "id": self._request_id, "method": method}
        if params is not None:
            message["params"] = params
        process.stdin.write((json.dumps(message) + "\n").encode())
        await process.stdin.drain()
        while True:
            line = await process.stdout.readline()
            if not line:
                raise McpError("MCP server closed the stream")
            response = json.loads(line)
            if "id" not in response and str(response.get("method", "")).startswith("notifications/"):
                self.notifications.append(response)
                continue
            break
        if response.get("id") != self._request_id:
            raise McpError("MCP response id mismatch")
        if "error" in response:
            raise McpError(str(response["error"].get("message", "MCP error")))
        return dict(response.get("result", {}))

    async def close(self) -> None:
        process = self._process
        if process is None:
            return
        if process.stdin is not None and not process.stdin.is_closing():
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:  # pragma: no cover - hostile server
            process.kill()
            await process.wait()
        self._process = None


_TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
}


class McpToolClient:
    """Discover MCP tools, validate arguments, and invoke them."""

    def __init__(
        self,
        transport: McpTransport,
        *,
        confirm: Any | None = None,
    ) -> None:
        self._transport = transport
        self._confirm = confirm
        self._initialized = False
        self._tools: dict[str, ToolDefinition] = {}
        self.tools_generation = 0

    async def initialize(self) -> dict[str, Any]:
        result = await self._transport.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "flowforge", "version": "0.5"},
        })
        self._initialized = True
        return result

    async def list_tools(self, *, cursor: str | None = None) -> list[ToolDefinition]:
        if not self._initialized:
            await self.initialize()
        tools: dict[str, ToolDefinition] = {}
        pages = 0
        next_cursor = cursor
        while True:
            params = {"cursor": next_cursor} if next_cursor else None
            result = await self._transport.request("tools/list", params)
            for item in result.get("tools", []):
                tools[item["name"]] = ToolDefinition.model_validate(item)
            next_cursor = result.get("nextCursor")
            pages += 1
            if not next_cursor or pages >= 100:
                break
        self._tools = tools
        self.tools_generation += 1
        return list(self._tools.values())

    def consume_notifications(self) -> int:
        """Return the number of list-changed notifications seen since last call."""
        notifications = getattr(self._transport, "notifications", [])
        count = sum(
            1 for item in notifications
            if item.get("method") == "notifications/tools/list_changed"
        )
        setattr(self._transport, "notifications", [])
        return count

    async def list_resources(self) -> list[McpResource]:
        result = await self._transport.request("resources/list")
        return [
            McpResource(
                uri=str(item["uri"]), name=str(item.get("name", item["uri"])),
                mime_type=item.get("mimeType"),
            )
            for item in result.get("resources", [])
        ]

    async def list_prompts(self) -> list[McpPrompt]:
        result = await self._transport.request("prompts/list")
        return [
            McpPrompt(name=str(item["name"]), description=str(item.get("description", "")))
            for item in result.get("prompts", [])
        ]

    def validate_arguments(self, name: str, arguments: dict[str, Any]) -> None:
        """Validate against the tool's declared JSON schema before calling."""
        tool = self._tools.get(name)
        if tool is None:
            raise McpError(f"unknown tool: {name}")
        schema = tool.input_schema
        properties = schema.get("properties", {})
        if schema.get("type", "object") != "object" or not isinstance(arguments, dict):
            raise McpError("arguments must be an object")
        for required in schema.get("required", []):
            if required not in arguments:
                raise McpError(f"missing required argument: {required}")
        for key, value in arguments.items():
            spec = properties.get(key)
            if spec is None:
                raise McpError(f"unknown argument: {key}")
            expected = spec.get("type") if isinstance(spec, dict) else None
            check = _TYPE_CHECKS.get(str(expected))
            if check is not None and not check(value):
                raise McpError(f"argument {key} must be {expected}")

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> ToolCallResult:
        if not self._tools and not self._initialized:
            await self.list_tools()
        self.validate_arguments(name, arguments or {})
        if self._confirm is not None:
            allowed = self._confirm(name, arguments or {})
            if inspect.isawaitable(allowed):
                allowed = await allowed
            if not allowed:
                raise McpError("tool call declined")
        count = self.consume_notifications()
        if count:
            await self.list_tools()
        result = await self._transport.request(
            "tools/call", {"name": name, "arguments": arguments or {}},
        )
        return ToolCallResult(
            tool=name,
            content=tuple(dict(item) for item in result.get("content", [])),
            is_error=bool(result.get("isError", False)),
        )

    def tool_specs(self) -> list[dict[str, Any]]:
        """Provider-ready tool descriptors (OpenAI-style function specs)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.input_schema,
                },
            }
            for tool in self._tools.values()
        ]

    async def close(self) -> None:
        await self._transport.close()
