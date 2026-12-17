// The journey film's stage: one pure function of (scene, localMs).
// Everything on screen comes from files in ../assets (real CLI output, real app screenshots, the real release data).
// window.__setup() loads them once; window.__seek(globalMs) draws the frame for that instant.

const SCENES = [
  { id: "cold-open", chip: "01 · THE PROBLEM", dur: 12500, design: 12500, mood: "cold" },
  { id: "download", chip: "02 · GITHUB", dur: 16000, design: 16000, mood: "github" },
  { id: "install", chip: "03 · INSTALL", dur: 17500, design: 17500, mood: "terminal" },
  { id: "point", chip: "04 · YOUR APP", dur: 16500, design: 16500, mood: "terminal" },
  { id: "what", chip: "05 · WHAT IT DOES", dur: 18500, design: 18500, mood: "terminal" },
  { id: "app", chip: "06 · THE APP", dur: 19000, design: 19000, mood: "ui" },
  { id: "new", chip: "07 · WHAT IS NEW", dur: 20000, design: 20000, mood: "grid" },
  { id: "end", chip: "08 · GET IT", dur: 11500, design: 11500, mood: "end" },
];

// Measured from the narration files by tools (see render.mjs --probe-voice); filled in by the renderer when it is known.
let CAPTIONS = null;   // [{at, text}] per scene, absolute ms from the scene start

const A = {};          // assets
const IMG = {};        // decoded images
const $ = (id) => document.getElementById(id);
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const easeOut = (t) => 1 - Math.pow(1 - clamp(t), 3);
const seg = (ms, from, to) => clamp((ms - from) / (to - from));
const pct = (ms, from, to) => ease(seg(ms, from, to));
const fade = (ms, from, to, fadeMs = 350) => Math.min(seg(ms, from, from + fadeMs), 1 - seg(ms, to - fadeMs, to));

async function load() {
  const grab = async (p) => {
    const r = await fetch(p);
    if (!r.ok) throw new Error(`missing asset ${p}: ${r.status}`);
    return r.text();
  };
  A.story = JSON.parse(await grab("../storyboard.json"));
  A.release = JSON.parse(await grab("../assets/gh/release.json"));
  A.repo = JSON.parse(await grab("../assets/gh/repo.json"));
  A.hot = JSON.parse(await grab("../assets/ui/hotspots.json"));
  A.version = await grab("../assets/cli/version.txt");
  A.runOut = await grab("../assets/cli/run.out");
  A.runErr = await grab("../assets/cli/run.err");
  A.ls = await grab("../assets/cli/ls.txt");
  A.verify = await grab("../assets/cli/verify.txt");
  A.diagnose = await grab("../assets/cli/diagnosis.json");
  A.repairPreview = await grab("../assets/cli/repair-preview.txt");
  A.repairApply = await grab("../assets/cli/repair-apply.txt");
  A.repairVerify = await grab("../assets/cli/repair-verify.txt");
  A.status = JSON.parse(await grab("../assets/cli/status.json"));
  A.report = await grab("../assets/cli/report.md");
  const shots = Object.keys(A.hot.shots);
  await Promise.all(shots.map(async (name) => {
    const im = new Image();
    im.src = `../assets/ui/${name}.jpg`;
    await im.decode();
    IMG[name] = im;
  }));
}

// ── background: a slow ember field, different per mood, drawn 2-D (fast at 4K) ────────────────────────────────
const PARTS = Array.from({ length: 110 }, (_, i) => ({
  x: (Math.sin(i * 12.9898) * 43758.5453) % 1,
  y: (Math.sin(i * 78.233) * 12543.123) % 1,
  r: 2 + ((Math.sin(i * 3.17) + 1) * 5),
  s: 0.2 + ((Math.cos(i * 1.7) + 1) * 0.5),
  p: i * 0.37,
}));
const MOODS = {
  cold: { a: "#1a2233", b: "#05060a", glow: "#3a5a8a" },
  github: { a: "#10231a", b: "#05070a", glow: "#2f6b4a" },
  terminal: { a: "#171310", b: "#05060a", glow: "#c8922c" },
  ui: { a: "#191510", b: "#05060a", glow: "#e8c26a" },
  grid: { a: "#141019", b: "#05060a", glow: "#8a6ad0" },
  end: { a: "#1c1608", b: "#05060a", glow: "#e8c26a" },
};
function drawBg(ctx, mood, ms) {
  const W = 3840, H = 2160, m = MOODS[mood] ?? MOODS.terminal;
  const g = ctx.createLinearGradient(0, 0, W, H);
  g.addColorStop(0, m.a); g.addColorStop(0.55, m.b); g.addColorStop(1, "#040508");
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  const t = ms / 1000;
  const cx = W * (0.22 + 0.1 * Math.sin(t * 0.21)), cy = H * (0.3 + 0.12 * Math.cos(t * 0.17));
  const rg = ctx.createRadialGradient(cx, cy, 0, cx, cy, 2300);
  rg.addColorStop(0, m.glow + "44"); rg.addColorStop(0.4, m.glow + "16"); rg.addColorStop(1, "#00000000");
  ctx.fillStyle = rg; ctx.fillRect(0, 0, W, H);
  for (const p of PARTS) {
    const x = (((p.x % 1) + 1) % 1 + 0.01 * Math.sin(t * p.s + p.p)) * W;
    const y = (((p.y % 1) + 1) % 1 - (t * 0.006 * p.s)) % 1 * H;
    const yy = y < 0 ? y + H : y;
    ctx.globalAlpha = 0.10 + 0.25 * (0.5 + 0.5 * Math.sin(t * 1.3 + p.p));
    ctx.fillStyle = m.glow;
    ctx.beginPath(); ctx.arc(x, yy, p.r, 0, 7); ctx.fill();
  }
  ctx.globalAlpha = 1;
  if (mood === "grid" || mood === "github") {
    ctx.strokeStyle = m.glow + "1f"; ctx.lineWidth = 2;
    const off = (ms * 0.02) % 160;
    for (let x = -off; x < W; x += 160) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = -off; y < H; y += 160) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
  }
}

// ── small DOM builders (innerHTML is fine: every asset is this repository's own output) ───────────────────────
function md5ish(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return h; }
function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"); }
function typed(text, progress) {
  const n = Math.floor(text.length * clamp(progress));
  return text.slice(0, n).split("\n").join("\u0000");
}
function buildTerminal(line) { /* replaced below */ }

// ── scene: cold open — the failure, three log windows that do not line up ──────────────────────────────────────
function sceneCold(ms) {
  const root = $("frame");
  if (!A._cold) {
    A._cold = true;
    root.innerHTML = `
      <div id="cold" class="scene">
        <div class="cold-title">When an AI app fails, <span class="g">what happened?</span></div>
        <div class="cold-sub">A request went out. Half an answer came back. Then nothing.</div>
        <div class="logs">
          <div class="log l1"><div class="logbar">app.log</div><pre>INFO  req 7f3a POST /v1/chat/completions 200
INFO  stream closed by peer
WARN  response truncated — retrying? <span class="bad">no retry configured</span>
INFO  process exited</pre></div>
          <div class="log l2"><div class="logbar">proxy.log</div><pre>upstream closed before terminal event
client received 776 B of 1,412 B
no completion id on record</pre></div>
          <div class="log l3"><div class="logbar">sentry / traces</div><pre>Error: connection reset
  at stream.js:214
<span class="bad">no model messages captured</span>
<span class="bad">no request body stored</span></pre></div>
        </div>
        <div class="cold-rail"><i id="coldRail"></i></div>
      </div>`;
    root.querySelector(".cold-title").style.cssText = "position:absolute;left:190px;top:400px;width:3460px;font-size:168px;font-weight:900;letter-spacing:-0.03em;line-height:1.04";
    root.querySelector(".g").style.color = "var(--gold)";
    root.querySelector(".cold-sub").style.cssText = "position:absolute;left:196px;top:790px;font-size:68px;color:#c9c5b8;font-weight:400";
    root.querySelector(".logs").style.cssText = "position:absolute;left:190px;top:1000px;right:190px;display:flex;gap:60px";
    root.querySelectorAll(".log").forEach((el, i) => {
      el.style.cssText = `flex:1;border-radius:26px;background:rgba(12,15,22,.86);border:1px solid rgba(255,255,255,.09);box-shadow:0 50px 120px rgba(0,0,0,.6);overflow:hidden;font-family:Mono`;
      el.querySelector(".logbar").style.cssText = "height:64px;display:flex;align-items:center;padding:0 30px;font-size:26px;color:#8f8b80;border-bottom:1px solid rgba(255,255,255,.07)";
      el.querySelector("pre").style.cssText = "margin:0;padding:30px 34px 40px;font-size:38px;line-height:1.52;color:#cfcbbc;white-space:pre-wrap";
    });
    root.querySelectorAll(".bad").forEach((b) => { b.style.color = "#ff7a6e"; });
    root.querySelector(".cold-rail").style.cssText = "position:absolute;left:190px;right:190px;top:930px;height:8px;border-radius:3px;background:rgba(255,255,255,.08);overflow:hidden";
    root.querySelector("#coldRail").style.cssText = "display:block;height:100%;width:0;background:linear-gradient(90deg,#c8922c,#f6dfa4);box-shadow:0 0 22px rgba(232,194,106,.9)";
  }
  const el = $("cold"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  q(".cold-title").style.opacity = pct(ms, 0, 900);
  q(".cold-title").style.transform = `translateY(${lerp(60, 0, pct(ms, 0, 1100))}px)`;
  q(".cold-sub").style.opacity = pct(ms, 900, 1600);
  [".l1", ".l2", ".l3"].forEach((s, i) => {
    const t = pct(ms, 1400 + i * 420, 2000 + i * 420);
    q(s).style.opacity = t;
    q(s).style.transform = `translateY(${lerp(90, 0, t)}px) scale(${lerp(0.94, 1, t)})`;
    q(s).style.filter = i === 1 ? "none" : `blur(${lerp(3, 0, t)}px)`;
  });
  // the rail draws, then BREAKS at 62 %: the gold line stops short and the gap stays
  const rail = q("#coldRail");
  const w = lerp(0, 0.62, pct(ms, 500, 4200)) * 100;
  rail.style.width = w + "%";
  const glitch = ms > 4300 && ms < 4700 ? (Math.random() * 10) : 0;
  rail.style.transform = `translateX(${glitch}px)`;
  // the three panels get "cut" further apart after the break
  const apart = pct(ms, 4300, 5400);
  q(".logs").style.gap = `${lerp(60, 132, apart)}px`;
  q(".logs").style.transform = `translateY(${lerp(0, 90, apart)}px)`;
  el.style.opacity = 1 - seg(ms, 11800, 12500);
}

// ── scene: download — the real release page, its five assets, the digests ──────────────────────────────────────
function sceneGithub(ms) {
  const root = $("frame");
  if (!A._gh) {
    A._gh = true;
    const rel = A.release;
    const assets = rel.assets.map((a) => `
      <div class="ast">
        <div class="an">${esc(a.name)}</div>
        <div class="as">${a.size < 1024 ? a.size + " B" : a.size < 1048576 ? Math.round(a.size / 1024) + " KiB" : (a.size / 1048576).toFixed(1) + " MiB"}</div>
        <div class="ad">sha256:${esc(a.digest.split(":")[1].slice(0, 16))}…</div>
      </div>`).join("");
    root.innerHTML = `
      <div id="gh" class="scene">
        <div class="gh-title">github.com/avimicrosoft2815-pixel/Blackbox</div>
        <div class="gh-rel">
          <div class="gh-tag">Release <b>v0.1.0</b> · ${esc((rel.published_at || "").slice(0, 10))}</div>
          <div class="gh-h">BlackBox v0.1.0 <span class="pill">Latest</span></div>
          <div class="gh-note">Not on PyPI — the release page <b>is</b> the distribution. Apache-2.0 · pre-alpha.</div>
          <div class="assets">${assets}</div>
        </div>
        <div class="gh-notes" id="ghNotes">
          <div class="gn-bar"><span class="dots"><i></i><i></i><i></i></span>Release notes · v0.1.0</div>
          <div class="gn-body" id="gnBody"></div>
        </div>
      </div>`;
    const css = (sel, s) => root.querySelectorAll(sel).forEach((e) => { e.style.cssText += s + ";"; });
    css(".gh-title", "position:absolute;left:190px;top:250px;font-family:Mono;font-size:46px;color:#e8c26a;letter-spacing:-0.01em");
    css(".gh-rel", "position:absolute;left:190px;top:390px;width:1800px");
    css(".gh-tag", "font-family:Mono;font-size:36px;color:#a8a498;margin-bottom:26px");
    css(".gh-h", "font-size:130px;font-weight:900;letter-spacing:-0.03em;margin-bottom:26px;line-height:1.05");
    css(".gh-note", "font-size:44px;color:#bdb8a8;margin-bottom:46px;line-height:1.4;max-width:1560px");
    css(".assets", "display:grid;grid-template-columns:1fr 1fr;gap:24px");
    css(".ast", "border-radius:22px;background:rgba(14,18,26,.92);border:1px solid rgba(232,194,106,.22);padding:26px 30px");
    css(".an", "font-family:Mono;font-size:33px;color:#fbf6e6;margin-bottom:8px;word-break:break-all");
    css(".as", "font-family:Mono;font-size:25px;color:#e8c26a");
    css(".ad", "font-family:Mono;font-size:23px;color:#8f8c80;margin-top:6px");
    css(".gh-notes", "position:absolute;left:2130px;top:390px;width:1520px;height:1290px;border-radius:30px;overflow:hidden;border:1px solid rgba(255,255,255,.14);box-shadow:0 80px 180px rgba(0,0,0,.75);background:rgba(10,13,18,.94)");
    css(".gn-bar", "height:78px;display:flex;align-items:center;gap:20px;padding:0 30px;font-family:Mono;font-size:30px;color:#96928a;border-bottom:1px solid rgba(255,255,255,.07);background:rgba(14,16,22,.92)");
    css(".gn-body", "padding:34px 42px;font-size:34px;line-height:1.46;color:#cfcbbc;height:calc(100% - 78px);overflow:hidden");
    // the real release body: strip markdown noise and show the opening paragraphs
    const body = String(A.release.body || "")
      .split("\n").filter((l) => l.trim() && !l.startsWith("|") && !l.startsWith("#")).join(" ")
      .replace(/\[([^\]]+)\]\(([^)]+)\)/g, "$1")   // markdown links → their text
      .replace(/`/g, "").replace(/\*\*/g, "").replace(/\s+/g, " ").trim();
    // cut on a word boundary so the panel never ends mid-word
    let excerpt = body.slice(0, 640);
    if (body.length > 640) excerpt = excerpt.slice(0, excerpt.lastIndexOf(" ")) + "…";
    root.querySelector("#gnBody").innerHTML = `<div style="font-size:44px;font-weight:700;color:#fbf6e6;margin-bottom:26px">${esc(A.release.name)}</div>` + esc(excerpt);
  }
  const el = $("gh"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  q(".gh-title").style.opacity = pct(ms, 200, 900);
  q(".gh-rel").style.opacity = pct(ms, 700, 1400);
  root.querySelectorAll(".ast").forEach((a, i) => {
    const t = pct(ms, 1400 + i * 380, 1950 + i * 380);
    a.style.opacity = t;
    a.style.transform = `translateY(${lerp(60, 0, t)}px)`;
    if (i === 0) a.style.borderColor = "rgba(232,194,106,.95)";
  });
  // the release notes panel glides in
  const f = q(".gh-notes");
  const t = pct(ms, 900, 2400);
  f.style.opacity = t;
  f.style.transform = `perspective(2400px) rotateY(${lerp(-16, -4, t)}deg) translateY(${lerp(80, 0, t) - seg(ms, 3000, 14000) * 120}px)`;
  el.style.opacity = 1 - seg(ms, 15300, 15800);
}

// ── scene: install — three terminals ──────────────────────────────────────────────────────────────────────────
function termHtml(id, title, lines) {
  return `<div class="tm" id="${id}"><div class="tmbar"><span class="dots"><i></i><i></i><i></i></span>${title}</div><pre>${lines}</pre></div>`;
}
function sceneInstall(ms) {
  const root = $("frame");
  if (!A._ins) {
    A._ins = true;
    root.innerHTML = `<div id="ins" class="scene">
      <div class="ins-h">Three ways in. Pick the one your machine speaks.</div>
      ${termHtml("tDeb", "debian / ubuntu — the desktop app",
        `<span class="p">$</span> sudo apt install ./blackbox-recorder_0.1.0_amd64.deb\n<span class="ok">✓</span> installs blackbox, a desktop entry and the .bbx file type\n<span class="p">$</span> blackbox desktop\n<span class="ok">→ window opens on your recorded runs</span>`)}
      ${termHtml("tWin", "windows 10/11 x64 — the installer",
        `<span class="p">C:\\&gt;</span> BlackBox-Setup-0.1.0.exe\n<span class="ok">✓</span> installs for the current user only\n<span class="warn">!</span> unsigned: SmartScreen warns; "More info → Run anyway"\n<span class="p">C:\\&gt;</span> blackbox desktop`)}
      ${termHtml("tPip", "any OS — the wheel, no dependencies",
        `<span class="p">$</span> python3 -m venv .venv\n<span class="p">$</span> .venv/bin/pip install <span class="u">blackbox_recorder-0.1.0-py3-none-any.whl</span>\n<span class="p">$</span> .venv/bin/blackbox --version\n<span class="ok">blackbox 0.1.0 (format v2)</span>`)}
      <div class="ins-foot" id="insFoot">Python 3.11+ · standard library only · no account · no server</div>
    </div>`;
    const css = (sel, s) => root.querySelectorAll(sel).forEach((e) => { e.style.cssText += s + ";"; });
    css(".ins-h", "position:absolute;left:190px;top:236px;font-size:92px;font-weight:800;letter-spacing:-0.02em");
    css(".tm", "position:absolute;border-radius:26px;background:rgba(9,11,16,.94);border:1px solid rgba(255,255,255,.1);box-shadow:0 50px 130px rgba(0,0,0,.7);overflow:hidden");
    css(".tmbar", "height:66px;display:flex;align-items:center;gap:18px;padding:0 26px;font-family:Mono;font-size:26px;color:#96928a;border-bottom:1px solid rgba(255,255,255,.07);background:rgba(14,16,22,.9)");
    css(".tm pre", "margin:0;padding:28px 32px 34px;font-family:Mono;font-size:31px;line-height:1.62;color:#e6e1d2;white-space:pre-wrap;min-height:250px");
    css(".p", "color:#e8c26a;font-weight:700"); css(".ok", "color:#7fd6a2"); css(".warn", "color:#f0b35a"); css(".u", "color:#f6dfa4;text-decoration:underline");
    root.querySelector("#tDeb").style.cssText += ";left:190px;top:420px;width:1670px";
    root.querySelector("#tWin").style.cssText += ";left:190px;top:1040px;width:1670px";
    root.querySelector("#tPip").style.cssText += ";left:1940px;top:420px;width:1710px;min-height:0";
    root.querySelector("#insFoot").style.cssText = "position:absolute;left:1940px;top:1400px;width:1710px;font-size:44px;color:#bdb8a8;line-height:1.45";
  }
  const el = $("ins"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  q(".ins-h").style.opacity = pct(ms, 100, 700);
  const reveal = (id, from, to) => {
    const box = q(id);
    const t = pct(ms, from, from + 500);
    box.style.opacity = t;
    box.style.transform = `translateY(${lerp(70, 0, t)}px) rotateX(${lerp(4, 0, t)}deg)`;
    // type-on: clip the pre by width using a mask
    const pre = box.querySelector("pre");
    const p = seg(ms, from + 300, to);
    pre.style.clipPath = `inset(0 ${lerp(100, 0, p)}% 0 0)`;
    pre.style.opacity = p < 0.99 ? 1 : 1;
  };
  reveal("#tDeb", 500, 3600);
  reveal("#tWin", 1100, 4300);
  reveal("#tPip", 3100, 6600);
  q("#insFoot").style.opacity = pct(ms, 6600, 7400);
  q("#tDeb").style.transform = `perspective(1800px) rotateY(${lerp(9, 1, pct(ms, 500, 3600))}deg) translateY(${lerp(70, 0, pct(ms, 500, 1000))}px)`;
  el.style.opacity = 1 - seg(ms, 15300, 15800);
}

// ── scene: point it at your own app ───────────────────────────────────────────────────────────────────────────
function scenePoint(ms) {
  const root = $("frame");
  if (!A._point) {
    A._point = true;
    root.innerHTML = `<div id="pt" class="scene">
      <div class="pt-h">Your app stays yours. <span class="g">One word in front.</span></div>
      <div class="code-row" id="row0">
        <div class="lab old">how you run it now</div>
        <pre class="code before">$ python3 app.py</pre>
      </div>
      <div class="code-row" id="row1">
        <div class="lab ok">how you run it with BlackBox</div>
        <pre class="code after"><span class="bb">blackbox run --</span> python3 app.py</pre>
      </div>
      <div class="pt-flow">
        <div class="node" id="nApp">your app</div>
        <div class="arrow" id="a1"><i></i></div>
        <div class="node gold" id="nProxy">blackbox gateway<br><small>loopback · records the calls</small></div>
        <div class="arrow" id="a2"><i></i></div>
        <div class="node" id="nModel">the model API<br><small>unchanged</small></div>
      </div>
      <div class="pt-note" id="ptNote">loopback only · the gateway reaches only the upstreams in its table · nothing leaves this machine except your own model calls</div>
    </div>`;
    const css = (sel, s) => root.querySelectorAll(sel).forEach((e) => { e.style.cssText += s + ";"; });
    css(".g", "color:var(--gold)");
    css(".pt-h", "position:absolute;left:190px;top:250px;font-size:110px;font-weight:900;letter-spacing:-0.025em");
    css(".code-row", "position:absolute;left:190px;width:3460px");
    css(".lab", "font-family:Mono;font-size:30px;letter-spacing:.08em;text-transform:uppercase;margin-bottom:16px");
    css(".lab.old", "color:#8f8c80"); css(".lab.ok", "color:#7fd6a2");
    css(".code", "margin:0;border-radius:26px;padding:40px 48px;font-family:Mono;font-size:62px;font-weight:500;background:rgba(9,11,16,.92);border:1px solid rgba(255,255,255,.1);box-shadow:0 40px 110px rgba(0,0,0,.6)");
    css(".code.before", "color:#bfbaad"); css(".code.after", "color:#f6f2e4;border-color:rgba(232,194,106,.5)");
    css(".bb", "color:var(--gold);font-weight:700");
    root.querySelector("#row0").style.cssText += ";top:470px";
    root.querySelector("#row1").style.cssText += ";top:760px";
    css(".pt-flow", "position:absolute;left:190px;right:190px;top:1160px;display:flex;align-items:center;gap:40px");
    css(".node", "flex:0 0 auto;min-width:560px;text-align:center;padding:44px 54px;border-radius:28px;font-size:54px;font-weight:700;background:rgba(16,19,27,.94);border:1px solid rgba(255,255,255,.13);line-height:1.25");
    css(".node small", "font-size:30px;font-weight:400;color:#a8a498;font-family:Mono");
    css(".node.gold", "border-color:rgba(232,194,106,.75);color:#f6dfa4;box-shadow:0 0 90px rgba(232,194,106,.22)");
    css(".arrow", "flex:1;height:8px;border-radius:4px;background:rgba(255,255,255,.1);overflow:hidden;position:relative");
    css(".arrow i", "position:absolute;left:0;top:0;bottom:0;width:0;background:linear-gradient(90deg,#c8922c,#f6dfa4);box-shadow:0 0 22px rgba(232,194,106,.9)");
    css(".pt-note", "position:absolute;left:190px;right:190px;top:1600px;font-family:Mono;font-size:32px;color:#8f8c80;text-align:center;line-height:1.5");
  }
  const el = $("pt"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  q(".pt-h").style.opacity = pct(ms, 100, 800);
  q("#row0").style.opacity = pct(ms, 700, 1400);
  const r1 = pct(ms, 2200, 3000);
  q("#row1").style.opacity = r1;
  q("#row1").style.transform = `translateY(${lerp(60, 0, r1)}px)`;
  // the "blackbox run --" prefix stamps onto the command, then the rest of the line is revealed
  const after = q(".code.after");
  const bbT = pct(ms, 2600, 3300);
  after.style.borderColor = ms > 2600 ? `rgba(232,194,106,${0.5 + 0.4 * bbT})` : "rgba(255,255,255,.1)";
  const flowIn = pct(ms, 4800, 5800);
  ["#nApp", "#nProxy", "#nModel"].forEach((s, i) => {
    const t = pct(ms, 4800 + i * 380, 5500 + i * 380);
    q(s).style.opacity = t;
    q(s).style.transform = `translateY(${lerp(70, 0, t)}px) scale(${lerp(0.92, 1, t)})`;
  });
  q("#a1 i").style.width = `${pct(ms, 6000, 7200) * 100}%`;
  q("#a2 i").style.width = `${pct(ms, 7400, 8600) * 100}%`;
  q("#ptNote").style.opacity = pct(ms, 8800, 9600);
  // a small pulse travels the chain to show the call being recorded
  const pulse = seg(ms, 9800, 13000);
  if (pulse > 0 && pulse < 1) {
    q("#nProxy").style.boxShadow = `0 0 ${90 + 60 * Math.abs(Math.sin(ms / 240))}px rgba(232,194,106,${0.18 + 0.25 * Math.sin(ms / 240) ** 2})`;
  } else {
    q("#nProxy").style.boxShadow = "0 0 90px rgba(232,194,106,.22)";
  }
  el.style.opacity = 1 - seg(ms, 16500, 17000);
}

// ── scene: what it does — the real CLI output, line by line ────────────────────────────────────────────────────
function sceneWhat(ms) {
  const root = $("frame");
  if (!A._what) {
    A._what = true;
    const lsRows = A.ls.trim().split("\n");
    const head = lsRows[0];
    const body = lsRows.slice(1).join("\n");
    root.innerHTML = `<div id="wh" class="scene">
      <div class="wh-h">Every model call is on a local tape before the response ends. <span class="g">When the process dies, the run is already on disk.</span></div>
      <div class="tm" id="tmRun">
        <div class="tmbar"><span class="dots"><i></i><i></i><i></i></span>your terminal — the real incident, recorded</div>
        <pre id="preRun"></pre>
      </div>
      <div class="tm" id="tmLs">
        <div class="tmbar"><span class="dots"><i></i><i></i><i></i></span>$ blackbox ls</div>
        <pre>${esc(head + "\n" + body)}</pre>
      </div>
      <div class="tm" id="tmVerify">
        <div class="tmbar"><span class="dots"><i></i><i></i><i></i></span>$ blackbox verify</div>
        <pre>${esc(A.verify.trim())}</pre>
      </div>
    </div>`;
    const css = (sel, s) => root.querySelectorAll(sel).forEach((e) => { e.style.cssText += s + ";"; });
    css(".wh-h", "position:absolute;left:190px;top:220px;width:3460px;font-size:72px;font-weight:800;letter-spacing:-0.02em;line-height:1.2");
    css(".g", "color:var(--gold)");
    css(".tm", "position:absolute;border-radius:26px;background:rgba(9,11,16,.94);border:1px solid rgba(255,255,255,.1);box-shadow:0 50px 130px rgba(0,0,0,.7);overflow:hidden");
    css(".tmbar", "height:62px;display:flex;align-items:center;gap:18px;padding:0 26px;font-family:Mono;font-size:25px;color:#96928a;border-bottom:1px solid rgba(255,255,255,.07);background:rgba(14,16,22,.9)");
    css(".tm pre", "margin:0;padding:26px 32px 32px;font-family:Mono;font-size:30px;line-height:1.56;color:#e6e1d2;white-space:pre-wrap");
    root.querySelector("#tmRun").style.cssText += ";left:190px;top:470px;width:1700px";
    root.querySelector("#tmRun pre").style.cssText += ";font-size:28px;min-height:430px";
    root.querySelector("#tmLs").style.cssText += ";left:1950px;top:470px;width:1700px";
    root.querySelector("#tmLs pre").style.cssText += ";font-size:28px";
    root.querySelector("#tmVerify").style.cssText += ";left:190px;top:1020px;width:3460px";
    root.querySelector("#tmVerify pre").style.cssText += ";font-size:26px;line-height:1.5;color:#d7d2c2";
  }
  const el = $("wh"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  q(".wh-h").style.opacity = pct(ms, 100, 800);
  // run terminal: the app line, then the recorder's own line, typed
  const lines = [
    "order-desk: asking for ord_demo_4412",
    "order-desk: failed while reading the response: upstream closed the stream before [DONE]",
    "blackbox: run r_33a2570d92e3e32c · exit 3 · proxy http://127.0.0.1:41209 (5 vars exported)",
    "blackbox: recovered r_33a2570d92e3e32c → c_725da99a4c39a419.bbx (recovered, root d37da690c28f) and 1 more tape",
  ];
  // prefer the real captured line for the third/fourth: read it from run.err
  const errLines = A.runErr.trim().split("\n").filter((l) => l.startsWith("blackbox: run"));
  if (errLines[0]) {
    lines[2] = errLines[0].split(" · recovered")[0];
    lines[3] = "blackbox: recovered " + (errLines[0].split("recovered ")[1] || "");
  }
  let out = "";
  const t0 = 600;
  lines.forEach((line, i) => {
    const at = t0 + i * 1500;
    const p = seg(ms, at, at + 950);
    if (p > 0) out += line.slice(0, Math.floor(line.length * p)) + (p < 1 ? "▌" : "") + "\n";
  });
  q("#preRun").textContent = out;
  const lsIn = pct(ms, 3600, 4300);
  q("#tmLs").style.opacity = lsIn; q("#tmLs").style.transform = `translateX(${lerp(80, 0, lsIn)}px)`;
  const vIn = pct(ms, 7600, 8300);
  q("#tmVerify").style.opacity = vIn; q("#tmVerify").style.transform = `translateY(${lerp(80, 0, vIn)}px)`;
  el.style.opacity = 1 - seg(ms, 17900, 18500);
}

// ── scene: the app — real screenshots of the real BlackBox app, clicked through with a cursor ───────────────────
// Beats are in design-time and line up with the four narration lines of this scene:
//   "Open the app and click the run that failed…"  482 → 5557   (onboarding → library → run)
//   "Check the capsule yourself."                  5557 → 7333  (verify)
//   "Read the diagnosis: what is observed…"        7333 → 13170 (diagnose → repair form)
//   "Then review the proposed fix, approve it…"   13170 → 19000 (diff → the gate)
// A click is recorded on the page you are ON, and its target is the shot that follows it: shot N's `clicked`
// in hotspots.json is the click that left shot N-1, so the cursor uses the NEXT beat's hotspot.
const APP_BEATS = [
  { shot: "08-onboarding", from: 200, to: 1150, zoom: [1.0, 1.03], focus: [0.5, 0.42] },
  { shot: "01-library", from: 1150, to: 2600, zoom: [1.0, 1.05], focus: [0.5, 0.6] },
  { shot: "02-run", from: 2600, to: 5450, zoom: [1.02, 1.1], focus: [0.46, 0.42] },
  { shot: "03-verify", from: 5450, to: 7280, zoom: [1.0, 1.07], focus: [0.42, 0.3] },
  { shot: "04-diagnose", from: 7280, to: 11800, zoom: [1.03, 1.13], focus: [0.48, 0.36] },
  { shot: "05-repair-empty", from: 11800, to: 13100, zoom: [1.0, 1.06], focus: [0.42, 0.45] },
  { shot: "06-repair-top", from: 13100, to: 15500, zoom: [1.0, 1.12], focus: [0.45, 0.55] },
  { shot: "07-repair-gate", from: 15500, to: 19000, zoom: [1.06, 1.2], focus: [0.42, 0.62] },
];

function appShotCanvas(canvas, name, zoom, focus, pan) {
  const img = IMG[name];
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  // draw the browser window chrome: rounded dark frame
  const padX = W * 0.045, padTop = H * 0.135, padBottom = H * 0.21;
  const winW = W - padX * 2, winH = H - padTop - padBottom;
  ctx.save();
  ctx.shadowColor = "rgba(0,0,0,.75)"; ctx.shadowBlur = 120; ctx.shadowOffsetY = 50;
  ctx.fillStyle = "#0b0d13";
  roundRect(ctx, padX, padTop, winW, winH, 34); ctx.fill();
  ctx.restore();
  // chrome bar
  ctx.fillStyle = "#0d0f16";
  roundRectTop(ctx, padX, padTop, winW, 78, 34); ctx.fill();
  ["#ff5f57", "#febc2e", "#28c840"].forEach((c, i) => {
    ctx.beginPath(); ctx.arc(padX + 62 + i * 46, padTop + 39, 15, 0, 7); ctx.fillStyle = c; ctx.fill();
  });
  // url pill
  const urlText = name === "08-onboarding" ? "http://127.0.0.1:8790/<token>/onboarding" : "http://127.0.0.1:8790/<token>/";
  ctx.fillStyle = "rgba(255,255,255,.06)";
  roundRect(ctx, padX + 220, padTop + 14, winW - 440, 50, 25); ctx.fill();
  ctx.fillStyle = "#9a978c"; ctx.font = "500 26px Mono"; ctx.textBaseline = "middle";
  ctx.fillText("BlackBox — recorded runs", padX + 220 + (winW - 440) / 2, padTop + 40);
  // clip the screenshot below the chrome
  ctx.save();
  roundRect(ctx, padX, padTop + 78, winW, winH - 78, 0);
  ctx.clip();
  if (img) {
    const s = Math.max(winW / img.width, (winH - 78) / img.height) * zoom;
    const dw = img.width * s, dh = img.height * s;
    const fx = clamp(focus[0] + (pan?.x ?? 0), 0, 1), fy = clamp(focus[1] + (pan?.y ?? 0), 0, 1);
    const dx = padX - (dw - winW) * fx;
    const dy = padTop + 78 - Math.max(0, dh - (winH - 78)) * fy;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, dx, dy, dw, dh);
    // remember transform so the cursor can be placed over the clicked element
    appShotCanvas._map = { dx, dy, s, padX, padTop: padTop + 78, winW, winH: winH - 78, fx, fy, dw, dh, imgW: img.width, imgH: img.height };
  }
  ctx.restore();
  // window border
  ctx.strokeStyle = "rgba(232,194,106,.28)"; ctx.lineWidth = 3;
  roundRect(ctx, padX, padTop, winW, winH, 34); ctx.stroke();
  // subtle top sheen
  const g = ctx.createLinearGradient(padX, padTop, padX, padTop + 260);
  g.addColorStop(0, "rgba(255,255,255,.06)"); g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g; roundRectTop(ctx, padX, padTop, winW, 260, 34); ctx.fill();
}
function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
function roundRectTop(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.lineTo(x + w, y + h); ctx.lineTo(x, y + h);
  ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
function drawCursor(ctx, x, y, press, alpha = 1, label = "") {
  ctx.save();
  ctx.globalAlpha = alpha;
  // soft glow ring when pressed
  if (press > 0) {
    ctx.beginPath(); ctx.arc(x, y, 30 + press * 70, 0, 7);
    ctx.strokeStyle = `rgba(246,223,164,${0.9 * (1 - press)})`; ctx.lineWidth = 8; ctx.stroke();
    ctx.beginPath(); ctx.arc(x, y, 26 + press * 44, 0, 7);
    ctx.fillStyle = `rgba(246,223,164,${0.28 * (1 - press)})`; ctx.fill();
  }
  ctx.shadowColor = "rgba(0,0,0,.65)"; ctx.shadowBlur = 24; ctx.shadowOffsetY = 8;
  const px = Math.max(0, 1 - press * 0.18);
  ctx.translate(x, y); ctx.scale(px, px);
  ctx.beginPath();
  ctx.moveTo(0, 0); ctx.lineTo(0, 74); ctx.lineTo(20, 57); ctx.lineTo(34, 88); ctx.lineTo(50, 81); ctx.lineTo(36, 51); ctx.lineTo(60, 48);
  ctx.closePath();
  ctx.fillStyle = "#fbf7ec"; ctx.fill();
  ctx.shadowBlur = 0; ctx.lineWidth = 4; ctx.strokeStyle = "#111318"; ctx.stroke();
  ctx.restore();
  if (label && press > 0.02) {
    ctx.save();
    ctx.font = "600 30px Inter"; ctx.textBaseline = "middle";
    const w = ctx.measureText(label).width + 44;
    ctx.fillStyle = `rgba(246,223,164,${0.94 * (1 - press * 0.4)})`;
    roundRect(ctx, x + 44, y + 92, w, 56, 28); ctx.fill();
    ctx.fillStyle = "#15130d"; ctx.fillText(label, x + 66, y + 121);
    ctx.restore();
  }
}

function sceneApp(canvas, ms) {
  const root = $("frame");
  if (!A._app) {
    A._app = true;
    root.innerHTML = `<div id="ap" class="scene"></div>`;
    root.querySelector("#ap").style.cssText = "position:absolute;inset:0";
  }
  $("ap").classList.add("on");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const beat = APP_BEATS.find((b) => ms >= b.from && ms < b.to) ?? APP_BEATS[APP_BEATS.length - 1];
  const local = ms - beat.from, dur = beat.to - beat.from, p = local / dur;
  const prev = APP_BEATS[APP_BEATS.indexOf(beat) - 1];
  // crossfade from previous shot over 420 ms (screenshot swap) with a slight push
  ctx.save();
  if (prev && local < 420) {
    const t = ease(local / 420);
    ctx.globalAlpha = 1 - t;
    appShotCanvas(canvas, prev.shot, prev.zoom[1], prev.focus, null);
    ctx.globalAlpha = t;
  }
  const zoom = lerp(beat.zoom[0], beat.zoom[1], ease(p));
  const panY = prev && local < 2000 ? 0 : 0;
  const pan = beat.scrollTo ? {
    // a page scroll: slide the focus downward across the beat
    y: 0,
  } : null;
  ctx.save();
  const drift = lerp(-14, 10, ease(p));
  ctx.translate(canvas.width / 2, canvas.height / 2 + drift);
  ctx.scale(1 + 0.012 * ease(p), 1 + 0.012 * ease(p));
  ctx.translate(-canvas.width / 2, -canvas.height / 2);
  appShotCanvas(canvas, beat.shot, zoom, beat.focus, pan);
  ctx.restore();
  ctx.restore();

  // cursor choreography over the real click position recorded by the capture script
  const bi = APP_BEATS.indexOf(beat);
  const nextShot = APP_BEATS[bi + 1]?.shot;
  const hot = nextShot ? A.hot.shots[nextShot]?.clicked : null;
  const m = appShotCanvas._map;
  if (hot && m) {
    const imgX = hot.x * (m.imgW), imgY = hot.y * (m.imgH);
    const s = m.s, dw = m.imgW * s, dh = m.imgH * s;
    const sx = m.padX - Math.max(0, dw - m.winW) * m.fx + imgX * s;
    const sy = m.padTop - Math.max(0, dh - m.winH) * m.fy + imgY * s;
    const arrive = beat.to - 420;
    const start = arrive - 1150;
    const approach = ease(seg(ms, start, arrive - 200));
    const cx = lerp(canvas.width * 0.6, sx, approach), cy = lerp(canvas.height * 0.78, sy, approach);
    const press = ms >= arrive - 220 && ms < arrive + 360 ? (ms - (arrive - 220)) / 580 : 0;
    const alpha = clamp((ms - (start - 400)) / 400) * (1 - seg(ms, beat.to - 90, beat.to));
    if (ms > start - 500) drawCursor(ctx, cx, cy, press, alpha);
  }
  // fade the whole window to the dark stage on the scene's last beat
  const out = seg(ms, 18650, 19000);
  if (out > 0) { ctx.fillStyle = `rgba(8,9,12,${out})`; ctx.fillRect(0, 0, canvas.width, canvas.height); }
}

// ── scene: what is new — a grid of six cards, each a fact with its proof ────────────────────────────────────────
const NEW_CARDS = [
  ["A local record", "Every model call on a tape on your machine. Loopback only; no account; no server."],
  ["It survives the process dying", "The tape is written as the call happens, so a killed process leaves a run on disk to recover."],
  ["Capsules that verify", "`blackbox verify` recomputes the integrity index from the bytes and prints what it cannot recompute."],
  ["A diagnosis with limits", "Findings cite frames, list the rivals they have not ruled out, and say what cannot be known."],
  ["Repair behind a gate", "A diff, its risks, a token bound to the tree. Nothing is applied without a person's approval."],
  ["One endpoint for ChatGPT", "`blackbox mcp` exposes the capsules as read-only MCP tools, with upload as the one writer."],
];
function sceneNew(ms) {
  const root = $("frame");
  if (!A._new) {
    A._new = true;
    const code = (t) => t.replace(/`([^`]+)`/g, '<code style="font-family:Mono;font-size:.88em;color:#f6dfa4">$1</code>');
    root.innerHTML = `<div id="nw" class="scene">
      <div class="nw-h">Not another dashboard. <span class="g">A flight recorder you own.</span></div>
      <div class="nw-grid">${NEW_CARDS.map(([h, b], i) => `<div class="nc"><div class="nci">0${i + 1}</div><div class="nch">${h}</div><div class="ncb">${code(b)}</div></div>`).join("")}</div>
      <div class="nw-foot">pre-alpha · one person, one sandbox · the limits are written down in docs/limitations.md</div>
    </div>`;
    const css = (sel, s) => root.querySelectorAll(sel).forEach((e) => { e.style.cssText += s + ";"; });
    css(".nw-h", "position:absolute;left:190px;top:236px;font-size:96px;font-weight:900;letter-spacing:-0.025em");
    css(".g", "color:var(--gold)");
    css(".nw-grid", "position:absolute;left:190px;right:190px;top:470px;display:grid;grid-template-columns:1fr 1fr 1fr;gap:44px");
    css(".nc", "border-radius:30px;padding:44px 46px 48px;min-height:470px;background:linear-gradient(160deg,rgba(24,28,38,.94),rgba(13,15,21,.96));border:1px solid rgba(255,255,255,.09);box-shadow:0 50px 130px rgba(0,0,0,.6)");
    css(".nci", "font-family:Mono;font-size:30px;color:var(--gold);margin-bottom:26px");
    css(".nch", "font-size:60px;font-weight:800;letter-spacing:-0.02em;line-height:1.12;margin-bottom:24px");
    css(".ncb", "font-size:38px;line-height:1.42;color:#c9c5b8");
    css(".nw-foot", "position:absolute;left:190px;right:190px;top:1740px;font-family:Mono;font-size:30px;color:#8f8c80;text-align:center");
  }
  const el = $("nw"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  q(".nw-h").style.opacity = pct(ms, 100, 800);
  root.querySelectorAll(".nc").forEach((c, i) => {
    const at = 500 + i * 520;
    const t = pct(ms, at, at + 700);
    c.style.opacity = t;
    c.style.transform = `translateY(${lerp(90, 0, t)}px) rotateX(${lerp(8, 0, t)}deg)`;
    c.style.borderColor = `rgba(232,194,106,${0.14 + 0.5 * pct(ms, at + 300, at + 1500) * (1 - pct(ms, at + 1500, at + 2600))})`;
  });
  q(".nw-foot").style.opacity = pct(ms, 4200, 5200);
  el.style.opacity = 1 - seg(ms, 19400, 20000);
}

// ── scene: end ────────────────────────────────────────────────────────────────────────────────────────────────
function sceneEnd(ms) {
  const root = $("frame");
  if (!A._end) {
    A._end = true;
    root.innerHTML = `<div id="en" class="scene">
      <div class="en-mark"></div>
      <div class="en-h">BLACKBOX</div>
      <div class="en-t">A local-first flight recorder for programs that call a model.</div>
      <div class="en-u">github.com/avimicrosoft2815-pixel/Blackbox/releases/tag/v0.1.0</div>
      <div class="en-f">Apache-2.0 · pre-alpha · Python 3.11+ · no account · no server</div>
    </div>`;
    const css = (sel, s) => root.querySelectorAll(sel).forEach((e) => { e.style.cssText += s + ";"; });
    css(".en-mark", "position:absolute;left:50%;top:520px;width:120px;height:120px;margin-left:-60px;border-radius:28px;background:linear-gradient(140deg,#f6dfa4,#c8922c);box-shadow:0 0 160px rgba(232,194,106,.75)");
    css(".en-h", "position:absolute;left:0;right:0;top:700px;text-align:center;font-size:190px;font-weight:900;letter-spacing:.2em;padding-left:.2em");
    css(".en-t", "position:absolute;left:0;right:0;top:980px;text-align:center;font-size:58px;color:#d8d3c4");
    css(".en-u", "position:absolute;left:0;right:0;top:1200px;text-align:center;font-family:Mono;font-size:46px;color:var(--gold)");
    css(".en-f", "position:absolute;left:0;right:0;top:1310px;text-align:center;font-family:Mono;font-size:30px;color:#8f8c80");
  }
  const el = $("en"); el.classList.add("on");
  const q = (s) => root.querySelector(s);
  const t = pct(ms, 100, 900);
  q(".en-mark").style.transform = `scale(${lerp(0.4, 1, t)}) rotate(${lerp(-30, 0, t)}deg)`;
  q(".en-mark").style.opacity = t;
  q(".en-h").style.opacity = pct(ms, 350, 1100);
  q(".en-h").style.letterSpacing = `${lerp(0.42, 0.2, pct(ms, 350, 1600))}em`;
  q(".en-t").style.opacity = pct(ms, 1000, 1700);
  q(".en-u").style.opacity = pct(ms, 1700, 2400);
  q(".en-f").style.opacity = pct(ms, 2400, 3100);
}

// ── the driver ────────────────────────────────────────────────────────────────────────────────────────────────
let CAPTION_TIMES = null;
const CHROME = () => ({ hud: document.querySelector(".hud"), cap: $("caption"), label: $("frameLabel"), bar: $("progressBar") });

function fmtCaptionText(text) {
  return text.replace(/`([^`]+)`/g, "<code style=\"font-family:Mono;font-size:.9em;color:#f6dfa4\">$1</code>");
}

function seek(globalMs) {
  const total = SCENES.reduce((a, s) => a + s.dur, 0);
  let t = clamp(globalMs, 0, total - 1), idx = 0;
  for (let i = 0; i < SCENES.length; i++) { if (t >= SCENES[i].dur) { t -= SCENES[i].dur; idx = i + 1; } else break; }
  if (idx >= SCENES.length) { idx = SCENES.length - 1; t = SCENES[idx].dur - 1; }
  const scene = SCENES[idx];
  // scene visibility
  document.querySelectorAll(".scene").forEach((e) => e.classList.remove("on"));
  // background
  const bg = $("bg");
  drawBg(bg.getContext("2d"), scene.mood, globalMs);
  const frame = $("frame");
  frame.style.opacity = 1;
  // Paint in design-time: if narration makes the scene longer than designed, every beat stretches with it.
  const paint = Math.round(t * (scene.design / scene.dur));
  switch (scene.id) {
    case "cold-open": sceneCold(paint); break;
    case "download": sceneGithub(paint); break;
    case "install": sceneInstall(paint); break;
    case "point": scenePoint(paint); break;
    case "what": sceneWhat(paint); break;
    case "app": sceneApp(bg, paint); break;
    case "new": sceneNew(paint); break;
    case "end": sceneEnd(paint); break;
  }
  // the app scene draws on the background canvas, so clear the rest there
  if (scene.id !== "app") {
    // nothing: the scene elements draw over the canvas
  }
  const c = CHROME();
  $("chip").textContent = scene.chip;
  // captions: from the timing table the renderer supplies (measured from the narration files)
  const caps = CAPTION_TIMES?.[scene.id] ?? [];
  let active = null;
  for (const cap of caps) { if (paint >= cap.at) active = cap; }
  if (active && paint < active.until) {
    if (c.cap.dataset.k !== String(active.text)) {
      c.cap.innerHTML = fmtCaptionText(active.text);
      c.cap.dataset.k = String(active.text);
    }
    const fin = clamp((paint - active.at) / 260), fout = clamp((active.until - paint) / 220);
    c.cap.style.opacity = Math.min(fin, fout);
    c.cap.style.transform = `translateY(${lerp(14, 0, ease(fin))}px)`;
  } else {
    c.cap.style.opacity = 0;
  }
  // label (illustrative / recorded disclosure) for scenes that carry one
  const story = A.story.scenes[idx];
  const lab = story?.label ?? "";
  if (lab && t > 350) {
    c.label.textContent = "● " + lab;
    c.label.style.opacity = 0.95 * clamp((t - 350) / 500) * clamp((scene.dur - t) / 500);
  } else {
    c.label.style.opacity = 0;
  }
  // scene 7's cards animate in over ~7 s; the last narration line arrives after they are all up
  if (scene.id === "new") {
    const cardsAt = 500 + 5 * 520 + 700; // when the last card has landed
  }
  c.bar.style.width = `${(globalMs / total) * 100}%`;

  // grain: the same noise for the same millisecond on every render (cheap, 480x270 upscaled by CSS)
  const gr = $("grain").getContext("2d");
  const seed = Math.floor(globalMs / 1000) % 7;
  gr.fillStyle = "#000"; gr.fillRect(0, 0, 480, 270);
  const im = gr.createImageData(480, 270);
  for (let i = 0; i < im.data.length; i += 4) {
    const v = (Math.sin(i * 12.9898 + seed * 78.233) * 43758.5453) % 255;
    im.data[i] = im.data[i + 1] = im.data[i + 2] = Math.abs(v); im.data[i + 3] = 255;
  }
  gr.putImageData(im, 0, 0);
}


window.__applySceneData = (data) => {
  data.forEach((d, i) => { if (SCENES[i]) { SCENES[i].dur = d.dur; SCENES[i].design = d.design ?? d.dur; SCENES[i].chip = d.chip; SCENES[i].mood = d.mood; } });
};

window.__setup = async () => {
  await load();
  // ask the renderer for the caption timings it measured from the narration files
  try {
    const r = await fetch("../assets/voice/captions.json");
    if (r.ok) CAPTION_TIMES = await r.json();
  } catch { CAPTION_TIMES = null; }
  if (!CAPTION_TIMES) {
    // fallback: one caption per third of the scene, from the storyboard's line
    CAPTION_TIMES = {};
    for (const s of A.story.scenes) {
      const parts = (s.caption || "").split(/(?<=\.)\s+/).filter(Boolean);
      CAPTION_TIMES[s.id] = parts.map((text, i) => ({ at: 300 + i * (s.durationMs - 800) / parts.length, until: 300 + (i + 1) * (s.durationMs - 400) / parts.length, text }));
    }
  }
  window.__ready = true;
  return true;
};
window.__seek = seek;
window.__totalMs = () => SCENES.reduce((a, s) => a + s.dur, 0);
window.__scenes = SCENES;
