# BlackBox 0.1.0 — what you can download, and what it has and has not been run against

**This is the first tagged release of BlackBox, a local-first flight recorder for programs that call a model.**
It is built from the `v0.1.0` tag (the `release` workflow's run for the tag is linked from this page), with the version
set to `0.1.0` and the `desktop` extra declared under `[project.optional-dependencies]`. The tag was re-cut from the
final `main` (after the app-link fix `1aacbe0`: links in the app page now resolve from the printed `/<token>/` URL) with
`tools/release/recut.sh v0.1.0`, so every asset on this page was built again from that tree. It is **not on PyPI** — the
name `blackbox-recorder` there belongs to a different project (`https://pypi.org/project/blackbox-recorder/`, `0.4.3`),
so the downloads on this release page are the published distribution. Read
[limitations.md](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/docs/limitations.md) before trusting it
with a production incident: the desktop window has not been opened on a real desktop, the Windows installer is unsigned,
and macOS is experimental.

## Files on this release

| File | What it is | How to use it |
|---|---|---|
| `blackbox_recorder-0.1.0-py3-none-any.whl` | the Python package (CLI, library, viewer, MCP endpoint), no runtime dependency | `pip install` the URL below |
| `blackbox_recorder-0.1.0.tar.gz` | the source distribution | `pip install` the URL below |
| `blackbox-recorder_0.1.0_amd64.deb` | Debian/Ubuntu desktop app: `/usr/bin/blackbox`, the window, a `.desktop` entry, the icon, the `.bbx` MIME type | `sudo apt install ./blackbox-recorder_0.1.0_amd64.deb` |
| `BlackBox-Setup-0.1.0.exe` | Windows 10/11 x64 installer, built on a Windows runner by the `package-windows` workflow (**unsigned**), 12.4 MiB | run it; SmartScreen will warn because there is no signature |
| `SHA256SUMS` | checksums of the wheel, the sdist and the `.deb` — the three files the `release` job attaches; the installer is attached afterwards by the Windows job and its sha256 is GitHub's own `digest` for that asset | `sha256sum -c SHA256SUMS` |

The `.deb` is named `blackbox-recorder` because Debian already has a package named `blackbox` (an X11 window manager)
that owns `/usr/bin/blackbox`; installing under that name would collide with it. The installed command is still
`blackbox`.

## Install, in the three shapes that work

**Python 3.11+ on any OS** (Linux, Windows, macOS) — the CLI, library, viewer page, gateway and MCP endpoint:

```sh
pip install "blackbox-recorder[capture] @ https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl"
blackbox --version          # blackbox 0.1.0 (format v2)
blackbox doctor
```

Add the desktop window's Python half with the `desktop` extra (on Debian/Ubuntu the window also needs
`sudo apt install -y python3-gi gir1.2-webkit2-4.1`; on Windows WebView2 already ships with Windows 10/11):

```sh
pip install "blackbox-recorder[desktop] @ https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl"
blackbox desktop --selftest
```

Or download the wheel and install it locally:

```sh
pip install "blackbox_recorder-0.1.0-py3-none-any.whl"
pip install "./blackbox_recorder-0.1.0-py3-none-any.whl[desktop]"
```

**Debian 12 / Ubuntu 22.04+ (x86_64)** — the desktop app with the window:

```sh
sudo apt install ./blackbox-recorder_0.1.0_amd64.deb
blackbox --version
blackbox desktop
```

**Windows 10/11 (x64)** — download `BlackBox-Setup-0.1.0.exe`, run it, follow the wizard. It installs for the current
user only (`%LOCALAPPDATA%\Programs\BlackBox`) and leaves recordings in `%LOCALAPPDATA%\BlackBox`. The installer is
unsigned: SmartScreen will show a warning.

## What was run for this release, and where

| Check | Where it ran | Result |
|---|---|---|
| `python -m build` → sdist + wheel, `0.1.0` | build sandbox, Debian 12, 2026-12-17 | built; wheel 132 files, `desktop` extra declared |
| wheel installs in a fresh venv with zero runtime dependencies, answers `--version`, `status --json`, `mcp --help`, `desktop --selftest` | the same sandbox, fresh venv | `blackbox 0.1.0 (format v2)`; `--selftest` reports `pywebview` missing until the extra is installed, then `window_backend: pywebview` and GTK missing, exit 3 |
| `blackbox-recorder[desktop]` from the wheel really pulls `pywebview 6.2.1` (+ `bottle`, `proxy-tools`, `typing_extensions`) | the same sandbox | installed; `desktop --selftest` then names only `python3-gi + gir1.2-webkit2-4.1` |
| a run, `ls`, `verify`, `diagnose`, `view` from the installed wheel | the same sandbox, `/tmp/smoke` | run exit 0, capsule recovered, `verify` exit 0 (5 ok, 1 declared), diagnosis written, 49 891-byte offline page with no `http://` in it |
| the `.deb` builds with `tools/package/linux/build_deb.sh`, extracts with `dpkg-deb -x`, and `usr/bin/blackbox --version` / `status` run from the extracted tree | the same sandbox + `tests/test_desktop_package.py` | 387 entries, 1.1 MiB; launcher works from the extracted tree |
| `sudo dpkg -i blackbox-recorder_0.1.0_amd64.deb` on Debian 12 | the same sandbox as root (2026-12-17) | installs `/usr/bin/blackbox`, `/usr/lib/blackbox/`, the `.desktop` entry, the icon and the `.bbx` MIME type; `/usr/bin/blackbox --version` prints `blackbox 0.1.0 (format v2)` and `desktop --selftest` reports `window_backend: pywebview`, only `python3-gi + gir1.2-webkit2-4.1` missing (exit 3) because this container has no GTK/WebKit. `dpkg` leaves the package unconfigured here because it declares those two as `Depends`; `apt install ./…` on a desktop pulls them in. `dpkg --remove` removed the program and left no data behind to lose |
| the full test suite (`pytest tests`, 1 613 tests) | the same sandbox, 2026-12-17 | green except the three environment-limited checks (shallow-clone ancestry, a pinned trunk sha, commit-message scan) |
| the Windows installer is built, installed, installed again over itself, uninstalled, and recordings survive | GitHub Actions `package-windows` workflow, the run on the `v0.1.0` tag ([workflow runs](https://github.com/avimicrosoft2815-pixel/Blackbox/actions/workflows/package-windows.yml)), `windows-latest` | **green**: staged tree, `--version`, `doctor --json`, a real recording run, installer compile, silent install, installed tree run, second install over the first, uninstall, recordings kept; the run attached `BlackBox-Setup-0.1.0.exe` (about 12.4 MiB) to this release. It proves the unattended path only. The installer is rebuilt on every run, so its sha256 is the release asset's own `digest` in GitHub's asset list, not a fixed number in this file |
| the gateway image builds and pushes to GHCR | GitHub Actions `release` workflow, the `image` job of the run on the `v0.1.0` tag ([workflow runs](https://github.com/avimicrosoft2815-pixel/Blackbox/actions/workflows/release.yml)), `ubuntu-latest` | **green**: `ghcr.io/avimicrosoft2815-pixel/blackbox:0.1.0` and `:latest` pushed. The Dockerfile was never built on this sandbox (no container engine); that CI run is its first build |
| the MCP endpoint (`blackbox mcp`) against a real HTTP client over loopback, 13 checks | `examples/verify/test_mcp_chatgpt.py` in the build sandbox | 13 passed; a live ChatGPT account calling it through a tunnel is unmeasured |

## What this release is not

* **Not on PyPI.** The name is taken by an unrelated project; do not `pip install blackbox-recorder` — that is not
  this product. Use the release-wheel URL above.
* **Not signed.** Neither the `.deb` nor the Windows installer carries a signature. That needs a certificate the
  project does not have.
* **Not seen on a real desktop.** No window has been opened on Linux, and no person has clicked through the Windows
  wizard. CI drives the installed tree unattended; it cannot open a window.
* **macOS is experimental.** The suite runs on `macos-latest` in CI; nobody has used the app on a Mac by hand, and
  there is no macOS installer — only the wheel.
* **The gateway image is `ghcr.io/avimicrosoft2815-pixel/blackbox:0.1.0`** (and `:latest`), pushed by this tag's
  `release` workflow. It has never been started on a Docker host by hand; the Dockerfile's first build is that CI job.
* **Gates are not signed by an independent reviewer.** `docs/gates/G-Capture.md` is an unsigned candidate; the others
  are pending. Nothing in this repository says the product is release-ready; this tag says the artefacts exist and
  were exercised where the table above says.

## Where to read next

* [`docs/getting-started.md`](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/docs/getting-started.md) — the eight-step walkthrough from install to a finished incident.
* [`docs/desktop.md`](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/docs/desktop.md) — the window, the platform matrix, uninstall and what it keeps.
* [`docs/chatgpt.md`](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/docs/chatgpt.md) — exposing capsules to ChatGPT through the `blackbox mcp` endpoint.
* [`docs/deploy.md`](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/docs/deploy.md) — a process, a gateway under a supervisor, a container, serverless.
* [`docs/limitations.md`](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/docs/limitations.md) — what this build does not do, and how you can tell.
* [`LICENSE`](https://github.com/avimicrosoft2815-pixel/Blackbox/blob/v0.1.0/LICENSE) — Apache-2.0.
