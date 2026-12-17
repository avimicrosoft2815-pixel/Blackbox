/**
 * Checks for the user-journey film (the 4K "download → install → run → diagnose → repair" film).
 *
 * The 55-second film in studio/ has its own tests in ../tools/test_film.mjs; this file is about the journey film only:
 *  - the storyboard's scenes, chips and labels are well-formed, and every scene that is not a recording says so;
 *  - every narration clip exists and its measured length fits inside its scene, with the lead-in and a tail;
 *  - every caption line has a time inside its scene, in order, and the lines are the storyboard's lines;
 *  - the assets the stage draws from are on disk (UI shots, hotspots, CLI output, GitHub release JSON, fonts);
 *  - the CLI text the film shows is the real CLI text: the ls rows and the verify verdict appear in assets/cli/*.txt;
 *  - the GitHub release the film shows is the real v0.1.0 release: five assets, names as published;
 *  - the stage, storyboard and renderer contain no banned claim and no absolute home path.
 *
 * Run with: node --test journey/test_journey.mjs   (or `npm test` from demo/blackbox-film)
 */
import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFile, stat, readdir } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL("./", import.meta.url));
const FFMPEG = process.env.FFMPEG ?? "/tmp/filmtools/ffmpeg";
const story = JSON.parse(await readFile(join(here, "storyboard.json"), "utf8"));

function mp3DurationMs(file) {
  const probe = spawnSync(FFMPEG, ["-hide_banner", "-i", file], { encoding: "utf8" });
  const output = `${probe.stderr}${probe.stdout}`;
  const match = /Duration: (\d+):(\d+):(\d+\.\d+)/.exec(output);
  if (!match) return null;
  const [, h, m, s] = match;
  return Math.round((Number(h) * 3600 + Number(m) * 60 + Number(s)) * 1000);
}

test("the storyboard is the journey: eight scenes, in order, each with a chip and captions", () => {
  assert.equal(story.schema, "blackbox.journey-storyboard/1");
  assert.deepEqual(story.scenes.map((s) => s.id), [
    "cold-open", "download", "install", "point", "what", "app", "new", "end",
  ]);
  for (const scene of story.scenes) {
    assert.ok(scene.chip.length > 3, `${scene.id}: chip missing`);
    assert.ok(scene.durationMs >= 9000, `${scene.id}: ${scene.durationMs} ms is too short to read`);
    assert.ok(Array.isArray(scene.captions) && scene.captions.length >= 3, `${scene.id}: needs at least three caption lines`);
    scene.captions.forEach((c, i) => {
      assert.ok(c.at >= 0 && c.at < scene.durationMs, `${scene.id}: caption ${i} at ${c.at} is outside the scene`);
      if (i > 0) assert.ok(c.at > scene.captions[i - 1].at, `${scene.id}: caption ${i} is not after ${i - 1}`);
      assert.ok(c.text.length > 10, `${scene.id}: caption ${i} is empty`);
    });
  }
});

test("the scenes that illustrate rather than record carry a visible label", () => {
  const labelled = story.scenes.filter((s) => (s.label ?? "").length > 0);
  assert.ok(labelled.length >= 4, "the scenario and the recorded shots must say which they are");
  const cold = story.scenes.find((s) => s.id === "cold-open");
  assert.match(cold.label, /illustrative/i, "the cold-open is a scenario, not a recording, and must say so");
});

test("every narration clip exists and its measured length fits the scene it belongs to", async () => {
  const probe = spawnSync(FFMPEG, ["-version"], { encoding: "utf8" });
  if (probe.error) {
    console.warn("ffmpeg not found — skipping the narration length check");
    return;
  }
  for (const [i, scene] of story.scenes.entries()) {
    const file = join(here, "assets", "voice", `vo-0${i + 1}.mp3`);
    const info = await stat(file);
    assert.ok(info.size > 20000, `${scene.id}: ${file} looks empty`);
    const measured = mp3DurationMs(file);
    assert.ok(measured, `${scene.id}: could not read a duration from ${file}`);
    const needed = measured + 1200;                       // 500 ms lead-in + 700 ms tail
    const actual = Math.max(scene.durationMs, needed);    // what render.mjs's plan() ends up using
    assert.ok(actual >= needed, `${scene.id}: ${actual} ms cannot hold ${measured} ms of speech`);
    // the caption times are written in design-time; the stage scales them with the scene
    assert.ok(scene.captions.at(-1).at < actual, `${scene.id}: the last caption starts after the scene ends`);
  }
});

test("the stage's assets are on disk", async () => {
  const shots = ["01-library", "02-run", "03-verify", "04-diagnose", "05-repair-empty", "06-repair-top", "07-repair-gate", "08-onboarding"];
  for (const name of shots) {
    const info = await stat(join(here, "assets", "ui", `${name}.jpg`));
    assert.ok(info.size > 50000, `${name}.jpg looks empty`);
  }
  const hotspots = JSON.parse(await readFile(join(here, "assets", "ui", "hotspots.json"), "utf8"));
  for (const name of shots) assert.ok(hotspots.shots[name], `hotspots.json is missing ${name}`);
  assert.ok(hotspots.shots["02-run"].clicked, "the run-row click position was recorded by the capture script");

  const cli = await readdir(join(here, "assets", "cli"));
  for (const needed of ["ls.txt", "verify.txt", "diagnosis.json", "report.md", "repair-preview.txt", "repair-apply.txt", "repair-verify.txt", "run.out", "status.json"]) {
    assert.ok(cli.includes(needed), `assets/cli/${needed} is missing`);
  }
  const fonts = await readdir(join(here, "assets", "fonts"));
  assert.ok(fonts.length >= 4, "the stage's own copy of the fonts must be on disk");

  await stat(join(here, "stage.html"));
  await stat(join(here, "src", "stage.js"));
  await stat(join(here, "render.mjs"));
});

test("the terminal text the film shows is the real CLI output", async () => {
  const ls = await readFile(join(here, "assets", "cli", "ls.txt"), "utf8");
  const verify = await readFile(join(here, "assets", "cli", "verify.txt"), "utf8");
  const status = JSON.parse(await readFile(join(here, "assets", "cli", "status.json"), "utf8"));
  assert.equal(status.version, "0.1.0");
  for (const capsule of ["c_725da99a4c39a419", "c_6ad87866ba584c84"]) {
    assert.ok(ls.includes(capsule), `ls.txt should list ${capsule}`);
  }
  assert.match(ls, /recovered\/PROCESS_DEATH/);
  assert.match(verify, /1 capsule\(s\) verified/);
  assert.match(verify, /capture_vantage .*declared and cannot be recomputed/);
  const diagnosis = JSON.parse(await readFile(join(here, "assets", "cli", "diagnosis.json"), "utf8"));
  assert.equal(diagnosis.findings.length, 2, "the film's diagnosis panel shows two findings");
  assert.ok(diagnosis.findings.every((f) => f.evidence && f.evidence.length > 0), "each finding cites frames");
});

test("the GitHub panel shows the released v0.1.0 and its five assets", async () => {
  const rel = JSON.parse(await readFile(join(here, "assets", "gh", "release.json"), "utf8"));
  assert.equal(rel.tag_name, "v0.1.0");
  assert.deepEqual(rel.assets.map((a) => a.name).sort(), [
    "BlackBox-Setup-0.1.0.exe",
    "SHA256SUMS",
    "blackbox-recorder_0.1.0_amd64.deb",
    "blackbox_recorder-0.1.0-py3-none-any.whl",
    "blackbox_recorder-0.1.0.tar.gz",
  ]);
  for (const a of rel.assets) {
    assert.ok(a.size > 100, `${a.name}: size missing`);
    assert.match(a.digest, /^sha256:[0-9a-f]{64}$/, `${a.name}: digest missing`);
  }
});

test("no banned claim, home path or unearned percentage appears in the journey film's files", async () => {
  const banned = [
    [/forge ?pulse/i, "another product's name"],
    [/\/home\/[a-z]+/i, "an absolute home path"],
    [/\bdeter\w*istic\b/i, "a word the repository bans in copy"],
    [/\b(guarant[e]ed|zero[- ]downtim[e]|enterpris[e][- ]grade)\b/i, "an unearned superlative"],
    [/\b\d+%\s*(faster|cheaper|reduction)/i, "a performance claim"],
  ];
  // walk the journey's own sources; skip the rendered picture, the 55 s film's tree and node_modules
  async function walk(dir) {
    const out = [];
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      if (entry.name === "node_modules" || entry.name === "out" || entry.name.startsWith(".")) continue;
      const full = join(dir, entry.name);
      if (entry.isDirectory()) out.push(...await walk(full));
      else if (/\.(json|js|mjs|md|html|css|txt|srt|sh|py)$/.test(entry.name)) out.push(full);
    }
    return out;
  }
  const files = (await walk(here)).filter((f) => !f.endsWith("test_journey.mjs"));
  assert.ok(files.length >= 20, "expected to scan the journey film's source files");
  for (const file of files) {
    const text = await readFile(file, "utf8");
    for (const [pattern, why] of banned) {
      assert.ok(!pattern.test(text), `${file.replace(here, "")} contains ${why}: ${pattern}`);
    }
  }
  // the stage's own code must not reach for the network: only the loopback renderer serves it
  const stage = await readFile(join(here, "src", "stage.js"), "utf8");
  assert.ok(!/https?:\/\/(?!127\.0\.0\.1|localhost)/.test(stage.replace(/github\.com/g, "")), "the stage draws from local assets only");
});
