# Launch checklist — what to do on the final merge, in order

The code is final; the only thing left after the last pull request is merged is to rebuild the published release
assets, because the `v0.1.0` tag sits one merge before the app-link fix. Everything below is command-line, and every
command is one you can paste.

## 1. Why the release is re-cut

`v0.1.0` was tagged at `7b350a1`. `1aacbe0` (merged in PR #25) fixed the app's in-page links: the page wrote
`href="<token>/run/…"` while printing `http://127.0.0.1:<port>/<token>/`, so a real click went to
`/<token>/<token>/run/…` and landed on the app's own "No such run" page. The wheel, `.deb` and installer on the
release page were built from the tag, so they carry that bug; `main` does not.

`tools/release/recut.sh` deletes the GitHub release and its tag, re-tags `main`, and pushes — which re-runs the
`release` and `package-windows` workflows and replaces every asset (`--clobber` uploads, so a re-run is safe).

## 2. After the merge, on a clean `main`

```sh
git checkout main && git pull --ff-only
tools/release/recut.sh v0.1.0            # dry run: prints the commit it would tag, changes nothing
tools/release/recut.sh v0.1.0 --yes      # deletes the release + tag, re-tags main, pushes the tag
gh run watch                             # or open the Actions tab: `release` and `package-windows` on v0.1.0
```

Wait for both runs to finish green. `release` builds the sdist, wheel and `.deb`, verifies the wheel answers
`--version`, publishes the release with `SHA256SUMS`, and pushes the gateway image to
`ghcr.io/avimicrosoft2815-pixel/blackbox:0.1.0` and `:latest`. `package-windows` builds the installer on
`windows-latest`, smoke-tests it, and attaches `BlackBox-Setup-0.1.0.exe` to the release.

## 3. Check the release page

```sh
gh release view v0.1.0 --json assets -q '.assets[] | "\(.name) \(.size)"'
```

Expect exactly five assets: `blackbox-recorder_0.1.0_amd64.deb`, `BlackBox-Setup-0.1.0.exe`,
`blackbox_recorder-0.1.0-py3-none-any.whl`, `blackbox_recorder-0.1.0.tar.gz`, `SHA256SUMS`.

## 4. Verify the published wheel carries the link fix

```sh
python3 - <<'PY'
import io, urllib.request, zipfile
url = "https://github.com/avimicrosoft2815-pixel/Blackbox/releases/download/v0.1.0/blackbox_recorder-0.1.0-py3-none-any.whl"
data = urllib.request.urlopen(url, timeout=60).read()
src = zipfile.ZipFile(io.BytesIO(data)).read("blackbox/ui/app.py").decode()
assert 'href="/{token}' in src, "the published wheel still writes relative links"
print("published wheel carries the root-relative link fix")
PY
```

The wheel built from `7b350a1` fails that assertion; the one built from the final `main` passes.

## 5. What the launch still does not claim

These are not blockers; they are the honest blanks `docs/limitations.md` already lists, and the release notes repeat
them:

* the desktop window has not been opened on a real desktop, and no person has clicked through the Windows wizard;
* the Windows installer and the `.deb` are unsigned;
* nothing is on PyPI — the release page is the distribution (`blackbox-recorder` there is another project);
* macOS is CI-passing and untested by hand;
* the gates in `docs/gates/` are not signed by an independent reviewer.
