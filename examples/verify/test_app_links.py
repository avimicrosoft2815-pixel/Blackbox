"""Every link the app page renders must resolve from the URL the app prints.

`blackbox desktop` prints `http://127.0.0.1:<port>/<token>/` — with a trailing slash. In v0.1.0 the page wrote its
links relative (`<token>/run/<name>`), so a click from that printed URL went to `/<token>/<token>/run/<name>` and the
app answered its own "No such run" page. The existing UI tests fetch each route by joining the base and the route, which
is exactly the thing a browser does *not* do with a relative href, so the chain passed while a real click failed.

This file resolves every `href` and `action` the way a browser does (`urllib.parse.urljoin` against the page URL the app
prints) and asserts the result is a route the server answers 200. Report-only on failure names the element, so a
regression says which link broke.

    PYTHONPATH=src python3 -m pytest examples/verify/test_app_links.py -q

Kept out of `tests/` because `docs/STATUS.md` pins that suite's count.
"""
from __future__ import annotations

import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from blackbox.ui import app as app_mod

ATTRIBUTE = re.compile(r'(href|action)="([^"]*)"')


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def _capsule(tmp_path: Path) -> tuple[Path, str]:
    """A capsule the app can list: sealed by the real launcher running the cheapest real child there is."""
    data_dir = tmp_path / "data"
    (data_dir / "capsules").mkdir(parents=True)
    import os
    import subprocess

    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(ROOT / "src"),
           "BLACKBOX_DATA_DIR": str(data_dir)}
    child = subprocess.run(
        [sys.executable, "-m", "blackbox", "run", "--no-proxy", "--no-sdk", "--no-hooks",
         "--data-dir", str(data_dir), "--", sys.executable, "-c", "print('ok')"],
        capture_output=True, text=True, env=env, timeout=120, check=False)
    assert child.returncode == 0, child.stderr[-400:]
    names = sorted(path.name for path in (data_dir / "capsules").glob("*.bbx"))
    assert names, "the launcher sealed no capsule"
    return data_dir, names[0]


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory):
    data_dir, name = _capsule(tmp_path_factory.mktemp("links"))
    server = app_mod.start(str(data_dir))
    yield server, name
    server.stop()


def test_every_rendered_link_resolves_from_the_printed_url(served) -> None:
    server, name = served
    printed = server.url                                    # what `blackbox desktop` prints: ends with `/`
    assert printed.endswith("/"), "the printed URL is the one with the trailing slash"

    pages = {
        "library": printed,
        "run": printed + f"run/{name}",
        "verify": printed + f"verify/{name}",
        "diagnose": printed + f"diagnose/{name}",
        "repair": printed + "repair",
        "onboarding": printed + "onboarding",
    }
    checked = 0
    for label, page_url in pages.items():
        status, page = _get(page_url)
        assert status == 200, f"{label} page answered {status} at {page_url}"
        for attribute, value in ATTRIBUTE.findall(page):
            if not value or value.startswith(("#", "http://", "https://", "mailto:", "data:")):
                continue
            target = urllib.parse.urljoin(page_url, value)
            assert f"/{server.token}/{server.token}" not in target, \
                f"{label}: {attribute}=\"{value}\" resolves to a doubled token path: {target}"
            # A POST-only route is not fetched with GET; the link form only renders on the preview page.
            if attribute == "action" and "/repair/" in target:
                status, _ = _get(target)
                assert status == 404, f"{label}: {attribute}={value} answered {status} on GET; a GET must never write"
                continue
            status, body = _get(target)
            assert status == 200, f"{label}: {attribute}=\"{value}\" resolves to {target}, which answered {status}"
            assert "No such run" not in body, f"{label}: {attribute}=\"{value}\" lands on the app's not-found page"
            checked += 1
    assert checked >= 12, f"expected to walk the app's own links, saw {checked}"


def test_the_gate_forms_post_to_rooted_paths_when_a_proposal_is_loaded(served, tmp_path: Path) -> None:
    """With a real proposal loaded, the two POST forms (`apply`, `tests`) render; both must carry an absolute path."""
    import hashlib
    import json

    server, _ = served
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "app.py"
    target.write_text("def handler():\n    return 1\n", encoding="utf-8")
    document = {
        "schema": "blackbox.repair-proposal/1",
        "title": "return 2 instead of 1",
        "rationale": "a change a person can see before approving",
        "tests": ["true"],
        "risk": ["changes the return value"],
        "changes": [{"path": "app.py", "expected_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                     "content": "def handler():\n    return 2\n"}],
    }
    proposal = tmp_path / "proposal.json"
    proposal.write_text(json.dumps(document), encoding="utf-8")
    query = urllib.parse.urlencode({"proposal": str(proposal), "repo": str(repo)})
    status, page = _get(f"{server.url}repair?{query}")
    assert status == 200
    actions = sorted({value for attribute, value in ATTRIBUTE.findall(page) if attribute == "action"})
    assert any(value.endswith("/repair/apply") for value in actions), actions
    assert any(value.endswith("/repair/tests") for value in actions), actions
    for value in actions:
        assert value.startswith(f"/{server.token}/"), f"form action is not rooted at the token: {value}"
        resolved = urllib.parse.urljoin(server.url, value)
        assert f"/{server.token}/{server.token}" not in resolved, resolved


def test_a_refused_post_still_reads_its_body_so_the_client_sees_the_refusal(served) -> None:
    """A POST refused before the body is read resets the client mid-write (`WinError 10053` on Windows CI).

    `test_a_post_that_is_not_a_form_is_refused` in `tests/test_ui_safety.py` failed on the Windows 3.11 cell of PR #26's
    run `50101729366` with exactly that `ConnectionAbortedError`: the handler answered `400` while the client was still
    writing its body, and the client got its write aborted instead of the response. The handler drains the body before
    the first refusal now; this checks the same shape for a wrong path token and a wrong content type over one socket
    each, which is what the Windows client did.

    Kept out of `tests/` because `docs/STATUS.md` pins that suite's count.
    """
    import http.client

    server, _ = served

    def post(path: str, body: bytes, content_type: str = "text/plain") -> int:
        parsed = urllib.parse.urlparse(server.url)
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=30)
        try:
            conn.request("POST", path, body=body, headers={"Content-Type": content_type})
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    # wrong token: refused at the first check, after the body has been read
    assert post("/not-the-token/repair/tests", b"repo=/tmp&confirm=yes") == 404
    # right token, wrong content type: refused at the fourth check, also after the body has been read
    assert post(f"/{server.token}/repair/tests", b"repo=/tmp&confirm=yes") == 400
