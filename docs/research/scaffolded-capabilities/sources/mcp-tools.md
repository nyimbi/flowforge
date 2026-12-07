# MCP 2025-11-25 Tools

- URL: https://modelcontextprotocol.org/specification/2025-11-25/server/tools
- Fetched: 2026-12-07
- Claim: clients discover tools with `tools/list` (supports a `cursor`); tools carry `name`, `description`, and `inputSchema` (JSON Schema); servers declare a `tools` capability with `listChanged`; the specification recommends a human in the loop with confirmation prompts for tool invocation.
- Excerpt: "To discover available tools, clients send a `tools/list` request... Each tool is uniquely identified by a name and includes metadata describing its schema... there SHOULD always be a human in the loop with the ability to deny tool invocations."
