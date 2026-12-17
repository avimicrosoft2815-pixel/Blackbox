"""The ChatGPT-facing MCP endpoint (`blackbox mcp`, documented in `docs/chatgpt.md`).

`blackbox.mcp.server` is a listener outside `ui/` and `proxy/`, declared in `tests/_capture_policy.py` (`SERVERS`)
because a client that cannot reach this machine cannot call a tool on it. It makes no outbound connection: every
tool reads the data directory the command was started with, and one tool validates an uploaded capsule into it.
"""
