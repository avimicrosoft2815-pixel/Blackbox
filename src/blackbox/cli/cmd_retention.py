"""`blackbox retention` — what the retention policy would delete, and why, without deleting anything.

    blackbox retention                                  # explain against the configured limits
    blackbox retention --max-bytes 5000000 --keep-hours 24
    blackbox retention --json

Retention is normally applied by the writer that owns a tape, at the moment it rolls a segment: committing a `GAP`, then
unlinking, in that order. This command deliberately cannot delete: it has no writer, so it cannot commit the `GAP` that
makes a deletion honest, and a tool that unlinked a segment without one would leave a tape that looks whole and is not.
What it can do — and what the release gate asks for — is explain every deletion before it happens: one row per segment,
the reason it is a victim or not, and the `GAP` span that the real pass would declare.

With `--apply` the command opens the tape's own writer and performs the deletion the plan describes: it commits one
`GAP` frame per span, publishes it, then unlinks the victim segments and their seals, and closes the writer again.
The dry run is still the default, and a plan with no writer still deletes nothing; `--apply` exists so that removing
evidence is a deliberate act rather than a side effect of looking at the plan.

Exit codes: **0** a plan was produced (including "nothing to delete"), or `--apply` finished with nothing blocked,
**1** `--apply` was blocked (a segment a reader holds open, or a writer that degraded before the GAP), **2** the data
directory or tape cannot be read.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from blackbox.cli.paths import default_data_dir
from blackbox.tape import retention as retention_mod
from blackbox.tape import scanner


def _newest_tape(data_dir: str) -> tuple[str, str] | None:
    root = os.path.join(data_dir, "tape")
    if not os.path.isdir(root):
        return None
    best: tuple[int, str] | None = None
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if not os.path.isdir(path):
            continue
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            continue
        if best is None or mtime > best[0]:
            best = (mtime, name)
    return (os.path.join(root, best[1]), best[1]) if best else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="blackbox retention",
        description="Explain what the retention policy would delete from a tape, and why. Without --apply this "
                    "command never deletes: deletion has to commit a GAP frame first, which only the tape's writer "
                    "can do, and --apply gives the command that writer.")
    ap.add_argument("--data", help="data directory (default $BLACKBOX_DATA_DIR, $BLACKBOX_HOME, or the current directory)")
    ap.add_argument("--max-bytes", type=int, default=None, help="the budget for one tape, in bytes")
    ap.add_argument("--keep-hours", type=float, default=None, help="do not delete anything younger than this many hours")
    ap.add_argument("--apply", action="store_true",
                    help="delete the segments the plan names: commit a GAP with the tape's own writer first, then "
                         "unlink the segment and its seal. Without this flag the command only explains")
    ap.add_argument("--json", action="store_true", help="print the plan as JSON")
    args = ap.parse_args(argv)

    data_dir = args.data or default_data_dir()
    if not os.path.isdir(data_dir):
        print(f"blackbox retention: {data_dir} is not a directory", file=sys.stderr)
        return 2
    found = _newest_tape(data_dir)
    if found is None:
        print(f"blackbox retention: {data_dir} holds no tape", file=sys.stderr)
        return 2
    tape_dir, writer_uuid = found
    try:
        scan = scanner.scan(data_dir, writer_uuid)
    except Exception as exc:
        print(f"blackbox retention: {getattr(exc, 'code', type(exc).__name__)}: {exc}", file=sys.stderr)
        return 2
    if scan.head is None:
        print(f"blackbox retention: the newest tape ({writer_uuid}) has no valid head", file=sys.stderr)
        return 2

    if args.apply:
        return _apply(data_dir, tape_dir, writer_uuid, scan.head.active_segment,
                      max_bytes=args.max_bytes, keep_hours=args.keep_hours, as_json=args.json)

    plan = retention_mod.select(tape_dir, active_segment=scan.head.active_segment,
                                max_bytes=args.max_bytes, keep_hours=args.keep_hours)
    rows = retention_mod.explain(plan)
    would_declare: list[dict[str, int | list[int]]] = []
    if plan["victims"]:
        spans = [(c["first_seq"], c["last_seq"]) for c in plan["victims"]]
        would_declare = [{"from": min(a for a, _ in spans), "to": max(b for _, b in spans),
                          "segments": sorted(c["segment"] for c in plan["victims"])}]

    if args.json:
        print(json.dumps({"tape": tape_dir, "writer_uuid": writer_uuid, "dry_run": True,
                          "limits": {"max_bytes": args.max_bytes, "keep_hours": args.keep_hours},
                          "tape_bytes": plan["tape_bytes"], "sealed_bytes": plan["sealed_bytes"],
                          "active_bytes": plan["active_bytes"], "would_free_bytes": plan["freed_bytes"],
                          "bytes_after": plan["keep_bytes"], "under_budget": plan["under_budget"],
                          "would_declare": would_declare, "segments": rows}, indent=2, sort_keys=True))
        return 0

    print(f"blackbox retention: {tape_dir}")
    print(f"  {plan['tape_bytes']} B on the tape: {plan['sealed_bytes']} B sealed in "
          f"{len(plan['candidates'])} segment(s), {plan['active_bytes']} B active")
    limits = []
    if args.max_bytes is not None:
        limits.append(f"budget {args.max_bytes} B")
    if args.keep_hours is not None:
        limits.append(f"keep window {args.keep_hours:g} h")
    print(f"  limits: {', '.join(limits) if limits else 'none given — nothing would be deleted'}")
    print("  dry run: this command never deletes; the writer commits a GAP first, then unlinks")
    for row in rows:
        span = f"seq {row['first_seq']}–{row['last_seq']}" if row["first_seq"] is not None else "seq unknown"
        print(f"  segment {row['segment']:>2}  {span:<16} {row['bytes']:>8} B  {row['verdict']:<7} "
              f"{'; '.join(row['reasons'])}")
    if would_declare:
        planned = would_declare[0]
        print(f"  would free {plan['freed_bytes']} B; {plan['keep_bytes']} B would remain. The real pass would commit "
              f"one GAP for seq {planned['from']}–{planned['to']}.")
    else:
        print(f"  nothing would be deleted; {plan['keep_bytes']} B would remain.")
    return 0


def _apply(data_dir: str, tape_dir: str, writer_uuid: str, active_segment: int, *,
           max_bytes: int | None, keep_hours: float | None, as_json: bool) -> int:
    """`retention --apply`: the real pass, through the tape's own writer, so the hole is declared before it is cut.

    The writer is reopened on the existing tape (same writer uuid, same segment bytes from its meta page), the
    `GAP` is committed and published by `retention.apply`, and the writer is closed before anything is printed so a
    failed close cannot leave a tape open behind a success message. A writer that degrades (`recording` False) commits
    no GAP and deletes nothing; `retention.apply` reports that as `aborted` and this returns 1.
    """
    from blackbox.tape.writer import TapeWriter

    try:
        writer = TapeWriter(data_dir, writer_uuid=bytes.fromhex(writer_uuid)).open()
    except Exception as exc:
        msg = f"cannot open the tape's writer: {getattr(exc, 'code', type(exc).__name__)}: {exc}"
        print(f"blackbox retention: {msg}", file=sys.stderr)
        return 2
    try:
        if not getattr(writer, "recording", True):
            print(f"blackbox retention: the writer degraded ({getattr(writer, 'degraded_reason', None)}); refusing "
                  f"to delete without a GAP", file=sys.stderr)
            return 1
        result = retention_mod.apply(writer, max_bytes=max_bytes, keep_hours=keep_hours, dry_run=False)
    except Exception as exc:
        print(f"blackbox retention: apply failed: {getattr(exc, 'code', type(exc).__name__)}: {exc}",
              file=sys.stderr)
        return 1
    finally:
        import contextlib

        with contextlib.suppress(Exception):
            writer.close()

    deleted = result.get("deleted") or []
    blocked = result.get("blocked") or []
    aborted = result.get("aborted")
    payload = {"tape": tape_dir, "writer_uuid": writer_uuid, "dry_run": False,
               "limits": {"max_bytes": max_bytes, "keep_hours": keep_hours},
               "deleted": deleted, "blocked": blocked, "merged": bool(result.get("merged")),
               "freed_bytes": sum(int(item.get("bytes") or 0) for item in deleted),
               "aborted": aborted, "active_segment": active_segment}
    ok = not blocked and not aborted
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0 if ok else 1
    print(f"blackbox retention: {tape_dir}")
    if aborted:
        print(f"  apply aborted: {aborted}")
    elif not deleted:
        print("  apply: nothing to delete; no segment was removed and no GAP was written")
    for item in deleted:
        print(f"  deleted segment {item['segment']:>2}  seq {item['first_seq']}–{item['last_seq']}  "
              f"{item['bytes']} B")
    if deleted and not aborted:
        print(f"  freed {payload['freed_bytes']} B; the GAP frame that declares the hole was committed before the "
              f"unlink")
    for item in blocked:
        print(f"  blocked segment {item['segment']}: {item.get('error') or item.get('path')}")
    return 0 if ok else 1
