#!/bin/sh
# Re-cut the release tag from the current `main`, so the published assets are built from the final tree.
#
# The v0.1.0 tag was cut at 7b350a1, one merge before the app-link fix (`1aacbe0`): the published wheel, .deb and
# installer resolve the app's in-page links relatively, so a click from the printed `/<token>/` URL lands on
# "No such run". This script deletes that release and tag and pushes the tag again at `main`, which re-runs the
# `release` and `package-windows` workflows and replaces every asset.
#
#   tools/release/recut.sh v0.1.0            # prints what it will do, changes nothing
#   tools/release/recut.sh v0.1.0 --yes      # deletes the release and tag, re-tags `main`, pushes the tag
#
# It refuses: on another branch, on a dirty tree, when `main` is behind `origin/main`, or when the version in
# `pyproject.toml` does not match the tag (the release workflow's own first check).
set -eu

tag="${1:-}"
yes=""
[ "${2:-}" = "--yes" ] && yes="--yes"

case "$tag" in
  v[0-9]*) ;;
  *) echo "usage: tools/release/recut.sh v<version> [--yes]" >&2; exit 2 ;;
esac

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$root"

branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$branch" != "main" ]; then
  echo "recut: on '$branch', not main — merge the pull request first, then re-run on main" >&2
  exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
  echo "recut: the working tree is not clean; commit or stash first" >&2
  exit 1
fi
git fetch -q origin main
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
  echo "recut: local main is not origin/main; pull first" >&2
  exit 1
fi
version=$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
if [ "$tag" != "v$version" ]; then
  echo "recut: tag $tag does not match pyproject.toml version $version" >&2
  exit 1
fi

echo "recut: tag    $tag"
echo "recut: commit $(git rev-parse HEAD) ($(git log -1 --format=%s))"
echo "recut: do     delete the GitHub release + tag $tag, re-tag this commit, push the tag"
if [ "$yes" != "--yes" ]; then
  echo "recut: dry run — pass --yes to do it"
  exit 0
fi

gh release delete "$tag" --yes --cleanup-tag 2>/dev/null || true
git tag -f "$tag" HEAD
git push -f origin "refs/tags/$tag"
echo "recut: pushed $tag at $(git rev-parse --short HEAD); the release and package-windows workflows rebuild every asset"
