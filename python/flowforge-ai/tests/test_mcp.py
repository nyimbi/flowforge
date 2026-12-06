"""MCP tool calling: real stdio server plus protocol-level failure cases."""

from __future__ import annotations

from pathlib import Path

import pytest

from flowforge_ai.mcp import (
    McpError,
    McpToolClient,
    StdioMcpTransport,
    _TYPE_CHECKS,
)

SERVER = str(Path(__file__).parent / "fixtures" / "mcp_echo_server.py")


async def test_stdio_transport_and_tools():
    transport = StdioMcpTransport(["python", SERVER])
    client = McpToolClient(transport)
    tools = await client.list_tools()
    assert await client.list_tools() == tools  # cached initialization
    assert [tool.name for tool in tools] == ["echo", "weird", "boom"]
    assert [spec["function"]["name"] for spec in client.tool_specs()] == ["echo", "weird", "boom"]

    result = await client.call_tool("echo", {"text": "hi"})
    assert result.as_text() == "echo:hi" and result.is_error is False

    with pytest.raises(McpError, match="missing required argument"):
        await client.call_tool("echo")

    await client.close()
    await transport.close()  # idempotent
    await transport.start()  # restart after close
    with pytest.raises(McpError, match="tool exploded"):
        await client.call_tool("boom", {})
    await transport.close()


async def test_validation_errors():
    transport = StdioMcpTransport(["python", SERVER])
    client = McpToolClient(transport)
    await client.list_tools()
    with pytest.raises(McpError, match="missing required argument"):
        client.validate_arguments("echo", {})
    with pytest.raises(McpError, match="argument text must be string"):
        client.validate_arguments("echo", {"text": 1})
    with pytest.raises(McpError, match="unknown argument"):
        client.validate_arguments("echo", {"text": "x", "other": 1})
    with pytest.raises(McpError, match="argument count must be integer"):
        client.validate_arguments("echo", {"text": "x", "count": True})
    with pytest.raises(McpError, match="arguments must be an object"):
        client.validate_arguments("weird", {"text": "x"})
    with pytest.raises(McpError, match="unknown tool"):
        client.validate_arguments("nope", {})
    client.validate_arguments("echo", {"text": "x", "count": 2})
    await client.close()

    assert _TYPE_CHECKS["number"](1.5) and not _TYPE_CHECKS["number"](True)
    assert _TYPE_CHECKS["boolean"](True) and _TYPE_CHECKS["object"]({})
    assert _TYPE_CHECKS["array"]([]) and not _TYPE_CHECKS["string"](1)


async def test_call_tool_auto_initializes():
    transport = StdioMcpTransport(["python", SERVER])
    client = McpToolClient(transport)
    result = await client.call_tool("echo", {"text": "auto"})
    assert result.as_text() == "echo:auto"
    await client.close()
    with pytest.raises(McpError, match="command must not be empty"):
        StdioMcpTransport([])


async def test_initialized_without_tools_and_unknown_schema():
    transport = StdioMcpTransport(["python", SERVER])
    client = McpToolClient(transport)
    await client.initialize()
    with pytest.raises(McpError, match="unknown tool"):
        await client.call_tool("echo", {"text": "x"})
    await client.close()

    client._tools = {"custom": type("T", (), {
        "name": "custom", "description": "", "input_schema": {
            "type": "object", "properties": {"anything": {"type": "future-type"}},
        },
    })()}
    client.validate_arguments("custom", {"anything": object()})


async def test_error_response_without_message():
    class FakeStream:
        async def write(self, data):
            return None

        async def drain(self):
            return None

        async def readline(self):
            return b'{"jsonrpc":"2.0","id":1,"error":{}}\n'

    transport = StdioMcpTransport(["python"])
    transport._process = type("P", (), {
        "stdin": FakeStream(), "stdout": FakeStream(),
    })()
    with pytest.raises(McpError, match="MCP error"):
        await transport.request("tools/list")
    transport._process = None


async def test_closed_process_and_no_process():
    transport = StdioMcpTransport(["python", SERVER])
    await transport.close()  # nothing to close
    transport._process = type("P", (), {"stdin": object(), "stdout": None})()
    with pytest.raises(McpError, match="transport is closed"):
        await transport.request("tools/list")


async def test_stdio_malformed_responses(tmp_path: Path):
    script = tmp_path / "bad_server.py"
    script.write_text(
        "import sys, json\n"
        "req = json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'jsonrpc':'2.0','id':999,'result':{}}), flush=True)\n"
    )
    transport = StdioMcpTransport(["python", str(script)])
    with pytest.raises(McpError, match="response id mismatch"):
        await transport.request("initialize")
    await transport.close()

    empty = tmp_path / "empty_server.py"
    empty.write_text("import sys\nsys.stdin.readline()\n")
    transport = StdioMcpTransport(["python", str(empty)])
    with pytest.raises(McpError, match="closed the stream"):
        await transport.request("initialize")
    await transport.close()
