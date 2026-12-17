"""`blackbox recover` — seal the tapes a dead process left behind into capsules.

`blackbox proxy` and `blackbox run` seal and recover their tapes when they stop *cleanly* (SIGINT/SIGTERM, or the
child exiting). A `SIGKILL`, a crash, a machine lost power, a container killed without a grace period: none of those
run the shutdown path, so the tape stays open and no capsule exists. The frames are on disk and intact up to the last
one, and recovery was always able to build the capsule from them (`rec.recovery.Recovery`) — there was simply no
command a person could run to ask for it.

This command is that ask:

    blackbox recover                       # every tape whose writer is not alive, newest first
    blackbox recover --writer <uuid>       # one tape, named
    blackbox recover --all                 # also re-run tapes that already have a capsule (idempotent)
    blackbox recover --force               # seal a tape whose process still looks alive (says why that is a risk)
    blackbox recover --json

A tape whose writer process is still alive is **not** sealed without `--force`: sealing a prefix of a tape that is
still growing produces a capsule the recovery would then adopt for every later attempt. "Alive" is decided from the
tape's own `meta` page (its pid and the boot id hash) through the platform shim, and a pid that cannot be probed is
treated as alive — "cannot tell" is not permission to seal.

Exit codes: **0** every tape was recovered or there was nothing to do, **1** a tape was refused (live writer without
`--force`) or failed to recover, **2** usage or the data directory is not a directory. `--json` prints one object
with the capsule list on stdout; notices go to stderr.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from blackbox.cli.paths import default_data_dir


def _say(message: str) -> None:
    print(f"blackbox recover: {message}", file=sys.stderr, flush=True)


def _model_calls(capsule_path: str | None) -> int | None:
    if not capsule_path:
        return None
    try:
        from blackbox.cap.format import read_capsule

        capture = read_capsule(capsule_path, max_bytes=32 << 20).manifest.get("capture") or {}
        value = capture.get("model_calls")
        return int(value) if value is not None else None
    except Exception:
        return None


def _capsule_exists(data_dir: str, writer_uuid: str) -> bool:
    """Whether this tape already has its capsule, without running recovery to find out."""
    try:
        from blackbox.rec.recovery import Recovery

        return os.path.exists(Recovery(data_dir, writer_uuid).capsule_path)
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="blackbox recover",
        description="Seal the tapes a stopped or killed process left behind into capsules. A tape whose writer is "
                    "still alive is skipped unless --force; recovery is idempotent.")
    ap.add_argument("--data", default=None,
                    help="data directory (default $BLACKBOX_DATA_DIR, $BLACKBOX_HOME, or the current directory)")
    ap.add_argument("--writer", default=None, metavar="UUID",
                    help="recover only this tape (the writer uuid that names its folder under tape/)")
    ap.add_argument("--all", action="store_true",
                    help="also process tapes that already have a capsule (recovery adopts the archive; never re-seals)")
    ap.add_argument("--force", action="store_true",
                    help="seal a tape whose writing process still looks alive (a live tape can grow after the seal)")
    ap.add_argument("--json", action="store_true", help="print the recovered capsules as one JSON object")
    args = ap.parse_args(argv)

    data_dir = os.path.abspath(default_data_dir(args.data))
    if os.path.exists(data_dir) and not os.path.isdir(data_dir):
        _say(f"{data_dir} is not a directory")
        return 2

    from blackbox.rec import discover, recovery
    from blackbox.rec.discover import tape_is_live

    if not os.path.isdir(data_dir):
        _say(f"{data_dir} is not a directory")
        return 2
    try:
        entries = discover.discover(data_dir)
    except Exception as exc:
        _say(f"cannot scan {data_dir}: {type(exc).__name__}: {exc}")
        return 2
    if args.writer:
        wanted = args.writer.strip().lower()
        entries = [entry for entry in entries if entry.writer_uuid == wanted]
        if not entries:
            _say(f"no tape with writer uuid {args.writer} under {os.path.join(data_dir, 'tape')}")
            return 2

    recovered: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    refused = False
    for entry in reversed(entries):                     # newest first, which is what a person wants after a crash
        uuid = entry.writer_uuid
        live, pid = tape_is_live(entry.tape_dir)
        if live and not args.force:
            refused = True
            skipped.append({"writer_uuid": uuid, "reason": f"writer looks alive (pid {pid}); pass --force to seal it "
                                                           f"anyway", "live": True, "pid": pid})
            _say(f"skipping tape {uuid[:8]}: writer looks alive (pid {pid}); pass --force if it is not")
            continue
        if live and args.force:
            _say(f"--force: sealing tape {uuid[:8]} although pid {pid} looks alive; the capsule will hold a prefix")
        # An empty tape is not a run: a writer that opened and died before its first frame leaves no capsule to make.
        if not entry.segments:
            skipped.append({"writer_uuid": uuid, "reason": "no segments: the tape holds no frames", "live": bool(live),
                            "pid": pid})
            continue
        if not args.all and _capsule_exists(data_dir, uuid):
            skipped.append({"writer_uuid": uuid, "reason": "already has a capsule; --all re-runs it (idempotent)",
                            "live": bool(live), "pid": pid})
            continue
        try:
            result = recovery.recover(data_dir, uuid)
        except Exception as exc:
            failed.append({"writer_uuid": uuid, "error": f"{getattr(exc, 'code', type(exc).__name__)}: {exc}"})
            _say(f"recovery of tape {uuid[:8]} failed: {getattr(exc, 'code', type(exc).__name__)}: {exc}")
            continue
        row = {"writer_uuid": uuid, "run_id": result.run_id, "capsule_path": result.capsule_path,
               "capsule_root": result.capsule_root, "run_status": result.run_status,
               "status_cause": result.status_cause, "state": result.state,
               "steps_run": result.steps_run, "steps_skipped": result.steps_skipped,
               "model_calls": _model_calls(result.capsule_path), "adopted": not result.steps_run}
        recovered.append(row)
        _say(f"recovered tape {uuid[:8]} -> {result.capsule_path} (run {result.run_id}, {row['model_calls']} model "
             f"call(s), {result.run_status})")

    payload = {"data_dir": data_dir, "recovered": recovered, "skipped": skipped, "failed": failed,
               "force": bool(args.force), "all": bool(args.all)}
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        if not recovered and not skipped and not failed:
            print(f"blackbox recover: nothing to recover in {data_dir} (no tape with a live or dead writer)")
        for row in recovered:
            print(f"{row['capsule_path']}  run {row['run_id']}  {row['run_status']}  "
                  f"{row['model_calls']} model call(s)")
        if not recovered and skipped and not refused:
            print(f"blackbox recover: {len(skipped)} tape(s) already have a capsule; pass --all to re-run recovery")
    if refused or failed:
        return 1
    return 0


if __name__ == "__main__":                                  # pragma: no cover - convenience
    raise SystemExit(main(sys.argv[1:]))
