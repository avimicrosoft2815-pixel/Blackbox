# BlackBox

**A local-first flight recorder for programs that call a model.** Run your app under it; if the app dies, the run is
already on disk, and you can read back what it was doing — offline, with no account and no server.

**Early (0.1.0).** One person built this with an agent in a sandbox. The published release is on GitHub Releases, not
PyPI; the gates in [`docs/gates/`](docs/gates/README.md) are not signed by an independent reviewer; and
[`docs/limitations.md`](docs/limitations.md) lists what has not been run by a person. On `4f59107` the CI passed all
eleven jobs — Linux, Windows and macOS on Python 3.11, 3.12 and 3.13, plus `docs` and `go-reader` — but nobody has used
the app on a Mac by hand.

## Install

**The published release is 0.1.0 on the [GitHub Releases page](https://github.com/avimicrosoft2815-pixel/Blackbox/releases/tag/v0.1.0)** — the wheel, the source distribution, the
Linux `.deb` and the Windows installer, with `SHA256SUMS`. It is **not on PyPI**: the name `blackbox-recorder` there
belongs to a different project, so a bare `pip install blackbox-recorder` installs that one and not this one. The
release notes are in [`docs/RELEASE-NOTES-0.1.0.md`](docs/RELEASE-NOTES-0.1.0.md).

The `v0.1.0` tag predates the app-link fix (`1aacbe0`), so the 0.1.0 assets are re-cut from the final `main` with
`tools/release/recut.sh v0.1.0` once the fix is merged; [`docs/LAUNCH.md`](docs/LAUNCH.md) is the checklist and the
check that the published wheel carries the fix.

**The library / CLI on any OS**, Python 3.11+ and nothing else at runtime — install the release wheel by URL:

```console
$ python3 -m venv .venv
$ .venv/bin/pip install "https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl"
$ .venv/bin/blackbox --version
blackbox 0.1.0 (format v2)
```

Add `[desktop]` to that requirement (`"blackbox-recorder[desktop] @ https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl"`) for the window's Python half; on
Debian/Ubuntu the window also needs `sudo apt install -y python3-gi gir1.2-webkit2-4.1`.

**The desktop app on Debian/Ubuntu** — download the `.deb` from the release page, or build it with
`tools/package/linux/build_deb.sh`:

```console
$ sudo apt install ./blackbox-recorder_0.1.0_amd64.deb     # the package is named blackbox-recorder: Debian's `blackbox` is an X11 window manager
$ blackbox desktop                                         # the viewer, in a window of its own
```

**Windows 10/11 (x64)** — download `BlackBox-Setup-0.1.0.exe` from the release page and run it. It installs for the
current user only and is **unsigned**, so SmartScreen will warn. macOS is experimental and wheel-only. `docs/desktop.md`
is the platform matrix — which rows have actually been run, and which are honest blanks.

**From a checkout** (development):

```console
$ python3 -m venv .venv
$ .venv/bin/pip install -e .
$ .venv/bin/blackbox --version
blackbox 0.1.0 (format v2)
```

Offline machines need `wheel` available too: `pip install -e . --no-build-isolation` otherwise stops with
`invalid command 'bdist_wheel'`.

## The four commands that matter

Run your program. `blackbox run` starts the recorder, points the model SDKs at a loopback proxy, and recovers both tapes
into capsules when the process is gone:

```console
$ blackbox run -- python3 app.py
call failed: InternalServerError
blackbox: run r_450df8d2e53c9928 · exit 3 · proxy http://127.0.0.1:40995 (5 vars exported) · sdk auto-import (sitecustomize) · recovered r_450df8d2e53c9928 → /tmp/demo/capsules/c_c5b8af497f2a5577.bbx (recovered, root 68ebe1e85480) and 1 more tape (sdk)
```

See what is there. `ls` reads each capsule's manifest — not its entries — so it still lists a capsule whose internals are
damaged, and says so:

```console
$ blackbox ls
CAPSULE             RUN                 STATUS                   EVENTS  SIZE
c_63ffefb68a33b87c  r_450df8d2e53c9928  recovered/PROCESS_DEATH  23      23.7 KiB
c_c5b8af497f2a5577  r_450df8d2e53c9928  recovered/PROCESS_DEATH  17      20.8 KiB
```

Read the incident. `diagnose` writes a report that separates what the frames **show** from what is **likely** and what
the capsule **cannot tell you**, and quotes recorded application text as untrusted input:

```console
$ blackbox diagnose capsules/ --out incident.md
$ blackbox view capsules/ --out incident.html     # one offline HTML page, no server, no network
```

Check the record. `verify` recomputes every check from the capsule's own bytes and exits 9 when one fails — a single
flipped byte in a segment is reported **by entry name**, not just as "corrupt":

```console
$ blackbox verify capsules/c_63ffefb68a33b87c.bbx
capsules/c_63ffefb68a33b87c.bbx
  ok   integrity
  ok   chain_root
  ok   derived_parts
  ok   capture_seam
  ---- capture_vantage  a capsule carries no meta page: the vantage is declared and cannot be recomputed here, so it is printed as unverified rather than counted as a pass
  ok   links_summary
blackbox verify: 1 capsule(s) verified; 1 check(s) declared, not checkable from a capsule
```

### Approving a fix

`diagnose` produces evidence and a brief; it never edits your code. A fix arrives as a proposal (from you or an agent),
and `repair` is the gate in front of it: `preview` prints the diff and a token bound to the proposal, the repository and
the current hash of every file it touches; `apply` refuses without that token, and refuses if any of those files changed
after the preview. Nothing is ever run except the tests you name at that moment.

```console
$ blackbox repair preview fix.json --repo .
$ blackbox repair apply fix.json --repo . --approve 43acebb6b1dd0ac17d4174c1de4c7ef1
wrote   app.py
originals saved in /tmp/demo/.blackbox-repair/backup-20261117T164351-43acebb6
nothing was run: this change is unverified until you run `blackbox repair verify --test …`
$ blackbox repair verify fix.json --repo . --test "python3 -m pytest -q"
PASS  exit   0    0.02s  python3 -m pytest -q
```

Data lives where you ran the app (`./tape/`, `./capsules/`); `--data-dir` puts it elsewhere. `blackbox ls`, `verify
--data` and `diagnose` read from the current directory when `--data`/`$BLACKBOX_DATA_DIR`/`$BLACKBOX_HOME` says nothing.

## What this does not do — read this before trusting it

- **Node-level edges need a node API on the app side.** The proxy opens a span of its own for each forwarded call and
  joins it to the app's node by a per-call id, so `openai` inside `blackbox.api.run` records **2 node-level edges**
  (app node ↔ proxy span, `node_join: exact`). A program with no node API — a Node client, or `openai`/`anthropic`
  used directly — gets **0 node-level
  edges**, and its `node_join` is `partial` or `unknown` rather than a guess (P3B-03,
  [`docs/node-edges.md`](docs/node-edges.md), `bench/results/2026-11-18-b4-node-edges.json`).
- **The SDK seam covers `openai`, `anthropic` and plain HTTP clients that honour the exported base URL** — a program with
  no instrumentation gets no node, and the capsule says so ("no node" is the honest answer, not a blank).
- **Importers:** only Phoenix has been tried, and it accepts `otlp/spans.pb` (200, read back intact) while rejecting
  `otlp/spans.json` (415). Langfuse, the OpenTelemetry Collector, Tempo, Jaeger and Phoenix's gRPC port 4317 are
  **untested** (`bench/results/2026-11-18-otlp-importers.json`).
- **Platforms:** Linux is measured here. **Every macOS cell is** a CI result only — the PR run on `4f59107`
  (`50091128625`) passed all three, and the push run on the merge commit `7c8b5cb` (`50091193661`) cancelled one macOS
  cell when the runner was lost; that flakiness is on record here. Nobody has run this on a Mac by hand: macOS is
  CI-passing and **untested** by hand, which are two different claims.
- **Durability is per failure class, not universal.** Process death is tested (500 randomized `SIGKILL` trials, 0
  violations); power loss is not claimed. See [`docs/guarantees.md`](docs/guarantees.md).
- **The watchdog is best-effort.** If the proxy dies, the listener comes back in p50 0.76 ms and the measured worst
  outage was 51.9 ms on Linux — with no universal 100 ms guarantee (defect 58).
- **A wide batch is delayed, and a very wide one is rejected — on purpose, and visibly.** The recorder holds at most
  512 connections and passes through at most 200 model requests at a time on a host with the usual 1024-descriptor
  budget, and **both numbers are planned from the descriptor budget the machine actually has** (a macOS shell that starts
  at 256 gets 96 connections and 64 in flight; a container with less gets less). Past the in-flight ceiling a request
  **waits** for a slot — nothing is dropped, and the wait is counted in the run's output. Past the connection ceiling, or
  after 60 s of waiting, the request is **rejected** with `503` and `x-blackbox-error: connection-limit` /
  `queue-timeout` plus a body line saying what to do; those requests never reach a provider. A run that hit either rule
  says so in one sentence after its summary, naming the delay and the rejection separately
  ([`docs/RELEASE-BLOCKERS.md`](docs/RELEASE-BLOCKERS.md) B3, defects 62, 69, 71, 72).
- **A client that disconnects while queued is noticed late.** The slot is returned and the departure is counted, but the
  request it abandoned may already have reached the provider, because the recorder cannot see a socket close while it is
  parked waiting for a slot. Mid-stream disconnects are recorded as such (`client_gone`).

## Where to read next

- [`docs/getting-started.md`](docs/getting-started.md) — eight steps from install to a finished incident, with what you should see.
- [`docs/deploy.md`](docs/deploy.md) — the gateway under a supervisor, the container image, serverless, and what is published.
- [`docs/desktop.md`](docs/desktop.md) — install, the window, the platform matrix, uninstall and what it keeps.
- [`docs/STATUS.md`](docs/STATUS.md) — every ticket, its test path, and its result.
- [`docs/guarantees.md`](docs/guarantees.md) — what survives which failure, and what is not claimed.
- [`docs/format.md`](docs/format.md) — the tape and capsule formats, byte by byte.
- [`docs/onboarding.md`](docs/onboarding.md) — three tasks for someone who has never seen this repository.
- [`docs/progress.md`](docs/progress.md) — the ledger of record.
- [`demo/blackbox-film/`](demo/blackbox-film/README.md) — the 55-second demo film, its Director Studio, and the synthetic
  incident it shows. `npm run studio` in that directory serves both the studio and the film, locally.
- [`demo/blackbox-film/journey/`](demo/blackbox-film/journey/README.md) — the 2-minute user-journey film: download, install,
  record, diagnose, repair, in the real app and the real CLI.

## Licence

Apache-2.0. `pyproject.toml` declares it and [`LICENSE`](LICENSE) is the license text in the tree.
