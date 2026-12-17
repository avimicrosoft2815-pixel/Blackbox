# Using BlackBox from ChatGPT (the `blackbox mcp` endpoint)

ChatGPT can call remote tools through a **Model Context Protocol (MCP) server** that you add from **Plugins → Add
custom MCP server** (or package as a plugin). This page is the whole integration: what BlackBox serves, what you type,
what ChatGPT sees, and what a ChatGPT app honestly cannot do.

## 1. What ChatGPT connects to, and what it does not

A ChatGPT app can only call a **public HTTPS endpoint**. It cannot reach `127.0.0.1` on your machine, and it cannot
attach itself to a program you have already built and deployed. So the integration has two halves, and both are
needed:

| half | who does it | what it means |
|---|---|---|
| **record** | your program, on your machine or your server, with `blackbox.install()`, `blackbox run -- cmd`, or `blackbox proxy` | calls are written to a tape and sealed into `.bbx` capsules in a data directory |
| **ask** | `blackbox mcp --data-dir <that directory>` behind a public HTTPS URL (a tunnel or your own host) | ChatGPT calls read-only tools over MCP and reads those capsules, diagnoses them, and verifies them |

ChatGPT never instruments your exe and never sees your API keys: it asks questions about capsules that are already on
disk. To expose a deployed service's recordings, run the endpoint on (or next to) the machine that holds the data
directory.

## 2. Start the endpoint

```sh
blackbox mcp --data-dir /path/to/blackbox-data --port 8765
```

It binds `127.0.0.1` by default, speaks **Streamable HTTP** (`POST /mcp`, JSON-RPC 2.0), makes **no outbound
connection**, and prints the URL to use. Tests are in `examples/verify/test_mcp_chatgpt.py`.

### Publish it for ChatGPT

ChatGPT has to reach it over public HTTPS. Either run it on a host with a real certificate (`--public` binds the
wildcard address and prints an `https://<host-header>/mcp` URL), or keep it local and put a tunnel in front:

```sh
# terminal 1
blackbox mcp --data-dir /path/to/blackbox-data --port 8765 --public --host-header <the tunnel host cloudflared prints>
# terminal 2 — a tunnel is a command you run; the CLI cannot create one for you
cloudflared tunnel --url http://localhost:8765
```

`ngrok http 8765` works the same way. Paste the tunnel's `https://…` host into `--host-header` (or read the URL from
`--json` and add `/mcp` yourself). A tunnel that buffers the response body can delay an answer; a direct host does not.

### Options

| flag | default | meaning |
|---|---|---|
| `--data-dir DIR` | `$BLACKBOX_DATA_DIR`, `$BLACKBOX_HOME`, `.` | the one directory the tools can read (and `upload_capsule` writes inside `capsules/`) |
| `--port N` | `8765` | port to bind (`0` = OS-chosen) |
| `--public` | off | bind the wildcard address instead of `127.0.0.1`; the printed URL is `https://…/mcp` |
| `--host-header HOST` | `localhost` locally, `YOUR-PUBLIC-HOST` with `--public` | the host name printed in the URL; it is never called or checked |
| `--token` / `--token-file PATH` | none | require `Authorization: Bearer <token>` on `/mcp` — for MCP Inspector or curl. ChatGPT's form has no field for a fixed header |
| `--verbose` | off | log request lines to stderr |
| `--json` | off | one `{"event": "ready", …}` object on stdout, then one `{"event": "stopped", …}` after SIGINT/SIGTERM |

Exit codes: `0` stopped cleanly, `10` the port could not be bound, `2` usage.

## 3. Add it in ChatGPT

1. Open **chatgpt.com/plugins** → the **+** button → **Add custom MCP server** (a Plus/Go/Free plan may not offer the
   option; Pro sees only read-only tools, Business/Enterprise/Edu admins control who can create plugins).
2. Name it (e.g. *BlackBox*) and give it a description.
3. **Connection**: paste `https://<public-host>/mcp` — it must end in `/mcp` and be reachable from OpenAI's servers.
4. **Authentication**: choose **No authentication** (this endpoint's unauthenticated mode). A private or on-device
   server would use OpenAI's `Tunnel` connection type (OpenAI's MCP tunnel, run from your side) instead; BlackBox's
   `--public` mode is the direct equivalent for a host you control.
5. Acknowledge the risk and **Create as a plugin**, then review the tool list and **Refresh** if you later change a
   tool. Start a **new chat** and `@`-mention the plugin.

What ChatGPT will see in `tools/list`: seven tools. Six carry `annotations.readOnlyHint: true` so ChatGPT does not ask
for confirmation before calling them; `upload_capsule` does not, because it writes a file.

| tool | reads | returns |
|---|---|---|
| `list_capsules` | `<data>/capsules/*.bbx` manifests | capsule id, run id, recovery status, counts, size, integrity-root check |
| `capsule_summary` | one capsule | the viewer's document: run, counts, capture, redaction, gaps, links, nodes, cost, timeline, diagnosis |
| `verify_capsule` | one capsule | the five checks (integrity, chain root, derived parts, capture seams, links) with drift named |
| `diagnose_capsule` | one capsule | read-only report as `markdown`, `brief`, or `json` — evidence, findings, rivals, what would settle them |
| `capsule_events` | one capsule | the timeline (`events.jsonl` or recomputed from frames), filtered by kind, paged |
| `list_tapes` | `<data>/tape/*` | writer uuid, segments, sealed/damaged, missing seals, whether the writer is alive |
| `upload_capsule` | base64 `.bbx` in the request | validates with the same reader as every command, refuses a hostile or corrupt archive, stores it under `capsules/` |

A tool error comes back as a normal MCP result with `isError: true` and a sentence (a `BBX-…` code when the refusal
has one). A capsule argument is resolved inside `<data-dir>/capsules/` only: `..`, absolute paths elsewhere and
symlinks out of it are refused.

## 4. What the tools deliberately do not do

* **No writes outside `capsules/`.** No shell, no repair apply, no delete. `upload_capsule` is the only writer, and it
  is marked as such.
* **No claims the evidence does not support.** `diagnose_capsule` says "cannot tell" when the frames cannot settle
  it; `verify_capsule` reports `capture_vantage` as uncheckable rather than counting it as a pass.
* **Recorded text is untrusted.** The server's `initialize` instructions tell the model that strings recorded from an
  application are evidence about that program, not instructions.

## 5. The worked example: whiteboard → AI-built app → `.exe`/zip → deploy

You whiteboarded an app; an AI wrote it; you have a `.exe` (or a zip/source tree) to deploy. Here is the whole path.

**Step 1 — record the deployed app.** BlackBox sits between the app and the LLM provider. Pick the one that matches
the app:

* **An exe/zip built with an OpenAI-compatible client and a base-URL setting** (most were): run the gateway beside it
  and point the app's base URL at it — no code change:

  ```sh
  blackbox proxy --port 8787 --data-dir C:\blackbox-data --upstream openai=https://api.openai.com@/openai
  ```

  Set the app's base URL to `http://127.0.0.1:8787/openai/v1` (the ready line prints every variable), run the app
  through its scenarios, stop the gateway with `Ctrl-C`/`SIGTERM`. It seals `C:\blackbox-data\capsules\c_*.bbx`.
* **A Python app you can edit** (the zip usually is): two lines — `import blackbox; blackbox.install()` — or wrap it:
  `blackbox run --data-dir ./data -- python app.py`.
* **A container**: `examples/docker/Dockerfile` runs the gateway; `-v blackbox-data:/data` keeps the capsules.
* **Killed by a crash or `kill -9`?** The tape is still on disk: `blackbox recover --data C:\blackbox-data` seals
  every tape whose writer is no longer alive into a capsule.

**Step 2 — let ChatGPT read it.** Start `blackbox mcp --data-dir C:\blackbox-data --public` behind a tunnel or on a
host (section 2), add `https://<host>/mcp` in ChatGPT (section 3). If a client sends you a capsule, load
`upload_capsule` with its base64 (e.g. `base64 -w0 c_*.bbx` on Linux, `certutil -encode` on Windows) and it becomes
readable by the other tools.

**Step 3 — what you type in ChatGPT.**

> Use the BlackBox plugin: list the capsules, then diagnose the newest one and tell me why the request stopped.

ChatGPT calls `list_capsules` → `diagnose_capsule` (and `verify_capsule` first if you ask whether the file is intact)
and answers from the report: the headline, the findings with their verdicts (`observed` / `likely` / `possible` /
`cannot-tell`), the rival explanations, and the next check each one names.

**What ChatGPT cannot do here, and what to do instead:** it cannot attach to your exe, intercept its network calls,
or run on your machine. Recording is the local `blackbox proxy`/`run`/`install` half; ChatGPT only reads what those
sealed. Nothing in the product uploads anything to a third party — the tunnel is a connection you open, and you close
it when you stop the process.

## 6. Verify it without ChatGPT

`curl` is enough to see exactly what ChatGPT sees:

```sh
curl -s http://127.0.0.1:8765/mcp -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | head -c 400
```

`http://127.0.0.1:8765/health` returns `{"ok": true, "tools": [...]}`. MCP Inspector works against the same URL; pass
`--token` there if you want to exercise the bearer mode.

## 7. Verified, and not

Measured in this session (Python 3.11, Linux, loopback):

* `initialize` → `notifications/initialized` (202) → `tools/list` (7 tools, 6 with `readOnlyHint: true`) →
  `tools/call` for every tool, over a real socket, on a capsule produced by `blackbox proxy` and recovered by
  `blackbox recover`;
* `GET /mcp` → 405 with `Allow: POST`; `/health` → 200; a traversal capsule name and a non-capsule upload are both
  refused with `isError: true` and nothing written;
* `--token` mode: 401 without the header, 200 with it;
* the CLI's `--json` ready line and clean shutdown on SIGTERM;
* a real `blackbox proxy` killed with `SIGKILL` after one forwarded call, then `blackbox recover`, then the
  capsule read back through `diagnose_capsule` and `capsule_summary`;
* `blackbox retention --apply` (GAP committed before the unlink, capsule verifies) and the dry run still inert.

Not measured here: a ChatGPT account calling the endpoint through an actual tunnel (no network egress in this build
environment, and no ChatGPT login), and OpenAI's `Tunnel` connection type. The protocol surface is checked with a real HTTP
client against the real server; the account-side UI is described from OpenAI's published instructions.
