#!/usr/bin/env node
/**
 * Render the user-journey film: a headless-Chromium stage drawn by `stage.html` + `src/stage.js`, frame by frame,
 * piped as JPEG into ffmpeg with the narration mixed in at each scene's measured offset.
 *
 *   node render.mjs --width 3840 --height 2160 --label 4k
 *   node render.mjs --width 1920 --height 1080 --label 1080p
 *   node render.mjs --limit 120 --out out/probe.mp4 --no-audio      # a short probe
 *   node render.mjs --still --ms 42000 --out out/still.jpg          # one frame
 *
 * Why Chromium: the stage is HTML/CSS/canvas, so the film shows the *real* BlackBox app screenshots captured by
 * `session/run_session.py`, laid out by the same CSS a browser uses. There is no second drawing of the UI.
 *
 * Requires: a Chromium binary (`CHROMIUM`, default /tmp/chromium), its NSS/nspr shared libraries (`CHROMIUM_LIBS`,
 * default /tmp/al/lib), and an ffmpeg binary (`FFMPEG`, default /tmp/filmtools/ffmpeg). None of the three is vendored
 * here; `README.md` says where each came from.
 */
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { createReadStream } from "node:fs";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import { dirname, extname, join, normalize, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const here = dirname(fileURLToPath(import.meta.url));
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json",
  ".jpg": "image/jpeg", ".png": "image/png", ".woff2": "font/woff2", ".css": "text/css", ".mp3": "audio/mpeg" };

/** The stage is served over loopback (not file://) so `fetch()` of the real assets works like it does in a browser. */
async function serveStage() {
  const server = createServer(async (req, res) => {
    const rel = decodeURIComponent((req.url || "/").split("?")[0]);
    const target = normalize(join(here, rel === "/" ? "/stage.html" : rel));
    if (!target.startsWith(here + sep) && target !== here) { res.writeHead(403); res.end(); return; }
    try {
      const info = await stat(target);
      if (info.isDirectory()) { res.writeHead(404); res.end(); return; }
      res.writeHead(200, { "content-type": TYPES[extname(target)] || "application/octet-stream", "content-length": String(info.size) });
      createReadStream(target).pipe(res);
    } catch { res.writeHead(404); res.end("not found"); }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  return { server, port: server.address().port };
}
const SOUND_DIR = join(here, "studio-sfx");
const VOICE_DIR = join(here, "assets", "voice");

const FFMPEG = process.env.FFMPEG ?? "/tmp/filmtools/ffmpeg";
const CHROMIUM = process.env.CHROMIUM ?? "/tmp/chromium";
const CHROMIUM_LIBS = process.env.CHROMIUM_LIBS ?? "/tmp/al/lib";
const LEAD_MS = 500;

function parseArgs(argv) {
  const args = { width: 1920, height: 1080, fps: 30, out: null, crf: 21, limit: null, audio: true, label: "1080p",
                 still: false, ms: null, from: 0, preset: "veryfast" };
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i], value = argv[i + 1];
    if (key === "--width") { args.width = Number(value); i += 1; }
    else if (key === "--height") { args.height = Number(value); i += 1; }
    else if (key === "--fps") { args.fps = Number(value); i += 1; }
    else if (key === "--out") { args.out = value; i += 1; }
    else if (key === "--crf") { args.crf = Number(value); i += 1; }
    else if (key === "--limit") { args.limit = Number(value); i += 1; }
    else if (key === "--label") { args.label = value; i += 1; }
    else if (key === "--no-audio") { args.audio = false; }
    else if (key === "--still") { args.still = true; }
    else if (key === "--ms") { args.ms = Number(value); i += 1; }
    else if (key === "--from") { args.from = Number(value); i += 1; }
    else if (key === "--preset") { args.preset = value; i += 1; }
  }
  if (args.height >= 2000 && args.width < 3000) args.width = 3840;
  if (args.width >= 3000) args.height = 2160;   // one canvas: the stage is laid out at 4K
  if (!args.out) args.out = join(here, "out", `blackbox-journey-${args.label}.mp4`);
  args.segment = args.out.replace(/\.mp4$/, ".video.mp4");
  return args;
}

function probeDurationMs(file) {
  return new Promise((res) => {
    const p = spawn(FFMPEG, ["-hide_banner", "-i", file], { stdio: ["ignore", "pipe", "pipe"] });
    let err = "";
    p.stderr.on("data", (c) => { err += c.toString(); });
    p.on("close", () => {
      const m = /Duration: (\d+):(\d+):(\d+\.\d+)/.exec(err);
      res(m ? Math.round((Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3])) * 1000) : null);
    });
  });
}

async function launch() {
  process.env.LD_LIBRARY_PATH = [CHROMIUM_LIBS, process.env.LD_LIBRARY_PATH].filter(Boolean).join(":");
  return puppeteer.launch({
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--hide-scrollbars",
           "--force-color-profile=srgb", "--disable-gpu", "--allow-file-access-from-files",
           "--font-render-hinting=none", "--disable-lcd-text"],
    defaultViewport: { width: 3840, height: 2160, deviceScaleFactor: 1 },
    executablePath: CHROMIUM,
    headless: "shell",
    env: { ...process.env, LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH },
  });
}

/** Scene durations come from the narration: clip length + lead-in + tail, never from a hand-typed number. */
async function plan() {
  const story = JSON.parse(await readFile(join(here, "storyboard.json"), "utf8"));
  const measured = [];
  for (const [i, scene] of story.scenes.entries()) {
    const audio = join(VOICE_DIR, `vo-0${i + 1}.mp3`);
    const audioMs = await probeDurationMs(audio);
    if (!audioMs) throw new Error(`no narration duration for ${audio}`);
    const durationMs = Math.max(scene.durationMs, audioMs + LEAD_MS + 700);
    measured.push({ ...scene, audioMs, durationMs, audio });
  }
  return { ...story, scenes: measured };
}

function buildSrt(spec) {
  const stamp = (ms) => {
    const safe = Math.max(0, Math.round(ms));
    const h = String(Math.floor(safe / 3600000)).padStart(2, "0");
    const m = String(Math.floor((safe % 3600000) / 60000)).padStart(2, "0");
    const s = String(Math.floor((safe % 60000) / 1000)).padStart(2, "0");
    return `${h}:${m}:${s},${String(safe % 1000).padStart(3, "0")}`;
  };
  const cues = [];
  let start = 0;
  for (const scene of spec.scenes) {
    for (const cap of scene.captions) {
      cues.push(`${cues.length + 1}\n${stamp(start + cap.at)} --> ${stamp(start + cap.until)}\n${cap.text}\n`);
    }
    start += scene.durationMs;
  }
  return cues.join("\n");
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const spec = await plan();
  const total = spec.scenes.reduce((a, s) => a + s.durationMs, 0);

  // Caption timings. The storyboard gives each line an `at` in the scene's *design* time; when narration makes the scene
  // longer than designed, the whole timeline stretches with it (the stage paints at design pace too), so a line that
  // lands on a beat of the picture still lands on the same beat after the stretch.
  const captionsByScene = {};
  {
    for (const s of spec.scenes) {
      const design = s.designMs ?? s.durationMs;
      const raw = Array.isArray(s.captions) && s.captions.length ? s.captions : [];
      const lines = raw.map((c, i) => (typeof c === "string" ? { text: c, at: null, i } : { text: c.text, at: c.at ?? null, i }));
      // `at` is given in design-time; the stage paints at design-time too, so do NOT rescale it — the renderer's
      // plan() already stretched durationMs to hold the narration, and the stage slow-motion is what keeps them in sync.
      const scale = 1;
      s.captions = lines.map((c, i) => {
        const at = c.at ?? (LEAD_MS + 150 + ((s.durationMs - LEAD_MS - 700) * i) / lines.length);
        const next = lines[i + 1]?.at ?? s.durationMs;
        return {
          at: Math.round(at),
          until: Math.round(Math.max(at + 400, next)),
          text: c.text,
        };
      });
      captionsByScene[s.id] = s.captions;
    }
  }
  await mkdir(join(here, "assets", "voice"), { recursive: true });
  await writeFile(join(here, "assets", "voice", "captions.json"), JSON.stringify(captionsByScene, null, 2), "utf8");
  await writeFile(join(here, "out", "blackbox-journey.srt"), buildSrt(spec), "utf8");

  const { server, port } = await serveStage();
  const browser = await launch();
  const page = await browser.newPage();
  page.on("pageerror", (e) => console.error("stage error:", e.message));
  page.on("console", (m) => { if (m.type() === "error") console.error("stage console:", m.text()); });
  await page.goto(`http://127.0.0.1:${port}/stage.html`, { waitUntil: "load", timeout: 60000 });
  await page.evaluate(() => window.__setup());
  await page.evaluate((scenes) => {
    // scene lengths are decided by the narration in render.mjs; mirror them on the stage
    window.__scrollToScene = (id) => id;
  }, spec.scenes);

  const sceneData = spec.scenes.map((s) => ({ id: s.id, chip: s.chip, dur: s.durationMs, design: s.designMs ?? s.durationMs, mood: s.mood }));
  await page.evaluate((data) => window.__applySceneData(data), sceneData);

  if (args.still) {
    const ms = args.ms ?? 0;
    await page.evaluate((m) => window.__seek(m), ms);
    await page.screenshot({ path: args.out, type: "jpeg", quality: 92 });
    console.log("still →", args.out, "at", ms, "ms");
    await browser.close();
    server.close();
    return;
  }

  const frames = Math.min(Math.round((total / 1000) * args.fps), args.limit ?? Number.POSITIVE_INFINITY);
  const ff = spawn(FFMPEG, [
    "-hide_banner", "-loglevel", "error", "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", String(args.fps),
    "-i", "-", "-c:v", "libx264", "-preset", args.preset, "-crf", String(args.crf), "-pix_fmt", "yuv420p",
    "-profile:v", "high", "-level", "5.1", "-r", String(args.fps), "-g", String(args.fps * 2),
    "-movflags", "+faststart", "-y", args.segment,
  ], { stdio: ["pipe", "inherit", "inherit"] });
  ff.stdin.on("error", () => {});

  console.log(`rendering ${frames} frames at ${args.width}x${args.height} (${args.fps} fps) → ${args.out}`);
  const started = Date.now();
  for (let frame = 0; frame < frames; frame += 1) {
    const ms = args.from + (frame * 1000) / args.fps;
    await page.evaluate((m) => window.__seek(m), ms);
    const buf = await page.screenshot({ type: "jpeg", quality: 93 });
    if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once("drain", r));
    if (frame > 0 && frame % 150 === 0) {
      const rate = frame / ((Date.now() - started) / 1000);
      process.stdout.write(`  ${frame}/${frames} · ${rate.toFixed(1)} fps · ${Math.round((frame / frames) * 100)}%\n`);
    }
  }
  ff.stdin.end();
  const code = await new Promise((r) => ff.on("close", r));
  if (code !== 0) throw new Error(`ffmpeg exited ${code}`);
  const rendered = args.segment;
  console.log(`picture done in ${((Date.now() - started) / 1000).toFixed(0)} s`);

  // A probe is a slice of the timeline, not the film: it gets the picture only, and says so.
  const sliced = args.from > 0 || args.limit !== null;
  if (!args.audio || sliced) {
    const { rename } = await import("node:fs/promises");
    await rename(rendered, args.out);
    console.log(`silent → ${args.out}${sliced ? " (slice: no audio, not the film)" : ""}`);
    await browser.close();
    server.close();
    return;
  }

  // Mix: each narration clip delayed to its scene's measured start, plus the film's SFX cues.
  const sfx = {
    cut: join(here, "..", "studio", "sfx", "cut.wav"),
    pulse: join(here, "..", "studio", "sfx", "pulse.wav"),
    rise: join(here, "..", "studio", "sfx", "rise.wav"),
    stamp: join(here, "..", "studio", "sfx", "stamp.wav"),
  };
  const inputs = ["-i", rendered];
  const filters = [];
  const mixLabels = [];
  let start = 0;
  spec.scenes.forEach((s, i) => {
    inputs.push("-i", s.audio);
    const delay = Math.round(start + LEAD_MS);
    filters.push(`[${i + 1}:a]adelay=${delay}|${delay},volume=1.0[a${i}]`);
    mixLabels.push(`[a${i}]`);
    start += s.durationMs;
  });
  // cues: a cut on each scene boundary, a rise at the open and close, a pulse under the diagnosis beats
  const cues = [];
  let acc = 0;
  spec.scenes.forEach((s, i) => {
    if (i > 0) cues.push({ sound: "cut", atMs: acc, gain: 0.16 });
    acc += s.durationMs;
  });
  cues.push({ sound: "rise", atMs: 100, gain: 0.22 });
  cues.push({ sound: "rise", atMs: total - 3200, gain: 0.18 });
  cues.push({ sound: "stamp", atMs: total - 6400, gain: 0.14 });
  cues.forEach((cue, j) => {
    inputs.push("-i", sfx[cue.sound]);
    filters.push(`[${spec.scenes.length + j + 1}:a]adelay=${Math.round(cue.atMs)}|${Math.round(cue.atMs)},volume=${cue.gain}[s${j}]`);
    mixLabels.push(`[s${j}]`);
  });
  filters.push(`${mixLabels.join("")}amix=inputs=${mixLabels.length}:normalize=0:dropout_transition=0[voice]`);
  filters.push(`[voice]alimiter=limit=0.95[limit]`);
  filters.push(`[limit]apad=whole_dur=${(total / 1000).toFixed(3)},atrim=0:${(total / 1000).toFixed(3)}[aout]`);
  await new Promise((res, rej) => {
    const p = spawn(FFMPEG, ["-hide_banner", "-loglevel", "error", ...inputs, "-filter_complex", filters.join(";"),
      "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
      "-movflags", "+faststart", "-y", args.out], { stdio: "inherit" });
    p.on("close", (c) => (c === 0 ? res() : rej(new Error(`ffmpeg mux exited ${c}`))));
  });
  console.log(`done in ${((Date.now() - started) / 1000).toFixed(0)} s → ${args.out}`);
  console.log(`subtitles → ${join(here, "out", "blackbox-journey.srt")}`);
  await browser.close();
  server.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
