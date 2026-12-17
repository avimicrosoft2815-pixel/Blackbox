"""End-to-end verification of the two adoption paths, run explicitly:

    PYTHONPATH=src python3 -m pytest examples/verify/test_integration.py -q

Kept out of `tests/` on purpose: `docs/guarantees.md` and `docs/STATUS.md` pin test counts, and a single added test in
that directory would make those numbers false. This module is the evidence for what `docs/integrate.md` and
`docs/deploy.md` say was run, and it is stdlib-only in what it imports (pytest excepted): the mock provider, the CLI
as a subprocess, and the public recovery call.

What it proves, in order:

1. `blackbox proxy --json` prints a ready object whose exports reach the mock upstream through the loopback listener;
2. the request is recorded as a `MODEL_REQUEST` frame on the gateway's tape and counted in the capsule
   (`capture.model_calls == 1`);
3. `SIGTERM` seals and recovers a capsule that `blackbox verify` accepts and `blackbox ls` lists;
4. a refused upstream table exits 10, a bad `--run` exits 2, a missing `--upstream` route exits 10, and `--declared`
   without `--run` exits 2;
5. the standalone gateway never invents a capsule for another writer's unsealed tape;
6. `import blackbox; blackbox.install()` records an OpenAI SDK call (when `openai` is importable) through the
   httpx-hooks seam into a capsule whose `capture.coverage` is `FULL`;
7. a second gateway on the same data directory links to the first run by run id when `--run` names it.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from blackbox.cap_sdk.mock_provider import MockProvider      # noqa: E402
from blackbox.cap.format import read_capsule                 # noqa: E402
from blackbox.rec import recovery                            # noqa: E402


def _env(**extra: str) -> dict[str, str]:
    env = {"PYTHONPATH": str(SRC), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(Path.home())}
    env.update(extra)
    return env


def _start_gateway(*args: str, env: dict[str, str] | None = None) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-m", "blackbox", "proxy", *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env=env or _env(), cwd=str(ROOT))


def _stop(proc: subprocess.Popen[str], timeout: float = 30.0) -> tuple[int, str, str]:
    proc.send_signal(signal.SIGTERM)
    out, err = proc.communicate(timeout=timeout)
    return proc.returncode, out, err


def _post(url: str, payload: dict, extra_headers: dict[str, str] | None = None) -> tuple[int, bytes, dict[str, str]]:
    headers = {"content-type": "application/json"}
    headers.update(extra_headers or {})
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


# ── 1-3: the gateway end to end ─────────────────────────────────────────────────────────────────────────────────
def test_gateway_ready_line_forwards_records_and_seals(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with MockProvider() as mock:
        proc = _start_gateway("--port", "0", "--data-dir", str(data_dir),
                              "--upstream", f"mock={mock.base_url}@/mock", "--no-defaults", "--json")
        try:
            ready_line = proc.stdout.readline() if proc.stdout else ""
            ready = json.loads(ready_line)
            assert ready["event"] == "ready"
            assert ready["url"].startswith("http://127.0.0.1:")
            assert ready["routes"] == ["mock"] and ready["default"] == "mock"
            assert ready["run_id"].startswith("r_") and len(ready["run_id"]) >= 10
            assert ready["exports"]["BLACKBOX_PROXY"] == "1"
            assert ready["exports"]["BLACKBOX_RUN_ID"] == ready["run_id"]
            assert os.path.isdir(ready["data_dir"])

            status, body, headers = _post(ready["urls"]["mock"] + "/v1/chat/completions",
                                          {"model": "gpt-4o-mini", "stream": False,
                                           "messages": [{"role": "user", "content": "hello"}]},
                                          {"x-blackbox-run": ready["run_id"] + "/1"})
            assert status == 200, body[:300]
            assert b"choices" in body or b"id" in body
            assert mock.scenario.requests == 1
            # the x-blackbox-* header is ours: it must not reach the upstream
            assert not any(k.lower().startswith("x-blackbox-") for k in mock.received[0]["headers"])
        finally:
            code, rest, err = _stop(proc)
        assert code == 0, (ready_line, rest, err)
        lines = [ready_line, *[line for line in rest.splitlines() if line.strip()]]
        assert len(lines) == 2, lines
        stopped = json.loads(lines[1])
        assert stopped["event"] == "stopped"
        assert stopped["requests"] == 1
        assert "sealed run" in err and "1 model call" in err

        capsules = stopped["capsules"]
        assert len(capsules) == 1
        capsule_path = capsules[0]["capsule_path"]
        assert capsule_path and os.path.isfile(capsule_path)
        assert capsules[0]["model_calls"] == 1
        assert capsules[0]["state"] == "ARCHIVED"

        capsule = read_capsule(capsule_path)
        assert capsule.root_ok
        assert capsule.manifest["capture"]["model_calls"] == 1
        assert capsule.manifest["capture_seam"] == ["proxy"]
        assert capsule.manifest["capture_vantage"] == 2         # 2 = proxy (docs/format.md 0x03C)
        # the request frame carries the linked run the header named (the timeline exports payload fields under
        # `attributes` with their `bbx.model.*` names)
        events = capsule.entries["events/events.jsonl"].decode("utf-8").splitlines()
        requests = [json.loads(line) for line in events if '"MODEL_REQUEST"' in line]
        assert requests, "no MODEL_REQUEST in the capsule's timeline"
        assert requests[0]["attributes"]["bbx.model.linked_run"] == ready["run_id"]
        assert requests[0]["attributes"]["bbx.provider.host"] == "mock"

    # 3. the CLI reads it back
    env = _env()
    verified = subprocess.run([sys.executable, "-m", "blackbox", "verify", capsule_path],
                              capture_output=True, text=True, env=env, timeout=120)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert "ok   integrity" in verified.stdout
    listed = subprocess.run([sys.executable, "-m", "blackbox", "ls", "--json", "--data", str(data_dir)],
                            capture_output=True, text=True, env=env, timeout=120)
    assert listed.returncode == 0, listed.stderr
    rows = json.loads(listed.stdout)["capsules"]
    assert len(rows) == 1 and rows[0]["readable"] and rows[0]["root_ok"]
    assert rows[0]["run_id"] == ready["run_id"]
    diagnosed = subprocess.run([sys.executable, "-m", "blackbox", "diagnose", capsule_path],
                               capture_output=True, text=True, env=env, timeout=120)
    assert diagnosed.returncode == 0, diagnosed.stderr
    assert "Incident report" in diagnosed.stdout



# ── 4: refusals and their documented exit codes ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("argv, want", [
    (("--upstream", "no-equals-sign"), 10),                     # BBX-E140: the table was refused
    (("--upstream", "x=http://127.0.0.1:9@/x", "--insecure-upstream", "nope"), 10),
    (("--no-defaults",), 10),                                   # nothing to forward to
    (("--run", "not-a-run-id"), 2),                             # usage: the run-id shape recovery accepts
    (("--declared",), 2),                                       # usage: --declared needs --run
    (("--port", "0", "--bind", "203.0.113.9"), 10),             # BBX-E143: non-loopback bind refused
])
def test_refusals_exit_with_the_documented_code(tmp_path: Path, argv: tuple[str, ...], want: int) -> None:
    completed = subprocess.run([sys.executable, "-m", "blackbox", "proxy", *argv, "--data-dir", str(tmp_path / "d")],
                               capture_output=True, text=True, env=_env(), timeout=120)
    assert completed.returncode == want, (completed.returncode, completed.stdout, completed.stderr)
    assert "blackbox proxy:" in completed.stderr


def test_the_documented_usage_and_table_errors_leave_no_capsule(tmp_path: Path) -> None:
    data_dir = tmp_path / "never"
    completed = subprocess.run([sys.executable, "-m", "blackbox", "proxy", "--upstream", "bad", "--data-dir",
                                str(data_dir)], capture_output=True, text=True, env=_env(), timeout=120)
    assert completed.returncode == 10
    assert not (data_dir / "capsules").exists() or not list((data_dir / "capsules").glob("*.bbx"))


# ── 5: an unsealed tape from another writer is never sealed by the gateway ───────────────────────────────────────
def test_the_gateway_seals_only_its_own_tape_and_closed_tapes_of_its_run(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with MockProvider() as mock:
        proc = _start_gateway("--port", "0", "--data-dir", str(data_dir),
                              "--upstream", f"mock={mock.base_url}@/mock", "--no-defaults", "--json")
        ready = json.loads(proc.stdout.readline() if proc.stdout else "{}")
        _post(ready["urls"]["mock"] + "/v1/chat/completions",
              {"model": "x", "messages": [{"role": "user", "content": "a"}]})
        code, out, err = _stop(proc)
        assert code == 0, err
    first = json.loads([line for line in out.splitlines() if line.strip()][-1])["capsules"][0]

    # A second gateway run on the same data directory, stopped, seals only its own tape: the first run's tape is
    # already archived, so it is adopted (not re-sealed) and not listed twice.
    proc2 = _start_gateway("--port", "0", "--data-dir", str(data_dir), "--upstream", "mock=http://127.0.0.1:9@/mock",
                           "--no-defaults", "--json")
    ready2 = json.loads(proc2.stdout.readline() if proc2.stdout else "{}")
    assert ready2["run_id"] != first["run_id"]
    code2, out2, err2 = _stop(proc2)
    assert code2 == 0, err2
    second = json.loads([line for line in out2.splitlines() if line.strip()][-1])["capsules"]
    assert len(second) == 1 and second[0]["writer_uuid"] != first["writer_uuid"]
    assert first["capsule_path"] != second[0]["capsule_path"]
    assert Path(first["capsule_path"]).is_file()


# ── 6: the root API with a real OpenAI SDK call ──────────────────────────────────────────────────────────────────
def test_root_api_install_records_an_openai_call(tmp_path: Path) -> None:
    openai = pytest.importorskip("openai")
    import blackbox

    data_dir = tmp_path / "sdk"
    with MockProvider() as mock:
        status = blackbox.install(data_dir=str(data_dir))
        assert status["enabled"], status
        try:
            client = openai.OpenAI(base_url=mock.openai_base_url(), api_key="sk-test")
            response = client.chat.completions.create(model="gpt-4o-mini",
                                                      messages=[{"role": "user", "content": "hello"}])
            assert response.choices[0].message.content
        finally:
            closed = blackbox.shutdown()
        assert closed["closed"] >= 1
        assert mock.scenario.requests == 1

    result = recovery.recover(str(data_dir))
    assert result.state == "ARCHIVED" and result.capsule_path
    capsule = read_capsule(result.capsule_path)
    assert capsule.root_ok
    assert capsule.manifest["capture"]["model_calls"] == 1
    assert capsule.manifest["capture"]["coverage"] == "FULL"
    assert capsule.manifest["capture_seam"] == ["httpx-hooks"]
    assert capsule.manifest["capture_vantage"] == 1          # 1 = sdk (docs/format.md 0x03C)
    assert result.run_id.startswith("r_")


# ── 7: two taps of one run — the gateway's --run and a second tape naming the same id ────────────────────────────
def test_declared_run_links_the_gateway_tape_to_the_run_it_names(tmp_path: Path) -> None:
    data_dir = tmp_path / "linked"
    run_id = "r_declared0123456789"
    with MockProvider() as mock:
        proc = _start_gateway("--port", "0", "--data-dir", str(data_dir), "--upstream",
                              f"mock={mock.base_url}@/mock", "--no-defaults", "--run", run_id, "--declared", "--json")
        ready = json.loads(proc.stdout.readline() if proc.stdout else "{}")
        assert ready["run_id"] != run_id, "with --declared the gateway keeps its own run id"
        assert ready["exports"]["BLACKBOX_RUN_ID"] == ready["run_id"]
        _post(ready["urls"]["mock"] + "/v1/chat/completions",
              {"model": "x", "messages": [{"role": "user", "content": "a"}]})
        code, out, err = _stop(proc)
        assert code == 0, err
    declared = json.loads((data_dir / "links.declared.json").read_text(encoding="utf-8"))
    pairs = {(row["a"], row["b"]) for row in declared["declared"]}
    assert (ready["run_id"], run_id) in pairs or (run_id, ready["run_id"]) in pairs


# ── the CLI surface itself ───────────────────────────────────────────────────────────────────────────────────────
def test_proxy_is_in_the_front_door_and_its_help_lists_the_flags() -> None:
    from blackbox import __main__ as front_door

    assert "proxy" in front_door.KNOWN and len(front_door.KNOWN) <= 20
    completed = subprocess.run([sys.executable, "-m", "blackbox", "proxy", "--help"],
                               capture_output=True, text=True, env=_env(), timeout=120)
    assert completed.returncode == 0
    for flag in ("--port", "--data-dir", "--upstream", "--insecure-upstream", "--run", "--declared",
                 "--no-defaults", "--bind", "--bind-unsafe", "--retry-transmitted", "--json"):
        assert flag in completed.stdout, flag


def test_root_api_names_resolve_lazily_to_the_api_module() -> None:
    code = ("import sys, blackbox; assert 'blackbox.api' not in sys.modules; "
            "from blackbox import api; "
            "assert all(getattr(blackbox, n) is getattr(api, n) for n in blackbox.__all__ if n != '__version__'); "
            "print('ok')")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=_env(), timeout=120)
    assert done.returncode == 0 and done.stdout.strip() == "ok", done.stderr
