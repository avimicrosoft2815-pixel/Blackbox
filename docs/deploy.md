# Deploy BlackBox

BlackBox is a local-first recorder: the tape lives on the machine that made the calls, and a capsule is a file you
choose to move. This page is about where that file lives in each of the four shapes a service is deployed in, and what
each shape costs.

## Where the data directory must live

`blackbox run` writes under its working directory; `blackbox proxy` writes under `--data-dir` (or
`$BLACKBOX_DATA_DIR`, `$BLACKBOX_HOME`); `blackbox.install()` writes under `$BLACKBOX_HOME` or `.blackbox`. All of
them want the same three properties of that directory:

* **writable by the process that records**, with `0700` directories and `0600` files (the writer sets them);
* **a real filesystem**, not a network mount with week-long fsync semantics — `sync_ms` and the durability class
  (see `docs/guarantees.md`) assume a local disk; NFS or SMB is outside what the writer's fsync/replace path was
  designed and tested for;
* **not `/tmp`** unless you recover at the end of the unit of work: a container restart or a frozen sandbox takes
  `/tmp` with it, and a tape that vanished before recovery is a capsule that was never written.

A tape is ~16 MiB per segment (`DEFAULT_SEGMENT_BYTES`) and a capsule is the compressed size of the segments it
seals. `blackbox retention` explains what a retention pass would delete from a directory and deletes nothing unless
you add `--apply`, which reopens the tape's writer, commits the `GAP` that declares the hole, then unlinks the
victims (see `docs/cli.md`, "Why `retention` only deletes with `--apply`"). Capsules themselves are files: removing a
whole capsule is your script's job.

## Shape 1 — a process on a machine: `blackbox run`

```sh
blackbox run --data-dir /var/lib/blackbox -- python worker.py
```

The launcher opens a tape, points the child's HTTP clients at a loopback proxy (`--no-proxy` to opt out), starts the
child, watches for a stall, recovers the tape the moment the child exits (including when it is killed), and returns
the child's exit code verbatim. `--json` prints one object after the child exits. Nothing needs to be installed in
the child beyond the repository's own package: the launcher puts a temporary `sitecustomize` on `PYTHONPATH` and
removes it afterwards.

Limits: the launcher supervises the proxy as a thread, so a dead listener is re-bound within the budget the
supervisor's watchdog asserts; if the launcher process itself is killed, recovery of the tapes it left is the next
`blackbox run`'s or a manual `blackbox.rec.recovery.recover(data_dir)` call's job.

## Shape 2 — a long-lived service: the standalone gateway

```sh
blackbox proxy --port 8787 --data-dir /var/lib/blackbox \
    --upstream openai=https://api.openai.com@/openai
```

Run it under your process supervisor (systemd, supervisord, a container entrypoint) with `SIGTERM` as the stop signal.
On `SIGTERM` it stops the listener, writes `RUN_END`, closes its tape, recovers it, and prints one line per capsule
(`blackbox proxy: sealed run r_... -> /var/lib/blackbox/capsules/c_....bbx`). A `SIGKILL` leaves the tape unsealed and
no capsule: the next `blackbox proxy` on the same data directory does **not** seal it (a tape with no `RUN_END` may
belong to another live writer), so recover it explicitly with `blackbox.rec.recovery.recover(data_dir, writer_uuid)`
or by listing tapes with `blackbox doctor --locks` and running the recovery step. This is the same rule the plan
states for a standalone proxy: a process killed mid-stream leaves a tape with `MODEL_REQUEST` and committed chunks,
and recovery classifies it `INTERRUPTED_PROXY`.

### systemd unit (written here, not run here)

```ini
[Unit]
Description=BlackBox gateway
After=network-online.target

[Service]
ExecStart=/usr/local/bin/blackbox proxy --port 8787 --data-dir /var/lib/blackbox
Environment=OPENAI_API_KEY=...
Restart=always
KillSignal=SIGTERM
TimeoutStopSec=30
User=blackbox
StateDirectory=blackbox

[Install]
WantedBy=multi-user.target
```

`KillSignal=SIGTERM` is the important line: the gateway seals and recovers on `SIGTERM` and writes no capsule on
`SIGKILL`. `TimeoutStopSec` must be at least the listener's drain budget plus the recovery time (the drain is bounded
at 2 s; recovery of a small tape is tens of milliseconds).

### A sidecar beside the service

A container or VM that already runs the gateway can be the sidecar for an app container on the same loopback network.
Point the app's `OPENAI_BASE_URL` (and the rest of the table in `docs/integrate.md`) at the sidecar's listener. If the
app runs on the host and the gateway in a container, publish the port to the host's loopback only:

```sh
docker run --rm -p 127.0.0.1:8787:8787 -v blackbox-data:/data blackbox-proxy
```

The gateway inside the container binds the container's wildcard address (`--bind 0.0.0.0 --bind-unsafe`), because a
listener on the container's own loopback is unreachable from the host; the `-p 127.0.0.1:` prefix is what keeps it
off the LAN. The gateway has **no authentication** — anyone who can reach the port can spend the upstream credentials
it forwards — so `-p 8787:8787` (all interfaces) is a mistake, not a shortcut.

## Shape 3 — a container image

`examples/docker/Dockerfile` builds an image whose entrypoint is `blackbox proxy` on port 8787 with `/data` as its
volume. It is **written, not built, here**: this repository's build session has no container engine, so the only
claim is that the commands in the file are what a Docker host would run. Build it on a machine with Docker:

```sh
docker build -f examples/docker/Dockerfile -t blackbox-proxy .
docker run --rm -p 127.0.0.1:8787:8787 -v blackbox-data:/data -e OPENAI_API_KEY=... blackbox-proxy
```

The image installs the package from the build context (`pip install --no-deps .`), not from a registry. Since
0.1.0 the `release` workflow also builds this image and pushes `ghcr.io/avimicrosoft2815-pixel/blackbox:0.1.0` and `:latest` to GitHub Container
Registry on a `v*` tag — see the Actions run for the tag — so a Docker host can also:

```sh
docker run --rm -p 127.0.0.1:8787:8787 -v blackbox-data:/data -e OPENAI_API_KEY=... ghcr.io/avimicrosoft2815-pixel/blackbox:0.1.0
```

The volume is not optional: capsules are written inside the container's `/data`, and a container removed without one
takes its capsules with it.

## Shape 4 — serverless

`blackbox.serverless.wrap(handler, on_capsule=...)` wraps one invocation:

```python
from blackbox import serverless

def ship(document):
    if document["capsule"]:
        upload(document["capsule"], key=f"bbx/{document['run']}.bbx")

@serverless.wrap(on_capsule=ship)
def handler(event, context):
    ...
```

Each invocation is its own sealed run; the capsule is handed to `on_capsule` and the tape under `/tmp` is removed
afterwards. The wrapper recovers the previous invocation's leftover tape at the start of the next one and reports a
crossed boundary with `completeness: "unknown_serverless"` when a sandbox was destroyed outright. The measured cost
of the seal is about **205.7 ms per invocation** (`bench/results/2026-11-16-serverless-1000.json`): a latency budget
that cannot afford that should sample invocations rather than discover the cost in production. A sandbox the platform
tears down takes its tape with it; only shipping the capsule from `on_capsule` survives.

## Where the capsules go next

A capsule is a self-contained `.bbx` file. From a container or a server, a capsule leaves the box by one of:

* **a file copy**: the volume's `capsules/` directory, or `on_capsule` uploading it (only the serverless wrapper calls
  a callback; the gateway writes the file and prints its path, so a log/upload sidecar watches `capsules/`);
* **`blackbox view <capsule>`**: one offline HTML page, written locally, with no network fetch — open it on a
  workstation;
* **`blackbox diagnose <capsule>`**: a read-only incident report (Markdown), plus `--brief PATH` for a repair brief
  and `--json` for a machine-readable report;
* **`blackbox capsule verify <capsule>`** and **`blackbox verify <capsule>`**: check the capsule's own integrity root
  and its derived parts without trusting the machine that wrote it.

Every one of these reads the file locally; none of them makes a network call. `blackbox serve <capsule>` can serve
one capsule's viewer page on loopback for a browser that refuses `file://`.

## What is published, and what is not

Be honest with the person deploying this:

* **0.1.0 is published on the GitHub Releases page** (https://github.com/avimicrosoft2815-pixel/Blackbox/releases/tag/v0.1.0): the wheel, the source
  distribution, the Linux `.deb`, the Windows installer and `SHA256SUMS`. Install the wheel by URL:
  `pip install "https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl"`;
* **nothing is published on PyPI, and the name is the reason** — the PyPI project `blackbox-recorder` is an unrelated
  program (`0.4.3`), so `pip install blackbox-recorder` installs that one. Use the release-wheel URL above until the
  name question is settled by the owner;
* **the container image is built and pushed to GHCR by the `release` workflow on a `v*` tag**
  (`ghcr.io/avimicrosoft2815-pixel/blackbox:0.1.0`), or build `examples/docker/Dockerfile` yourself;
* **the `LICENSE` file is in the tree** — Apache-2.0, matching `pyproject.toml`;
* **Windows and macOS are not measured by hand** (`docs/STATUS.md` says so), and a macOS cell in
  `docs/attach.md` says `unverified` until a run puts a date and a version on it;
* **the gateway has no authentication and no TLS on its listener** — it is a loopback hop; the TLS it terminates is
  the upstream's, verified by default (`--insecure-upstream` opts out for one route, for local servers only).

## Verified in this session

* A gateway run against the repository's `cap_sdk.mock_provider` (`--upstream mock=<loopback>@/mock --no-defaults
  --json`) started, forwarded one request, stopped on `SIGTERM`, and wrote a capsule that `blackbox verify` accepted.
* The standalone gateway wrote `RUN_START` with `source: "proxy"`, a `MARK`, and `RUN_END`; its tape's meta page
  carries `vantage = 2` (proxy).
* The Dockerfile, the systemd unit and the `docker run` lines above were **not executed** (no container engine, no
  systemd in this session). They are the commands a host would run, and `examples/docker/Dockerfile` says so at the
  top.
