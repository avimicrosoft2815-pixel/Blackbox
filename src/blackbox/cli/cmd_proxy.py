"""`blackbox proxy` — the standalone loopback gateway (plan §19.1, §11.8).

`blackbox run` starts a proxy as a thread inside the launcher, which is the one-command attach for a process you can
restart. A long-lived service, a container, a program in another language, or an existing LLM gateway has nothing to
restart, and until this module existed it had nothing to point at either. This command is that process:

* **one loopback HTTP/1.1 listener**, reusing `proxy/routes.py`, `proxy/server.py` and `proxy/supervisor.py` untouched:
  the route table is the egress allowlist, the listener is supervised (a dead listener is re-bound), and forwarding is
  byte-exact;
* **one tape of this gateway's own** (`vantage = proxy`), with the same `SinkRecorder(TapeSink(writer.emit))` receiver
  the launcher uses, so a proxy frame recorded here is the same frame a launcher's proxy records;
* **a capsule at shutdown**: SIGINT/SIGTERM stops the listener, writes `RUN_END`, closes the tape, and recovers it into
  `capsules/<id>.bbx`. Other closed tapes in the same data directory whose `RUN_START` names the same run id (an
  in-process SDK tape of the same job, say) are recovered too and joined by `links.json`, exactly as the launcher
  treats "every tape of this run". A tape that has no `RUN_END` is never touched: recovery of a live tape would seal a
  prefix and then adopt that prefix forever.

The ready line on stderr gives the URL and the variables to export; `--json` prints the same facts as one JSON object
on stdout (`{"event": "ready", ...}`) and then one `{"event": "stopped", ...}` after shutdown, so a script can start the
gateway, read its URL, and wait for the capsules without parsing English.

Exit codes: **0** stopped cleanly, **10** the listener could not bind or the upstream table was refused
(`BBX-E140`–`BBX-E143`; this is the number the plan's CLI table reserves for `proxy`), **2** usage.

What this command does not offer: a non-loopback bind without `--bind-unsafe`, and any authentication — there is none
in the product, which is why the bind is loopback by default and why a container publishing this port to the host's
loopback interface is the documented shape (`docs/deploy.md`).
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import sys
import threading
from typing import Any

from blackbox.cli.paths import default_data_dir

#: Plan §11.8's example port. `--port 0` asks the OS for one instead.
DEFAULT_PORT = 8787
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REFUSED = 10

#: The same shape `rec/recovery.py` accepts for a run id (`_RUN_ID_RE`): `r_` and 8–40 lowercase alphanumerics.
#: Anything else would be written to `RUN_START` and then ignored by recovery, which falls back to the tape key — a
#: capsule whose run id is not the one the user passed. Refusing here is the honest alternative to that silence.
_RUN_ID = re.compile(r"^r_[0-9a-z]{8,40}$")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="blackbox proxy",
        description="Run the loopback gateway on its own: forward to the configured upstreams, record every call to "
                    "a tape, and seal the tape into a capsule when this process is stopped (Ctrl-C or SIGTERM).")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT,
                    help=f"port to bind on loopback (default {DEFAULT_PORT}; 0 lets the OS choose one)")
    ap.add_argument("--data-dir", default=None,
                    help="where tape/ and capsules/ go (default $BLACKBOX_DATA_DIR, $BLACKBOX_HOME, or the current "
                         "directory — the same directory `blackbox run` uses)")
    ap.add_argument("--upstream", action="append", default=[], metavar="NAME=URL[@/prefix]",
                    help="add or replace an upstream route; repeatable. The table is the egress allowlist: a request "
                         "can only ever leave for an upstream named here or a provider default")
    ap.add_argument("--insecure-upstream", action="append", default=[], metavar="NAME",
                    help="do not verify TLS for this --upstream route (local servers only)")
    ap.add_argument("--no-defaults", action="store_true",
                    help="keep only the --upstream routes; no provider defaults (openai, anthropic, ollama, gemini)")
    ap.add_argument("--run", default=None, metavar="ID",
                    help="the run id every request of this gateway belongs to (r_ and 8-40 lowercase characters); it "
                         "is this gateway's own run id, and it is exported as BLACKBOX_RUN_ID so a client that sends "
                         "x-blackbox-run links to it by the same id")
    ap.add_argument("--declared", action="store_true",
                    help="record --run as a user declaration (a `declared` link to the tape that names ID) instead of "
                         "making ID this gateway's own run id; requires --run")
    ap.add_argument("--bind", default="127.0.0.1",
                    help="address to bind (default 127.0.0.1; a non-loopback address needs --bind-unsafe)")
    ap.add_argument("--bind-unsafe", action="store_true",
                    help="allow a non-loopback bind — the gateway has no authentication, so anything that can reach "
                         "the port can spend the upstream credentials it forwards")
    ap.add_argument("--retry-transmitted", action="store_true",
                    help="retry GET/HEAD/OPTIONS once when the upstream dies after the request was sent; some "
                         "upstreams give a GET side effects, so this is off by default")
    ap.add_argument("--json", action="store_true",
                    help="print one JSON object on stdout when the listener is ready and one after shutdown; human "
                         "notices stay on stderr")
    return ap


def _table(args: argparse.Namespace) -> Any:
    """The route table: the provider defaults minus or plus the user's `--upstream` specifications.

    A specification without `@/prefix` answers at `/<name>`, the same shape the launcher's exports assume, so
    `--upstream mock=...` is reachable at `{url}/mock/v1/...` and through the `x-blackbox-upstream: mock` header.
    `--upstream openai=...` *replaces* the default `openai` route rather than colliding with it.
    """
    from dataclasses import replace

    from blackbox.proxy.routes import Routes
    from blackbox.proxy.supervisor import BASE_URL_VARS

    bind, unsafe = args.bind, args.bind_unsafe
    routes: dict[str, Any] = {}
    if not args.no_defaults:
        wanted = tuple(name for _var, name in BASE_URL_VARS)
        base = Routes.provider_defaults(names=wanted, bind=bind, bind_unsafe=unsafe)
        routes = {name: base.route(name) for name in base.names()}
    if args.upstream:
        given = Routes.from_specs(args.upstream, default=None, bind=bind, bind_unsafe=unsafe,
                                  unverified=tuple(args.insecure_upstream))
        for name in given.names():
            route = given.route(name)
            routes[name] = replace(route, prefix=route.prefix or f"/{name}")
    for name in args.insecure_upstream:
        if name not in routes:
            raise ValueError(f"--insecure-upstream {name!r}: no upstream is named {name!r}")
        routes[name] = replace(routes[name], verify_tls=False)
    if not routes:
        raise ValueError("there is no upstream to forward to: pass --upstream name=url, or drop --no-defaults")
    default = "openai" if "openai" in routes else sorted(routes)[0]
    return Routes(list(routes.values()), default=default, bind=bind, bind_unsafe=unsafe)


def _exports(table: Any, url: str, run_id: str) -> dict[str, str]:
    """The variables a client needs, from the same names and suffixes the launcher exports.

    Built from the table rather than from the process environment: a gateway exists to be pointed at, and a ready
    line that repeated a stale `OPENAI_BASE_URL` from the shell would be the wrong answer for the process that asked.
    """
    from blackbox.proxy.supervisor import BASE_URL_SUFFIX, BASE_URL_VARS, ENV_PROXY

    names = set(table.names())
    out = {var: f"{url}/{name}{BASE_URL_SUFFIX.get(var, '')}" for var, name in BASE_URL_VARS if name in names}
    out[ENV_PROXY] = "1"
    out["BLACKBOX_PROXY_URL"] = url
    out["BLACKBOX_RUN_ID"] = run_id
    return out


def _payload_dict(frame: dict[str, Any]) -> dict[str, Any]:
    """A frame payload as a dict: CBOR first, JSON second (the two shapes `RUN_START` and `MODEL_REQUEST` use)."""
    from blackbox.codec import cbor

    raw = frame.get("payload") or b""
    try:
        body = cbor.decode_exact(raw)
        if isinstance(body, dict):
            return body
    except Exception:
        pass
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except Exception:
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _closed_tapes(data_dir: str, run_id: str, skip_uuid: str) -> list[str]:
    """Other tapes in `data_dir` that name this run **and** carry `RUN_END` — the ones this gateway may seal.

    A tape without `RUN_END` belongs to a writer that has not finished (or died before closing); sealing it here
    would freeze a prefix of a run that may still be growing, and `Recovery` would then adopt that archive on every
    later attempt. The launcher waits for its child and so never faces this; a gateway has no child to wait for, so
    the closed-tape test is the rule.
    """
    from blackbox import constants as C
    from blackbox.rec.discover import discover
    from blackbox.tape import scanner

    out: list[str] = []
    try:
        entries = discover(data_dir)
    except OSError:
        return out
    for entry in entries:
        if entry.writer_uuid == skip_uuid:
            continue
        try:
            scan = scanner.scan(data_dir, entry.writer_uuid)
        except Exception:
            continue
        named: str | None = None
        closed = False
        for frame in scan.frames:
            kind = frame.get("kind")
            if kind == C.KIND_RUN_START and named is None:
                body = _payload_dict(frame)
                value = body.get("run_id")
                if isinstance(value, str) and value:
                    named = value
            elif kind == C.KIND_RUN_END:
                closed = True
        if closed and named == run_id:
            out.append(entry.writer_uuid)
    return out


def _model_calls(capsule_path: str | None) -> int | None:
    """How many model requests the sealed capsule's manifest says it holds, or `None` when it cannot be read."""
    if not capsule_path:
        return None
    try:
        from blackbox.cap.format import read_capsule

        manifest = read_capsule(capsule_path, max_bytes=32 << 20).manifest
        return int((manifest.get("capture") or {}).get("model_calls") or 0)
    except Exception:
        return None


def _close_quietly(writer: Any, keeper: Any, run_id: str, *, reason: str, requests: int = 0) -> None:
    """Write `RUN_END`, flush, stop the keeper and close the tape. Never raises: this is an exit path."""
    from blackbox import constants as C
    from blackbox.codec import cbor

    with contextlib.suppress(Exception):
        writer.emit(C.KIND_RUN_END, cbor.encode({"run_id": run_id, "exit_code": None, "signaled": False,
                                                 "stalled": False, "reason": reason, "requests": requests}))
        writer.flush()
    with contextlib.suppress(Exception):
        keeper.stop()
    with contextlib.suppress(Exception):
        writer.close()


def _say(message: str) -> None:
    print(f"blackbox proxy: {message}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.run is not None and not _RUN_ID.match(args.run):
        _say("--run must look like r_<8-40 lowercase letters and digits> (the run-id shape recovery accepts); "
             f"got {args.run!r}. Drop --run to let the gateway derive its own run id.")
        return EXIT_USAGE
    if args.declared and args.run is None:
        _say("--declared records what --run says, so it needs a --run ID")
        return EXIT_USAGE
    try:
        table = _table(args)
    except Exception as exc:                            # RouteError (BBX-E140/E143) and anything the table refuses
        _say(str(exc))
        return EXIT_REFUSED
    data_dir = os.path.abspath(args.data_dir or default_data_dir())
    if os.path.exists(data_dir) and not os.path.isdir(data_dir):
        _say(f"{data_dir} exists and is not a directory")
        return EXIT_USAGE

    from blackbox import constants as C
    from blackbox.cap_sdk.sink import SinkRecorder, TapeSink
    from blackbox.codec import cbor
    from blackbox.proxy.supervisor import ProxyThread
    from blackbox.rec import recovery
    from blackbox.tape.keeper import Keeper
    from blackbox.tape.writer import TapeWriter

    try:
        os.makedirs(data_dir, mode=0o700, exist_ok=True)
        writer = TapeWriter(data_dir, mode="process", vantage=2).open()      # 2 = proxy (docs/format.md 0x03C)
    except Exception as exc:
        _say(f"cannot open a tape in {data_dir}: {type(exc).__name__}: {exc}")
        return EXIT_USAGE
    if not getattr(writer, "recording", True):
        # Degraded sink: forwarding still works and nothing is recorded. Say so rather than sealing an empty capsule
        # that looks like a quiet minute of traffic.
        _say(f"no segment could be allocated in {data_dir} ({getattr(writer, 'degraded_reason', None)}): the gateway "
             "will forward requests and record nothing this run")
    keeper = Keeper(writer).start()
    own_run_id = recovery.run_id_for(data_dir, writer.writer_uuid.hex())
    # With `--declared` the gateway keeps its own run id and *declares* that its tape belongs to `--run`; without it,
    # `--run` is this gateway's run id, which is what a client's `x-blackbox-run` matches by the same value (exact).
    run_id = own_run_id if args.declared else (args.run or own_run_id)
    writer.emit(C.KIND_RUN_START, cbor.encode({"run_id": run_id, "source": "proxy", "argv": None,
                                               "pid": os.getpid(), "vantage": "proxy"}))
    writer.flush()
    if args.declared:
        from blackbox.rec import correlate

        with contextlib.suppress(Exception):
            correlate.record_declared(data_dir, own_run_id, args.run, by="user")
        _say(f"declared: run {own_run_id} (this gateway's tape) belongs to run {args.run}")

    # One receiver, the same shape the launcher uses: `TapeSink` turns the proxy's seam events into MODEL_REQUEST /
    # MODEL_CHUNK / MODEL_RESPONSE frames on this writer's tape, and the proxy's fail-open wrapper means a sink that
    # raises costs frames, never a forwarded request. `installed_seam` names the seam on every request frame —
    # `SinkRecorder` forwards it as the `capture_seam` field — so the capsule says what crossed the socket was a proxy,
    # and `blackbox diagnose` prints its "whether the application read the bytes is not recorded" finding for it.
    receiver = SinkRecorder(TapeSink(writer.emit))
    receiver.installed_seam = "proxy"
    try:
        thread = ProxyThread(table, receiver=receiver, port=args.port,
                             retry_transmitted=args.retry_transmitted).start()
    except Exception as exc:
        _say(f"the listener could not start: {exc}")
        _close_quietly(writer, keeper, run_id, reason="listener_failed")
        return EXIT_REFUSED

    url = thread.url
    names = table.names()
    exports = _exports(table, url, run_id)
    ready = {"event": "ready", "url": url, "port": thread.port, "routes": names, "default": table.default,
             "run_id": run_id, "data_dir": data_dir, "exports": exports, "pid": os.getpid(),
             "urls": {name: f"{url}{table.route(name).prefix}" for name in names}}
    _say(f"listening on {url} (routes: {', '.join(names)}; default {table.default}; run {run_id}; data {data_dir})")
    if not args.json:
        for var in sorted(exports):
            print(f"export {var}={exports[var]}", file=sys.stderr, flush=True)
    else:
        print(json.dumps(ready, sort_keys=True), flush=True)

    stop = threading.Event()

    def _request_stop(signum: int, _frame: Any) -> None:     # noqa: ARG001 - the handler signature is fixed
        stop.set()

    previous: dict[Any, Any] = {}
    for attribute in ("SIGINT", "SIGTERM", "SIGBREAK"):
        number = getattr(signal, attribute, None)
        if number is None:
            continue
        with contextlib.suppress(ValueError, OSError):
            previous[number] = signal.signal(number, _request_stop)
    try:
        while not stop.is_set():
            stop.wait(0.25)
    except KeyboardInterrupt:                                # pragma: no cover - interactive Ctrl-C before the handler
        stop.set()
    finally:
        for number, handler in previous.items():
            with contextlib.suppress(Exception):
                signal.signal(number, handler)

    stats = thread.stats.as_dict() if thread.stats is not None else {}
    thread.stop()
    requests = int(stats.get("requests") or 0)
    with contextlib.suppress(Exception):
        writer.emit(C.KIND_MARK, cbor.encode({
            "name": "proxy_gateway", "requests": requests, "routes": names, "default": table.default,
            "per_route": stats.get("per_route") or {}, "refused": int(stats.get("refused") or 0),
            "loop_error_count": len(thread.loop_errors)}), priority=2)
    writer.emit(C.KIND_RUN_END, cbor.encode({"run_id": run_id, "exit_code": 0, "signaled": False,
                                             "stalled": False, "reason": "gateway_stopped", "requests": requests}))
    writer.flush()
    keeper.stop()
    writer.close()

    primary = writer.writer_uuid.hex()
    capsules: list[dict[str, Any]] = []
    for writer_uuid in [primary] + _closed_tapes(data_dir, run_id, primary):
        try:
            rec = recovery.recover(data_dir, writer_uuid)
        except Exception as exc:                         # a tape that cannot be recovered is reported, not fatal
            _say(f"recovery of tape {writer_uuid[:8]} failed: {type(exc).__name__}: {exc}")
            continue
        calls = _model_calls(rec.capsule_path)
        capsules.append({"writer_uuid": writer_uuid, "run_id": rec.run_id, "capsule_path": rec.capsule_path,
                         "capsule_root": rec.capsule_root, "run_status": rec.run_status, "state": rec.state,
                         "model_calls": calls})
        _say(f"sealed run {rec.run_id} -> {rec.capsule_path} ({calls} model call(s))")

    stopped = {"event": "stopped", "url": url, "run_id": run_id, "requests": requests,
               "streamed": int(stats.get("streamed") or 0), "refused": int(stats.get("refused") or 0),
               "data_dir": data_dir, "capsules": capsules}
    if args.json:
        print(json.dumps(stopped, sort_keys=True), flush=True)
    else:
        _say(f"stopped after {requests} request(s); {len(capsules)} capsule(s) under "
             f"{os.path.join(data_dir, 'capsules')}")
    return EXIT_OK


if __name__ == "__main__":                      # pragma: no cover - convenience
    raise SystemExit(main(sys.argv[1:]))
