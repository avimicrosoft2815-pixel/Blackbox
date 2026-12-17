"""The release re-cut script, checked so the launch step cannot rot or run somewhere it should not.

The v0.1.0 tag was cut at `7b350a1`, one merge before the app-link fix (`1aacbe0`): a click in the published app from
the printed `/<token>/` URL resolved relative and landed on the app's own "No such run" page. The final tree fixes
that in `src/blackbox/ui/app.py`; `tools/release/recut.sh` is how the published assets get rebuilt from the final
`main` — it deletes the GitHub release and its tag, re-tags `main` and pushes, which re-runs the `release` and
`package-windows` workflows.

These checks are text-level and dry-run only: they prove the script refuses to tag the wrong commit, needs an explicit
`--yes` to change anything, and that the two workflows really do rebuild on a `v*` tag. They do **not** prove a release
was rebuilt — the Actions runs are the evidence for that.

    PYTHONPATH=src python3 -m pytest examples/verify/test_release_recut.py -q

Kept out of `tests/` because `docs/STATUS.md` pins that suite's count.
"""
from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "release" / "recut.sh"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
WINDOWS = ROOT / ".github" / "workflows" / "package-windows.yml"


def test_the_script_exists_and_is_a_dry_run_by_default() -> None:
    assert SCRIPT.is_file(), "tools/release/recut.sh is missing"
    assert SCRIPT.stat().st_mode & 0o111, "the script is not executable"
    text = SCRIPT.read_text(encoding="utf-8")
    assert '[ "${2:-}" = "--yes" ]' in text, "changes are gated behind an explicit --yes"
    assert "dry run" in text, "without --yes the script has to say it changed nothing"
    assert "--cleanup-tag" in text, "the GitHub release and its tag are removed together"
    assert "git tag -f" in text and "git push -f origin" in text


def test_it_refuses_wrong_branch_dirty_tree_stale_main_and_wrong_version() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for guard in ("not main", "working tree is not clean", "not origin/main", "does not match pyproject.toml"):
        assert guard in text, f"the script lost its guard: {guard!r}"
    proc = subprocess.run(["sh", str(SCRIPT), "v0.1.0"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if proc.returncode == 1 and "not main" in proc.stderr:
        return                                              # this checkout is a branch: the branch guard fired
    assert proc.returncode in (0, 1), proc.stderr
    assert "dry run" in proc.stdout or "not main" in proc.stderr


def test_the_tag_matches_the_package_version() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert f"v{version}" == "v0.1.0"
    assert ".dev" not in version, "the release workflow refuses a .dev version under a tag"


def test_a_v_tag_rebuilds_both_the_release_and_the_windows_installer() -> None:
    release = RELEASE.read_text(encoding="utf-8")
    assert re.search(r"tags:\s*\n\s*-\s*\"v\*\"", release), "the release workflow must run on a v* tag"
    assert "gh release upload \"$tag\" release-files/* --clobber" in release, (
        "a re-cut tag must replace the assets instead of failing on an existing release")
    assert "gh release create" in release, "a tag with no release must still create one"
    windows = WINDOWS.read_text(encoding="utf-8")
    assert re.search(r"tags:\s*\n\s*-\s*\"v\*\"", windows), "the Windows installer job must run on a v* tag"
    assert "gh release upload $env:GITHUB_REF_NAME $setup --clobber" in windows
