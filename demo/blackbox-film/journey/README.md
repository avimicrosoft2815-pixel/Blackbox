# The user-journey film

A 2 min 14 s, 3840 × 2160 film following one person from the GitHub release page to a repaired bug:
download → install → point BlackBox at your own app → what it records → what is new.

It is a separate film from the 55-second incident film in `../` and shares nothing with it but the repository.

| | |
|---|---|
| **Picture (4K)** | `export/blackbox-journey-4k.mp4` — 3840 × 2160, 2 min 13.7 s, H.264 High 5.1, 30 fps, 100 MB (not committed: too large for git; re-render with the command below) |
| **Picture (1080p)** | `export/blackbox-journey-1080p.mp4` — the same film downscaled, 36 MB, committed |
| **Subtitles** | `export/blackbox-journey.srt` — written from the same caption timings burned into the picture |
| **Narration** | `assets/voice/vo-01..08.mp3` — one generated clip per scene, English |
| **Storyboard** | `storyboard.json` — scenes, chips, labels, caption lines (`blackbox.journey-storyboard/1`) |
| **Tests** | `node --test journey/test_journey.mjs` (also run by `npm test` in `../`) |

## What is on screen, and where each piece comes from

| Scene | Picture | Source |
|---|---|---|
| 01 · The problem | An illustrative split of three logs that disagree | drawn at runtime; labelled *Illustrative scenario* |
| 02 · GitHub | The real release page's title, date and five assets | `assets/gh/release.json`, fetched with `gh api` on 2026-12-17 |
| 03 · Install | The three install paths and their commands | the commands the release page and README give |
| 04 · Your app | `python3 app.py` → `blackbox run -- python3 app.py`, and the loopback gateway | the real `blackbox run` invocation |
| 05 · What it does | The recorded incident's terminal output, `blackbox ls` and `blackbox verify` | `assets/cli/*.txt` — verbatim output of the run in `session/run_session.py` |
| 06 · The app | The real BlackBox desktop UI, driven with real clicks: library → run → verify → diagnosis → repair review → the approval gate | `assets/ui/*.jpg` + `hotspots.json`, captured by `session/run_session.py` in a headless browser |
| 07 · What is new | Six cards, each a fact with its proof | `docs/STATUS.md`, `docs/limitations.md`, the CLI |
| 08 · Get it | `github.com/avimicrosoft2815-pixel/Blackbox/releases/tag/v0.1.0` | the live release |

Every scene that is a drawing rather than a recording says so in the pill under the picture
(`storyboard.json` → `scenes[].label`).

## What it does not show (and says so)

- The desktop window was never opened on a real desktop: the UI in scene 06 is the real offline app served on
  loopback and photographed in headless Chromium. The launch note is in the release notes panel of scene 02.
- The Windows installer is unsigned; scene 03 says SmartScreen will warn.
- macOS is experimental; the film does not claim it works.
- BlackBox is not on PyPI. The release page is the distribution.
- The `.deb` is named `blackbox-recorder` because Debian already has a package named `blackbox`.

## Re-rendering

The pieces are all on disk, so a re-render needs no network:

```bash
cd demo/blackbox-film/journey
node --test test_journey.mjs                 # storyboard, narration lengths, assets, CLI text, no banned words

CHROMIUM=/path/to/chromium CHROMIUM_LIBS=/path/to/nss-libs FFMPEG=/path/to/ffmpeg \
  node render.mjs --label 4k                 # the full film (~35–45 min on 2 cores: 4011 frames, ~0.7 s each)
node render.mjs --still --ms 88000 --out out/still.jpg     # one 4K frame, for checking a scene

# the 1080p copy is a downscale of the 4K master, not a separate render (the stage is laid out at 4K only)
ffmpeg -i out/blackbox-journey-4k.mp4 -vf "scale=1920:1080:flags=lanczos" \
  -c:v libx264 -preset veryfast -crf 20 -profile:v high -level 4.1 -pix_fmt yuv420p \
  -c:a copy -movflags +faststart export/blackbox-journey-1080p.mp4
```

`render.mjs` serves `stage.html` on a loopback port (so `fetch()` of the real assets works as in a browser), steps
`window.__seek(ms)` for every frame, and pipes the JPEG screenshots into ffmpeg (`libx264`, `-preset veryfast`,
`-crf 21`, `-profile:v high -level 5.1`). The film grain re-seeds once a second, not every frame: at 1 Hz the
picture is indistinguishable from per-frame grain at 4K, and the 4K master is ~5× smaller (100 MB instead of ~450 MB). The narration is mixed in afterwards: each clip is delayed to its scene's
measured start (`assets/voice/vo-0N.mp3` length + 500 ms lead + 700 ms tail — never a hand-typed number), with the
film's own cue sounds from `../studio/sfx/` and a limiter on the sum.

Scene lengths are decided by the narration, not typed in: `render.mjs` measures each clip with ffmpeg and stretches
the scene's *design* timeline to fit, then writes the caption table to `assets/voice/captions.json` and the SRT to
`out/blackbox-journey.srt`. The stage draws at design-time, so a stretched scene plays every beat slower, and a
caption that lands on a beat still lands on the same beat.

The renderer needs a Chromium binary + its shared libraries and an ffmpeg binary. None is vendored here; set
`CHROMIUM`, `CHROMIUM_LIBS` and `FFMPEG`, or put them at the defaults the header of `render.mjs` names. `puppeteer-core`
is the only npm dependency.

## Re-capturing the real material

`session/run_session.py` is the script that produced everything in `assets/`: it creates a virtual environment,
installs the released wheel, starts the mock provider and the demo app under `blackbox run`, runs
`ls`/`verify`/`diagnose`/`repair preview`/`repair apply --approve`/`repair verify`, then starts
`blackbox desktop --no-window` and drives the real pages with real Puppeteer clicks, saving the eight shots and the
click positions in `hotspots.json`.

```bash
python3 session/run_session.py /opt/demo/film      # a scratch directory; needs the wheel and a venv with pytest
```

It takes a directory as its argument and never writes inside this repository. The mock provider it uses is
`../incident/mock_provider.py` — the one that cuts the stream mid-answer, which is the incident the film shows.
