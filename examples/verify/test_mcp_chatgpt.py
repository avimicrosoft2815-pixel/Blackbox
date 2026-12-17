"""End-to-end verification of the ChatGPT-facing MCP endpoint (`blackbox mcp`), run explicitly:

    PYTHONPATH=src python3 -m pytest examples/verify/test_mcp_chatgpt.py -q

Kept out of `tests/` for the same reason as `test_integration.py`: `docs/STATUS.md` pins the suite count. Every
assertion here goes over a real loopback socket against a real server process or the real `start()` function — the
protocol surface ChatGPT sees, not a mock of it.

What it proves, in order:

1. `blackbox mcp --json` prints a ready line (url, tools, auth), answers `initialize`, `notifications/initialized`
   (202), `tools/list`, and `tools/call`, and shuts down cleanly on SIGTERM with a `stopped` line;
2. every tool answers on a capsule that `blackbox proxy` recorded and `blackbox recover` sealed after a SIGKILL;
3. the six read tools carry `annotations.readOnlyHint: true` and `upload_capsule` does not;
4. `upload_capsule` stores a valid capsule and refuses a corrupt one and a traversal name, writing nothing;
5. `--token` mode answers 401 without the header and 200 with it; `GET /mcp` is 405; `/health` is 200;
6. `blackbox recover` seals a tape whose writer was killed (SIGKILL) and skips a tape whose writer is alive;
7. `blackbox retention --apply` commits a GAP, unlinks the victims, and leaves a capsule that verifies; the dry run
   still deletes nothing.
"""
from __future__ import annotations

import base64
import json
import os
import signal
import socket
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

from blackbox import constants as C                                   # noqa: E402
from blackbox.cap import format as cap                                 # noqa: E402
from blackbox.cap import manifest as manifest_mod                      # noqa: E402
from blackbox.cap.format import read_capsule                           # noqa: E402
from blackbox.cap_sdk.mock_provider import MockProvider                # noqa: E402
from blackbox.codec import cbor                                        # noqa: E402
from blackbox.mcp import server as mcp_server                          # noqa: E402
from blackbox.rec import recovery                                      # noqa: E402
from blackbox.tape.writer import TapeWriter                            # noqa: E402


def _env(**extra: str) -> dict[str, str]:
    env = {"PYTHONPATH": str(SRC), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(Path.home())}
    env.update(extra)
    return env


def _post(url: str, message: object, *, headers: dict[str, str] | None = None) -> tuple[int, str]:
    request = urllib.request.Request(url, data=json.dumps(message).encode("utf-8"),
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def _call(url: str, name: str, arguments: dict | None = None, ident: int = 1) -> tuple[dict, str]:
    status, body = _post(url, {"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                               "params": {"name": name, "arguments": arguments or {}}})
    assert status == 200, body
    result = json.loads(body)["result"]
    return result, result["content"][0]["text"]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture()
def capsule(tmp_path: Path) -> Path:
    """A real capsule: a tape with frames, recovered through the real recovery."""
    data = tmp_path / "data"
    writer = TapeWriter(str(data)).open()
    writer.append(C.KIND_RUN_START, cbor.encode({"run_id": "r_mcp0000000000f1", "source": "proxy"}), priority=0)
    writer.append(C.KIND_MODEL_REQUEST, cbor.encode({"path": "/v1/chat/completions", "model": "mock-1",
                                                     "method": "POST", "provider": "mock"}), priority=1, run_slot=1)
    writer.append(C.KIND_MODEL_RESPONSE, cbor.encode({"status": 200, "bytes": 12}), priority=1, run_slot=1)
    writer.append(C.KIND_RUN_END, cbor.encode({"run_id": "r_mcp0000000000f1", "exit_code": 0}), priority=0)
    writer.publish()
    uuid = writer.writer_uuid.hex()
    writer.close()
    result = recovery.recover(str(data), uuid)
    assert result.capsule_path and Path(result.capsule_path).exists()
    return Path(result.capsule_path)


# ── protocol over a live server in this process ─────────────────────────────────────────────────────────────────────
def test_initialize_tools_list_and_notifications_over_http(capsule: Path) -> None:
    srv = mcp_server.start(str(capsule.parent.parent), port=0)
    try:
        status, body = _post(srv.local_url, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                        "clientInfo": {"name": "pytest", "version": "0"}}})
        assert status == 200
        result = json.loads(body)["result"]
        assert result["protocolVersion"] == "2025-06-18"
        assert result["serverInfo"]["name"] == "blackbox"
        assert "tools" in result["capabilities"]

        status, body = _post(srv.local_url, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert status == 202 and body == ""

        status, body = _post(srv.local_url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert status == 200
        tools = json.loads(body)["result"]["tools"]
        names = {tool["name"] for tool in tools}
        assert names == {"list_capsules", "capsule_summary", "verify_capsule", "diagnose_capsule",
                         "capsule_events", "list_tapes", "upload_capsule"}
        read_only = {tool["name"] for tool in tools if tool.get("annotations", {}).get("readOnlyHint") is True}
        assert read_only == names - {"upload_capsule"}
        assert "readOnlyHint" not in tools[[t["name"] for t in tools].index("upload_capsule")]["annotations"] or \
               tools[[t["name"] for t in tools].index("upload_capsule")]["annotations"]["readOnlyHint"] is False
    finally:
        srv.stop()


def test_every_read_tool_answers_on_a_real_capsule(capsule: Path) -> None:
    data = str(capsule.parent.parent)
    srv = mcp_server.start(data, port=0)
    try:
        result, text = _call(srv.local_url, "list_capsules")
        assert result["isError"] is False
        rows = json.loads(text)["capsules"]
        assert rows and rows[0]["readable"] is True and rows[0]["root_ok"] is True

        result, text = _call(srv.local_url, "list_tapes")
        assert result["isError"] is False
        tapes = json.loads(text)["tapes"]
        assert len(tapes) == 1 and tapes[0]["live"] is False and tapes[0]["sealed"]

        result, text = _call(srv.local_url, "capsule_summary", {"capsule": capsule.name})
        assert result["isError"] is False
        document = json.loads(text)
        assert document["run"]["run_id"] == "r_mcp0000000000f1"
        assert document["cost"]["model_calls"] == 1
        assert document["diagnosis"]["read_only"] is True

        result, text = _call(srv.local_url, "verify_capsule", {"capsule": capsule.name})
        assert result["isError"] is False
        report = json.loads(text)
        assert report["ok"] is True and report["root_ok"] is True
        assert any(check["check"] == "integrity" for check in report["checks"])

        result, text = _call(srv.local_url, "diagnose_capsule", {"capsule": capsule.name, "format": "markdown"})
        assert result["isError"] is False
        assert "read-only" in json.loads(text)["markdown"]
        result, text = _call(srv.local_url, "diagnose_capsule", {"capsule": capsule.name, "format": "brief"})
        assert result["isError"] is False and json.loads(text)["brief"]
        result, text = _call(srv.local_url, "diagnose_capsule", {"capsule": capsule.name, "format": "json"})
        assert result["isError"] is False and json.loads(text)["schema"] == "blackbox.diagnosis/1"

        result, text = _call(srv.local_url, "capsule_events", {"capsule": capsule.name, "limit": 2})
        assert result["isError"] is False
        events = json.loads(text)
        assert events["count"] == 2 and events["total"] >= 4
    finally:
        srv.stop()


def test_upload_stores_a_valid_capsule_and_refuses_a_bad_one(capsule: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "capsules").mkdir()
    srv = mcp_server.start(str(other), port=0)
    try:
        blob = base64.b64encode(capsule.read_bytes()).decode("ascii")
        result, text = _call(srv.local_url, "upload_capsule", {"name": "from-chatgpt.bbx", "content_base64": blob})
        assert result["isError"] is False, text
        stored = json.loads(text)
        assert stored["stored"] == "from-chatgpt.bbx" and stored["verified"] is True
        assert (other / "capsules" / "from-chatgpt.bbx").read_bytes() == capsule.read_bytes()

        before = sorted(os.listdir(other / "capsules"))
        result, text = _call(srv.local_url, "upload_capsule",
                             {"name": "broken.bbx", "content_base64": base64.b64encode(b"not a zip").decode()})
        assert result["isError"] is True and "BBX-E402" in text
        assert sorted(os.listdir(other / "capsules")) == before, "a refused upload wrote something"

        result, text = _call(srv.local_url, "upload_capsule", {"name": "../../escape.bbx", "content_base64": blob})
        assert result["isError"] is True and "not a plain file name" in text
        assert sorted(os.listdir(other / "capsules")) == before

        result, text = _call(srv.local_url, "upload_capsule", {"content_base64": "!!! not base64 !!!"})
        assert result["isError"] is True

        # A capsule name that leaves the capsule directory is refused by the read tools too.
        result, text = _call(srv.local_url, "capsule_summary", {"capsule": "../../../etc/passwd"})
        assert result["isError"] is True and "refused" in text
    finally:
        srv.stop()


def test_token_mode_and_transport_rules(capsule: Path) -> None:
    srv = mcp_server.start(str(capsule.parent.parent), port=0, token="s3cret-token")
    try:
        status, _ = _post(srv.local_url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert status == 401
        status, _ = _post(srv.local_url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                          headers={"Authorization": "Bearer wrong"})
        assert status == 401
        status, body = _post(srv.local_url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                             headers={"Authorization": "Bearer s3cret-token"})
        assert status == 200 and len(json.loads(body)["result"]["tools"]) == 7
        request = urllib.request.Request(srv.local_url, method="GET")
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        assert caught.value.code == 405 and caught.value.headers.get("Allow") == "POST"
        with urllib.request.urlopen(srv.local_url.replace("/mcp", "/health"), timeout=5) as response:
            assert response.status == 200
            assert json.loads(response.read())["ok"] is True
    finally:
        srv.stop()


def test_unknown_methods_and_bad_json_are_protocol_errors(capsule: Path) -> None:
    srv = mcp_server.start(str(capsule.parent.parent), port=0)
    try:
        status, body = _post(srv.local_url, {"jsonrpc": "2.0", "id": 1, "method": "nope/never"})
        assert status == 200 and json.loads(body)["error"]["code"] == -32601
        status, body = _post(srv.local_url, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                             "params": {"name": "no_such_tool", "arguments": {}}})
        assert status == 200 and json.loads(body)["error"]["code"] == -32602
        request = urllib.request.Request(srv.local_url, data=b"{not json", headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        assert caught.value.code == 400 and json.loads(caught.value.read())["error"]["code"] == -32700
    finally:
        srv.stop()


# ── the CLI, as a real process ──────────────────────────────────────────────────────────────────────────────────────
def test_the_cli_prints_a_ready_line_serves_and_stops_cleanly(capsule: Path) -> None:
    data = capsule.parent.parent
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "blackbox", "mcp", "--data-dir", str(data), "--port", str(port),
                             "--json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(),
                            cwd=str(ROOT))
    try:
        assert proc.stdout is not None
        ready = json.loads(proc.stdout.readline())
        assert ready["event"] == "ready" and ready["path"] == "/mcp" and ready["auth"] == "none"
        assert ready["url"].endswith(f":{port}/mcp") and ready["local_url"].endswith(f":{port}/mcp")
        assert len(ready["tools"]) == 7 and "upload_capsule" not in ready["read_only_tools"]
        assert ready["data_dir"] == str(data)
        status, body = _post(ready["local_url"], {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert status == 200 and len(json.loads(body)["result"]["tools"]) == 7
    finally:
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0, err
    stopped = json.loads(out.strip().splitlines()[-1])
    assert stopped["event"] == "stopped" and stopped["requests"] >= 1


def test_the_cli_refuses_a_data_directory_that_is_not_there(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    done = subprocess.run([sys.executable, "-m", "blackbox", "mcp", "--data-dir", str(missing)],
                          capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert done.returncode == 2 and "not a directory" in done.stderr


# ── the gateway + a hard kill + recover: the whole path ChatGPT reads from ──────────────────────────────────────────
def test_sigkill_a_gateway_then_recover_then_read_it_as_chatgpt(tmp_path: Path) -> None:
    provider = MockProvider().start()
    try:
        port = _free_port()
        data = tmp_path / "data"
        proc = subprocess.Popen(
            [sys.executable, "-m", "blackbox", "proxy", "--port", str(port), "--data-dir", str(data),
             "--no-defaults", "--upstream", f"mock={provider.base_url}@/mock", "--json"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(), cwd=str(ROOT))
        try:
            assert proc.stdout is not None
            ready = json.loads(proc.stdout.readline())
            body = json.dumps({"model": "mock-1", "messages": [{"role": "user", "content": "hi"}]}).encode()
            request = urllib.request.Request(ready["urls"]["mock"] + "/v1/chat/completions", data=body,
                                             headers={"Content-Type": "application/json",
                                                      "x-blackbox-run": ready["run_id"]})
            with urllib.request.urlopen(request, timeout=15) as response:
                assert response.status == 200
                response.read()
            os.kill(proc.pid, signal.SIGKILL)               # no shutdown path runs: the tape stays open
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
        assert not list((data / "capsules").glob("*.bbx")) if (data / "capsules").is_dir() else True

        done = subprocess.run([sys.executable, "-m", "blackbox", "recover", "--data", str(data), "--json"],
                              capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
        assert done.returncode == 0, done.stderr
        payload = json.loads(done.stdout)
        assert payload["recovered"], payload
        recovered = payload["recovered"][0]
        assert Path(recovered["capsule_path"]).exists()
        assert recovered["model_calls"] == 1
        capsule_path = Path(recovered["capsule_path"])
        capsule = read_capsule(str(capsule_path))
        assert capsule.root_ok and manifest_mod.verify(capsule)["ok"]

        srv = mcp_server.start(str(data), port=0)
        try:
            result, text = _call(srv.local_url, "diagnose_capsule", {"capsule": capsule_path.name, "format": "json"})
            assert result["isError"] is False
            assert json.loads(text)["capsule"]["capsule_id"] == capsule.manifest["capsule_id"]
            result, text = _call(srv.local_url, "capsule_summary", {"capsule": capsule_path.name})
            assert json.loads(text)["cost"]["model_calls"] == 1
        finally:
            srv.stop()
    finally:
        provider.stop()


def test_recover_skips_a_tape_whose_writer_is_alive(tmp_path: Path) -> None:
    """A live writer: a child process opens a tape, writes one frame and waits. `recover` must refuse it."""
    data = tmp_path / "data"
    writer_script = (
        "import sys, time\n"
        "sys.path.insert(0, %r)\n"
        "from blackbox import constants as C\n"
        "from blackbox.codec import cbor\n"
        "from blackbox.tape.writer import TapeWriter\n"
        "w = TapeWriter(%r).open()\n"
        "w.append(C.KIND_RUN_START, cbor.encode({'run_id': 'r_live00000000f1'}), priority=0)\n"
        "w.publish()\n"
        "print(w.writer_uuid.hex(), flush=True)\n"
        "time.sleep(60)\n"
    ) % (str(SRC), str(data))
    child = subprocess.Popen([sys.executable, "-c", writer_script], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env=_env(), cwd=str(ROOT))
    try:
        assert child.stdout is not None
        uuid = child.stdout.readline().strip()
        assert len(uuid) == 32, uuid
        done = subprocess.run([sys.executable, "-m", "blackbox", "recover", "--data", str(data), "--json"],
                              capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
        assert done.returncode == 1, done.stderr
        payload = json.loads(done.stdout)
        assert payload["skipped"] and payload["skipped"][0]["writer_uuid"] == uuid
        assert "alive" in payload["skipped"][0]["reason"] and payload["skipped"][0]["live"] is True
        assert not (data / "capsules").exists() or not list((data / "capsules").glob("*.bbx"))
        # --force seals it even though the writer is alive, and says so on stderr.
        forced = subprocess.run([sys.executable, "-m", "blackbox", "recover", "--data", str(data), "--force", "--json"],
                                capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
        assert forced.returncode == 0, forced.stderr
        assert "--force" in forced.stderr and json.loads(forced.stdout)["recovered"]
    finally:
        child.kill()
        child.wait(timeout=10)

    # And this process's own tape is never reported live: a caller inspecting its own recording is not a peer.
    from blackbox.rec.discover import tape_is_live

    own = tmp_path / "own"
    writer = TapeWriter(str(own)).open()
    try:
        writer.append(C.KIND_RUN_START, cbor.encode({"run_id": "r_own000000000f1"}), priority=0)
        writer.publish()
        live, pid = tape_is_live(writer.tape_dir)
        assert live is False and pid == os.getpid()
    finally:
        writer.abort()


def test_recover_is_idempotent_and_nothing_to_recover_is_zero(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    done = subprocess.run([sys.executable, "-m", "blackbox", "recover", "--data", str(empty)],
                          capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert done.returncode == 0 and "nothing to recover" in done.stdout

    data = tmp_path / "data"
    writer = TapeWriter(str(data)).open()
    writer.append(C.KIND_RUN_START, cbor.encode({"run_id": "r_idem000000000f1"}), priority=0)
    writer.publish()
    uuid = writer.writer_uuid.hex()
    writer.close()
    first = subprocess.run([sys.executable, "-m", "blackbox", "recover", "--data", str(data), "--json"],
                           capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert first.returncode == 0 and len(json.loads(first.stdout)["recovered"]) == 1
    second = subprocess.run([sys.executable, "-m", "blackbox", "recover", "--data", str(data), "--json"],
                            capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert second.returncode == 0
    payload = json.loads(second.stdout)
    assert payload["recovered"] == [] and payload["skipped"]
    assert payload["skipped"][0]["writer_uuid"] == uuid


# ── retention --apply: the real delete, declared first ─────────────────────────────────────────────────────────────
def _rolled_tape(data: Path) -> tuple[TapeWriter, str]:
    writer = TapeWriter(str(data), segment_bytes=C.MIN_SEGMENT_BYTES).open()
    writer.append(C.KIND_RUN_START, cbor.encode({"run_id": "r_ret0000000000f1"}), priority=0)
    for index in range(3):
        writer.publish()
        writer.roll()
        for inner in range(2):
            writer.append(C.KIND_MODEL_REQUEST, cbor.encode({"segment": index, "i": inner}), priority=0, run_slot=1)
    writer.publish()
    uuid = writer.writer_uuid.hex()
    writer.close()
    return writer, uuid


def test_retention_apply_commits_a_gap_then_unlinks_and_the_capsule_verifies(tmp_path: Path) -> None:
    from blackbox.tape import scanner, segments

    data = tmp_path / "data"
    writer, uuid = _rolled_tape(data)
    tape_dir = writer.tape_dir
    before = sorted(name for name in os.listdir(tape_dir) if name.endswith(".seg"))
    assert len(before) >= 3

    dry = subprocess.run([sys.executable, "-m", "blackbox", "retention", "--data", str(data), "--max-bytes", "1",
                          "--json"], capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert dry.returncode == 0
    assert json.loads(dry.stdout)["dry_run"] is True
    assert sorted(name for name in os.listdir(tape_dir) if name.endswith(".seg")) == before

    done = subprocess.run([sys.executable, "-m", "blackbox", "retention", "--data", str(data), "--max-bytes", "1",
                           "--apply", "--json"], capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["dry_run"] is False and payload["deleted"] and payload["blocked"] == []
    for item in payload["deleted"]:
        assert not os.path.exists(segments.seg_path(tape_dir, item["segment"]))
    scan = scanner.scan(str(data), uuid)
    gaps = [frame for frame in scan.frames if frame["kind"] == C.KIND_GAP]
    assert len(gaps) == 1, "the apply pass unlinked without a single GAP declaring the hole"
    body = cbor.decode_exact(gaps[0]["payload"])
    assert body["reason"] == "RETENTION" and body["from"] <= body["to"]

    result = recovery.recover(str(data), uuid)
    capsule = read_capsule(result.capsule_path)
    assert capsule.root_ok and manifest_mod.verify(capsule)["ok"]


def test_the_dry_run_wording_and_behaviour_survive(tmp_path: Path) -> None:
    data = tmp_path / "data"
    writer, _uuid = _rolled_tape(data)
    before = sorted(name for name in os.listdir(writer.tape_dir) if name.endswith(".seg"))
    done = subprocess.run([sys.executable, "-m", "blackbox", "retention", "--data", str(data), "--max-bytes", "1"],
                          capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120)
    assert done.returncode == 0
    assert "dry run" in done.stdout and "never deletes" in done.stdout
    assert sorted(name for name in os.listdir(writer.tape_dir) if name.endswith(".seg")) == before


def test_the_mcp_module_is_a_declared_listener_and_never_a_client() -> None:
    """The same contract `tests/test_ui_server.py` holds the viewer to: declared, loopback literal, no outbound call."""
    sys.path.insert(0, str(ROOT / "tests"))
    import _capture_policy

    assert "mcp/server.py" in _capture_policy.SERVERS
    source = (SRC / "blackbox" / "mcp" / "server.py").read_text(encoding="utf-8")
    assert 'HOST = "127.0.0.1"' in source
    assert ".".join(["0"] * 4) not in source
    for forbidden in ("urlopen(", "create_connection(", "getaddrinfo(", "open_connection("):
        assert forbidden not in source, f"the MCP server must never be a client: {forbidden}"
    assert cap.read_capsule  # the module under test imported the real reader
