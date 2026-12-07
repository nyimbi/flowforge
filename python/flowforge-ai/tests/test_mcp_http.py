"""U12: MCP pagination, notifications, confirmation, resources and HTTP transport."""

from __future__ import annotations

import pytest

from flowforge_ai.mcp import McpError, McpPrompt, McpResource, McpToolClient
from flowforge_ai.mcp_http import StreamableHttpMcpTransport


class _Transport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.notifications = []

    async def request(self, method, params=None):
        self.calls.append((method, params))
        return self.responses.pop(0)

    async def close(self):
        return None


def _tools(names, cursor=None):
    return {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in names],
            **({"nextCursor": cursor} if cursor else {})}


async def test_tools_pagination_and_notifications():
    transport = _Transport([
        {"protocolVersion": "2025-11-25"},
        _tools(["a"], cursor="next"),
        _tools(["b"]),
        _tools(["c"]),
        {"content": [{"type": "text", "text": "ok"}]},
    ])
    client = McpToolClient(transport)
    assert [tool.name for tool in await client.list_tools()] == ["a", "b"]
    assert transport.calls[1] == ("tools/list", None)
    assert transport.calls[2] == ("tools/list", {"cursor": "next"})
    assert client.tools_generation == 1

    transport.notifications.append({"method": "notifications/tools/list_changed"})
    result = await client.call_tool("a", {})
    assert result.as_text() == "ok"
    assert [tool.name for tool in client._tools.values()] == ["c"]
    assert client.tools_generation == 2
    assert client.consume_notifications() == 0


async def test_confirmation_and_resources():
    declined_transport = _Transport([
        {"protocolVersion": "2025-11-25"}, _tools(["a"]),
    ])
    declined = McpToolClient(declined_transport, confirm=lambda name, args: False)
    with pytest.raises(McpError, match="declined"):
        await declined.call_tool("a", {})

    transport = _Transport([
        {"protocolVersion": "2025-11-25"}, _tools(["a"]),
        {"resources": [{"uri": "file:///a", "name": "A", "mimeType": "text/plain"}]},
        {"prompts": [{"name": "summarise", "description": "Summarise"}]},
    ])
    client = McpToolClient(transport)
    await client.list_tools()
    resources = await client.list_resources()
    prompts = await client.list_prompts()
    assert resources == [McpResource("file:///a", "A", "text/plain")]
    assert prompts == [McpPrompt("summarise", "Summarise")]


class _Response:
    def __init__(self, *, text="", body=None, content_type="application/json"):
        self.text = text
        self._body = body
        self.headers = {"content-type": content_type}

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class _HttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    async def post(self, url, *, json, headers):
        self.calls.append((url, json, headers))
        return self.responses.pop(0)

    async def aclose(self):
        self.closed = True


async def test_http_transport_json_and_sse():
    client = _HttpClient([
        _Response(body={"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}),
        _Response(text='data: {"jsonrpc":"2.0","id":2,"result":{"ok":2}}',
                  content_type="text/event-stream"),
        _Response(body={"jsonrpc": "2.0", "id": 3, "error": {"message": "nope"}}),
        _Response(body={"jsonrpc": "2.0", "id": 99}),
    ])
    transport = StreamableHttpMcpTransport(
        "https://mcp.example/test", authorization_header="Bearer t", client=client,
    )
    assert await transport.request("tools/list") == {"ok": True}
    assert await transport.request("tools/call") == {"ok": 2}
    assert client.calls[0][2]["Authorization"] == "Bearer t"
    with pytest.raises(McpError, match="nope"):
        await transport.request("tools/list")
    with pytest.raises(McpError, match="id mismatch"):
        await transport.request("tools/list")
    await transport.close()
    assert client.closed is False  # injected clients are owned by the host


@pytest.mark.parametrize("text,expected", [
    ("", "empty MCP event stream"),
    ("data: not-json", "invalid MCP event stream"),
])
def test_sse_errors(text, expected):
    transport = StreamableHttpMcpTransport("https://x", client=_HttpClient([]))
    with pytest.raises(McpError, match=expected):
        transport._parse_sse(text)


def test_http_transport_validation():
    with pytest.raises(McpError, match="http or https"):
        StreamableHttpMcpTransport("ftp://x")


async def test_stdio_notification_dispatch():
    from flowforge_ai.mcp import StdioMcpTransport

    class _Stream:
        def __init__(self, lines):
            self.lines = list(lines)

        async def readline(self):
            return self.lines.pop(0).encode()

        def write(self, data):
            return None

        async def drain(self):
            return None

    class _Proc:
        def __init__(self, lines):
            self.stdin = _Stream([])
            self.stdout = _Stream(lines)

        async def wait(self):
            return 0

    transport = StdioMcpTransport(["python"])
    transport._process = _Proc([
        '{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}',
        '{"jsonrpc":"2.0","id":1,"result":{"ok":true}}',
    ])
    assert await transport.request("tools/list") == {"ok": True}
    assert transport.notifications[0]["method"] == "notifications/tools/list_changed"


async def test_async_confirmation_allowed():
    transport = _Transport([
        {"protocolVersion": "2025-11-25"}, _tools(["a"]),
        {"content": [], "isError": False},
    ])

    async def confirm(name, args):
        return True

    client = McpToolClient(transport, confirm=confirm)
    await client.list_tools()
    result = await client.call_tool("a", {})
    assert result.is_error is False


async def test_http_transport_owned_client_and_notification(monkeypatch):
    import httpx as _httpx

    client = _HttpClient([
        _Response(body={"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}),
        _Response(body={"jsonrpc": "2.0", "id": 2, "result": {}}),
    ])
    monkeypatch.setattr(_httpx, "AsyncClient", lambda **kwargs: client)
    transport = StreamableHttpMcpTransport("https://x")
    assert await transport.request("tools/list") == {}
    assert transport.notifications
    assert await transport.request("tools/list") == {}
    await transport.close()
    assert client.closed is True


async def test_http_transport_invalid_json_and_error_message():
    client = _HttpClient([
        _Response(text="not json"),
        _Response(body={"jsonrpc": "2.0", "id": 2, "error": {}}),
    ])
    transport = StreamableHttpMcpTransport("https://x", client=client)
    with pytest.raises(McpError, match="invalid MCP http response"):
        await transport.request("tools/list")
    with pytest.raises(McpError, match="MCP error"):
        await transport.request("tools/list")


async def test_http_transport_transport_error():
    class _Broken:
        async def post(self, *args, **kwargs):
            raise RuntimeError("down")

    transport = StreamableHttpMcpTransport("https://x", client=_Broken())
    with pytest.raises(McpError, match="transport failed"):
        await transport.request("tools/list")


async def test_http_request_with_params_and_non_dict_payload():
    client = _HttpClient([_Response(body=["not", "a", "dict"])])
    transport = StreamableHttpMcpTransport("https://x", client=client)
    with pytest.raises(McpError, match="invalid MCP http response"):
        await transport.request("tools/list", {"cursor": "c"})
    assert client.calls[0][1]["params"] == {"cursor": "c"}
