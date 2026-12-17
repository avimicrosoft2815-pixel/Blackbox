# Integrate BlackBox into a product

This is the one page a product team follows. There are three ways in, and each answers a different question:

| your program is | use | what you change |
|---|---|---|
| Python, calling `openai`, `anthropic` or plain `httpx` | `import blackbox; blackbox.install()` (in-process SDK seam) | two lines at start-up |
| any language, any framework, a container, a service | the standalone `blackbox proxy` gateway | one base-URL variable per client |
| a Python command you can wrap without editing it | `blackbox run -- python app.py` | nothing; the launcher sets the environment |
| a coding agent whose hooks you already wire | `blackbox ingest --tool T --event E` | one hook command |

All four write the same tape format and produce the same `.bbx` capsule, so `blackbox ls`, `blackbox verify`,
`blackbox view`, `blackbox diagnose` and `blackbox capsule verify` work on any of them.

## 1. In-process: the root API

```python
import blackbox

blackbox.install()                 # opens a tape (under $BLACKBOX_HOME or .blackbox) and puts the seam on this process
try:
    ...                            # your normal openai / anthropic / httpx calls
finally:
    blackbox.shutdown()            # RUN_END, close, keeper stopped
```

`install()` is idempotent, refcounted, thread-safe and fail-open: a data directory it cannot use leaves your program
running and reports `enabled: False` with the reason. The seam is chosen by a preflight over the installed client
libraries (httpx event hooks, httpx transport, or the SDK's public methods) and the choice is recorded in the
capsule's `capture_seam` — a call captured through the httpx seam records the bytes that crossed the socket.

Every name below is on the package root and resolved lazily from `blackbox.api`:

| call | what it records |
|---|---|
| `blackbox.install(data_dir=..., mode=...)` | opens the tape and installs the capture seam |
| `blackbox.shutdown()` | writes `RUN_END`, closes the tape |
| `@blackbox.workflow(name=...)`, `@blackbox.agent(...)`, `@blackbox.tool(...)`, `@blackbox.retrieval(...)` | a labelled node around a function (sync or async) |
| `with blackbox.run("job"):`, `with blackbox.step("fetch"):` | a labelled node around a block |
| `blackbox.mark("flag", why="...")` | an annotation frame a reviewer sees |
| `blackbox.freeze("reason")` | records the request for a snapshot (the keeper decides; see `docs/triggers.md`) |
| `blackbox.handled_error(exc)`, `blackbox.capture(...)`, `blackbox.current()` | a swallowed error, a node carrying fields, the live run id |
| `blackbox.recording()` | a context that keeps the tape open across `uninstall()` |

The tape is not a capsule until it is recovered: run the script under `blackbox run` (which recovers every tape of
its run) or call `blackbox.rec.recovery.recover(data_dir)`. `examples/openai_python.py` does the latter.

A call that your seam captures is recorded with its fingerprints, timing, chunk sizes and — per the content mode —
its text. The default content mode is `hash`: the tape keeps fingerprints and byte counts, not the prompt and not the
answer. `BLACKBOX_CONTENT=full` keeps the text; `BLACKBOX_CONTENT=off` keeps counts only. Redaction follows the
pattern table in `src/blackbox/patterns.py` and runs before a chunk is written.

## 2. Out of process: the standalone gateway

```sh
blackbox proxy --port 8787 --data-dir ./data --upstream openai=https://api.openai.com@/openai
```

It prints a ready line with the exports to copy, works until `Ctrl-C` (or `SIGTERM`), and on stop writes `RUN_END`,
closes its tape, recovers it, and prints one line per sealed capsule:

```
blackbox proxy: listening on http://127.0.0.1:8787 (routes: openai, anthropic, ollama, gemini; default openai; run r_...; data /.../data)
export ANTHROPIC_BASE_URL=http://127.0.0.1:8787/anthropic
export BLACKBOX_PROXY=1
export BLACKBOX_PROXY_URL=http://127.0.0.1:8787
export BLACKBOX_RUN_ID=r_...
export GOOGLE_GEMINI_BASE_URL=http://127.0.0.1:8787/gemini
export OLLAMA_HOST=http://127.0.0.1:8787/ollama
export OPENAI_BASE_URL=http://127.0.0.1:8787/openai/v1
```

Point your client at those variables and nothing else changes:

| client | variable | value the gateway prints |
|---|---|---|
| OpenAI Python / Node SDK, or anything OpenAI-compatible | `OPENAI_BASE_URL` | `http://127.0.0.1:<port>/openai/v1` |
| Anthropic SDK | `ANTHROPIC_BASE_URL` | `http://127.0.0.1:<port>/anthropic` |
| Ollama | `OLLAMA_HOST` | `http://127.0.0.1:<port>/ollama` |
| Google Gemini SDK | `GOOGLE_GEMINI_BASE_URL` | `http://127.0.0.1:<port>/gemini` |
| a client with no variable at all | its `base_url` argument | `http://127.0.0.1:<port>/<route>` |

The route name in the path is the upstream's name in the table. `--upstream name=url@/prefix` adds a route; the
table is the egress allowlist (the gateway connects to a configured destination and nothing else — a request for a
path that matches no route is refused with `502` and an `x-blackbox-error` header, `BBX-E140`).
`--upstream openai=<url>` replaces the built-in `openai` route; `--no-defaults` keeps only the routes you named.

`--json` prints one JSON object on stdout when the listener is up (`{"event": "ready", "url": ..., "routes": [...],
"exports": {...}, "run_id": ..., "data_dir": ..., "pid": ...}`) and one after shutdown (`{"event": "stopped", ...,
"capsules": [...]}`), with every human notice on stderr. That is what a script reads to start the gateway, copy its
URL, wait for the capsules, and pick up `capsule_path`. A refused route table or a listener that cannot bind exits
**10**; a usage error exits **2**; a clean stop exits **0**.

The gateway strips every `x-blackbox-*` header before forwarding, in both directions. It has **no authentication**:
bind it to loopback (the default), and in a container publish the port to the host's loopback only
(`-p 127.0.0.1:8787:8787`) — see `docs/deploy.md`.

What the gateway records, per forwarded request: a `NODE_OPEN`/`NODE_CLOSE` pair of its own (`owner: "proxy"`), a
`MODEL_REQUEST` with the method, path, header fingerprints and body hash, one `MODEL_CHUNK` per data chunk of the
response, and a `MODEL_RESPONSE` (or `MODEL_ERROR`) with status, byte count, chunk count and the ending the proxy could
verify. It does not see your application's own reads, so a capsule from the gateway alone cannot say whether the
application consumed the bytes — `blackbox diagnose` prints that as a `cannot-tell` finding rather than assuming.

## 3. One run, two taps: linking the gateway to an in-process tape

A call that goes through the gateway can also be recorded by the in-process seam. The two tapes are joined by the run
id they both name:

* the gateway's own run id is on its ready line (`BLACKBOX_RUN_ID`). A client that sends `x-blackbox-run` with that
  value (the in-process seam does so automatically when `BLACKBOX_PROXY=1` and `BLACKBOX_RUN_ID` are set, and the
  Node/curl examples set the header by hand) produces an **exact** link: the same run id on both sides.
* `blackbox proxy --run r_<id>` makes `<id>` the gateway's run id, so a tape in the same data directory that names
  `<id>` links to it by the same rule.
* `blackbox proxy --run r_<id> --declared` keeps the gateway's own run id and records a **declared** link to `<id>`
  (the same statement `blackbox link a b` makes, written to `<data_dir>/links.declared.json`).
* With neither, the resolver may still produce an **inferred** link (a fingerprint match inside a ±2 s window) with its
  evidence in view; an inference never merges two runs.

`links.json` inside the capsule lists the links, with their class and confidence; `blackbox link` prints the same
graph from the tapes. A capsule carries no content edited after the fact: the links are a derived entry computed at
seal time.

## 4. Serverless

`blackbox.serverless.wrap(handler, on_capsule=...)` seals one capsule per invocation and hands it to your callback;
`/tmp` does not survive a cold start, so shipping the capsule is the callback's job. `docs/serverless.md` has the
cost (measured at about 206 ms per invocation) and the three things the wrapper cannot do.

## 5. What is recorded and what is not

| recorded | not recorded |
|---|---|
| every model call that crosses the seam: provider, path, model, fingerprints, stream flag, chunk count, bytes, timings, status, error, ending where verifiable | reads your application made from the response after the seam returned them |
| tool / retrieval / agent / workflow / step nodes from the decorators and context managers | node-to-node edges of your own application graph without the labelled nodes (see `docs/limitations.md`) |
| marks, handled errors, `RUN_START`, `RUN_END`, `MARK` frames | your program's own log lines, stdin/stdout, or files it opened |
| a content mode's text (default: hash only) | anything at all about a request that never reached a seam or the gateway |

The honest "not run here" list for this build is in `docs/limitations.md` and `docs/guarantees.md`; the defects still
open are in `docs/RELEASE-BLOCKERS.md`. Read those before relying on any single claim.

## 6. Verified in this session

These are the commands that were executed against the tree this page was written in, and what they returned:

* `blackbox proxy --port 0 --upstream mock=<loopback>@/mock --no-defaults --json` against the repository's
  `cap_sdk.mock_provider`: the ready line parses, one `POST /mock/v1/chat/completions` answers `200`, the capsule's
  manifest reports `capture.model_calls == 1`, `blackbox verify` reports five `ok` checks and one `declared`
  (`capture_vantage`), and `blackbox diagnose` prints an incident report with no crash.
* `import blackbox; blackbox.install()` with `openai==3.51.0` pointed at the mock provider: the preflight installs
  `httpx-hooks`, one call is recorded, `blackbox.shutdown()` closes the tape, and `recovery.recover` produces a
  capsule whose `capture.coverage == "FULL"`.
* `python examples/in_process_decorators.py` and `python examples/serverless_handler.py`: both seal a capsule that
  `blackbox ls` and `blackbox verify` accept.
* Not run here: Docker (no engine on the machine), macOS, Windows, a hosted provider (no network egress), and the
  Node example (`node` is present, but there is no key; it exits 0 with "skipped").
