#!/usr/bin/env python3
"""Record the film's real session: a clean venv with the built wheel, the demo incident, every CLI answer saved.

This is the script that produced `assets/cli/*` and `assets/ui/*` in this folder. It is kept so the film's pictures can
be re-made from source rather than trusted. Run it in a scratch directory; it writes only inside the directory you name.

    python3 run_session.py /opt/demo/film

What it does, in order (each step is the real product, nothing mocked but the local provider):
  1. venv + pip install of a locally built wheel of this repository;
  2. the incident's own app and mock provider, run under `blackbox run`;
  3. `blackbox ls`, `verify`, `diagnose`, `repair preview|apply|verify`;
  4. `blackbox desktop --no-window`, then a headless Chromium drives the app with real clicks and captures the pages.

The screenshots are taken with the same Puppeteer/Chromium pair the film's renderer uses.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FILM = ROOT / "demo" / "blackbox-film"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/opt/demo/film").resolve()
ASSETS = Path(__file__).resolve().parents[1] / "assets"
CLI, UI = ASSETS / "cli", ASSETS / "ui"
VENV = OUT / "venv"
PY = VENV / "bin" / "python"
BB = VENV / "bin" / "blackbox"
WORK = OUT / "work"


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd or OUT), env=env, capture_output=True, text=True, timeout=timeout, check=False)


def save(name: str, text: str) -> None:
    CLI.mkdir(parents=True, exist_ok=True)
    (CLI / name).write_text(text, encoding="utf-8")
    print(f"  wrote assets/cli/{name} ({len(text)} B)")


def main() -> int:
    CLI.mkdir(parents=True, exist_ok=True)
    UI.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)

    # 1. a clean venv and the built wheel -------------------------------------------------------------
    if not BB.exists():
        run([sys.executable, "-m", "venv", str(VENV)])
    run([str(PY), "-m", "pip", "install", "-q", "pytest"])
    wheel = OUT / "blackbox_recorder-0.1.0-py3-none-any.whl"
    if not wheel.exists():
        dist = ROOT / "dist"
        candidates = sorted(dist.glob("blackbox_recorder-*.whl")) if dist.exists() else []
        assert candidates, "build the wheel first: python -m build --wheel"
        shutil.copy(candidates[-1], wheel)
    run([str(PY), "-m", "pip", "install", "-q", "--no-deps", "--force-reinstall", str(wheel)])
    save("version.txt", run([str(BB), "--version"]).stdout)

    # 2. the incident under the real recorder ----------------------------------------------------------
    inc = FILM / "incident"
    for name in ("app.py", "mock_provider.py", "proposal.json"):
        shutil.copy(inc / name, WORK / name)
    if (WORK / "repo").exists():
        shutil.rmtree(WORK / "repo")
    shutil.copytree(inc / "repo", WORK / "repo")
    data = WORK / "data"
    if data.exists():
        shutil.rmtree(data)
    # A free loopback port, and the provider must be the process listening on it: a stale server on a fixed port would
    # answer instead and turn the recorded incident into a clean run.
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    provider = subprocess.Popen([str(PY), str(WORK / "mock_provider.py"), str(port)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.2)
        assert provider.poll() is None, "the mock provider died; is the port taken?"
        run_result = run([str(BB), "run", "--data-dir", "data", "--json",
                          "--upstream", f"openai=http://127.0.0.1:{port}@/openai",
                          "--", str(PY), "app.py"], cwd=WORK)
    finally:
        provider.send_signal(signal.SIGTERM)
        try:
            provider.wait(timeout=5)
        except subprocess.TimeoutExpired:
            provider.kill()
    save("run.out", run_result.stdout)
    save("run.err", run_result.stderr)
    assert '"exit_code": 3' in run_result.stdout, f"the incident must exit 3; got: {run_result.stdout[:200]}"

    listed = run([str(BB), "ls", "--data", "data"], cwd=WORK)
    save("ls.txt", listed.stdout)
    rows = [line.split() for line in listed.stdout.splitlines() if line.strip().startswith("c_")]
    rows.sort(key=lambda cells: int(cells[3]))
    capsule = rows[-1][0]                          # the capsule with the most events
    save("verify.txt", run([str(BB), "verify", f"data/capsules/{capsule}.bbx"], cwd=WORK).stdout)
    diag = run([str(BB), "diagnose", "data", "--json"], cwd=WORK)
    save("diagnosis.json", diag.stdout)
    report = run([str(BB), "diagnose", "data", "--out", "report.md", "--brief", "brief.md"], cwd=WORK)
    save("diagnose.txt", report.stdout + report.stderr)
    if (WORK / "report.md").exists():
        save("report.md", (WORK / "report.md").read_text(encoding="utf-8"))

    preview = run([str(BB), "repair", "preview", "proposal.json", "--repo", "repo"], cwd=WORK)
    save("repair-preview.txt", preview.stdout + preview.stderr)
    token = re.search(r"--approve ([0-9a-f]{16,})", preview.stdout)
    if token:
        applied = run([str(BB), "repair", "apply", "proposal.json", "--repo", "repo",
                       "--approve", token.group(1)], cwd=WORK)
        save("repair-apply.txt", applied.stdout + applied.stderr)
        verified = run([str(BB), "repair", "verify", "proposal.json", "--repo", "repo",
                        "--test", f"{PY} -m pytest -q"], cwd=WORK)
        save("repair-verify.txt", verified.stdout + verified.stderr)

    save("status.json", run([str(BB), "status", "--json"], cwd=WORK).stdout)

    # 3. the app, served by the real command, walked with real clicks -----------------------------------
    desktop = subprocess.Popen([str(BB), "desktop", "data", "--no-window", "--port", "8790", "--idle", "1800", "--json"],
                               cwd=WORK, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        line = desktop.stdout.readline()
        serving = json.loads(line)["serving"]
        print("  app is serving at", serving)
        keep = OUT / "serving.txt"
        keep.write_text(serving + "\n", encoding="utf-8")
        page_shot = OUT / "pages.mjs"
        page_shot.write_text(PAGES_JS, encoding="utf-8")
        node_env = {**os.environ, "LD_LIBRARY_PATH": os.environ.get("CHROMIUM_LIBS", "/tmp/al/lib")}
        chrome = subprocess.run(["node", str(page_shot), serving, str(UI), str(WORK), str(WORK / "proposal.json"),
                                 os.environ.get("CHROMIUM", "/tmp/chromium")],
                                capture_output=True, text=True, timeout=300, env=node_env)
        print(chrome.stdout.strip())
        if chrome.returncode != 0:
            print(chrome.stderr[-2000:], file=sys.stderr)
            return 1
    finally:
        desktop.send_signal(signal.SIGTERM)
        try:
            desktop.wait(timeout=5)
        except subprocess.TimeoutExpired:
            desktop.kill()
    print("done")
    return 0


PAGES_JS = r"""
// Real clicks, real pages: load the library, then click through the app the way a person does.
// Writes screenshots AND assets/ui/hotspots.json: where each clicked thing actually was, so the film's cursor
// clicks on the same pixels the browser clicked.
import puppeteer from "puppeteer-core";
import fs from "node:fs";
import path from "node:path";

const [serving, outDir, work, proposal, chromium] = process.argv.slice(2);
const browser = await puppeteer.launch({
  args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--hide-scrollbars",
         "--force-color-profile=srgb", "--disable-gpu", "--font-render-hinting=none"],
  defaultViewport: { width: 1440, height: 900, deviceScaleFactor: 2.5 },
  executablePath: chromium, headless: "shell",
  env: { ...process.env, LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH || "" },
});
const page = await browser.newPage();
const spots = { size: { width: 1440, height: 900 }, shots: {} };
const shot = async (name, extra = {}) => {
  await new Promise((r) => setTimeout(r, 250));
  const file = name.endsWith(".jpg") ? name : name + ".jpg";
  await page.screenshot({ path: path.join(outDir, file), type: "jpeg", quality: 90 });
  spots.shots[file.replace(".jpg", "")] = { scrollY: await page.evaluate(() => window.scrollY), ...extra };
  console.log("  shot", file, "←", page.url().replace(/^https?:\/\/[^/]+/, ""));
};
const box = async (selector) => {
  const el = await page.$(selector);
  if (!el) throw new Error(`missing: ${selector}`);
  const b = await el.boundingBox();
  return { x: (b.x + b.width / 2) / 1440, y: (b.y + b.height / 2) / 900 };
};
const clickAndWait = async (selector, name) => {
  const spot = await box(selector);
  const el = await page.$(selector);
  await Promise.all([page.waitForNavigation({ waitUntil: "load", timeout: 20000 }).catch(() => {}), el.click()]);
  await shot(name, { clicked: spot });
  return spot;
};

await page.goto(serving, { waitUntil: "load", timeout: 30000 });
await shot("01-library");
const rows = await page.$$eval("a.run", (as) => as.map((a) => ({ href: a.getAttribute("href"), text: a.textContent })));
const target = rows[rows.length - 1];
await clickAndWait(`a.run[href$="${path.basename(target.href)}"]`, "02-run");
await clickAndWait('a[href*="/verify/"]', "03-verify");
await page.goBack({ waitUntil: "load" });
await clickAndWait('a[href*="/diagnose/"]', "04-diagnose");
await page.goBack({ waitUntil: "load" });
await clickAndWait('a[href*="/repair"]', "05-repair-empty");

const q = new URLSearchParams({ proposal, repo: path.join(work, "repo") });
await page.goto(serving + "repair?" + q.toString(), { waitUntil: "load", timeout: 30000 });
await shot("06-repair-top");
await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
await shot("07-repair-gate");
await page.evaluate(() => window.scrollTo(0, 0));
await page.goto(serving + "onboarding", { waitUntil: "load", timeout: 30000 });
await shot("08-onboarding");

fs.writeFileSync(path.join(outDir, "hotspots.json"), JSON.stringify(spots, null, 2));
console.log("  wrote hotspots.json");
await browser.close();
"""


if __name__ == "__main__":
    raise SystemExit(main())
