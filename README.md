# RevCAD

**English** | [Русский](README.ru.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/vadimivanenko/revcad)](https://github.com/vadimivanenko/revcad/releases/latest)
[![Tests](https://img.shields.io/badge/tests-256%20passed-brightgreen)](engine/tests)
[![Website](https://img.shields.io/badge/website-vadimivanenko.github.io%2Frevcad-7cc4ff)](https://vadimivanenko.github.io/revcad/)

**AI reverse-engineering CAD for 3D printing on macOS.** Describe a part (or bring a scan, a photo, a technical
drawing) — the AI interviewer asks only what it cannot find itself, looks up standard dimensions from a built-in
reference library (or searches the web), builds a parametric B-rep model with OpenCASCADE and exports
**STEP + STL** ready to print.

The app is a native SwiftUI macOS client; geometry and the AI loop live in a local Python engine
(`build123d` / OpenCASCADE).

![RevCAD demo](docs/demo.gif)

*Demo: «сделай 3д модель кнопки для механической клавиатуры» → Cherry MX keycap → 3D preview → STEP/STL.*

## Features

- **6 parametric templates:** `bracket` (L-bracket), `adapter_plate` (4-hole plate), `bushing` (with optional
  flange), `spacer`, `box` (open-top), `keycap` (mechanical keyboard keycap, Cherry MX compatible: 1u
  18.2×18.2×8 mm, cross slot 4.25×1.3 mm, tapered walls, dished top; N u width ≈ 19.05·N − 0.85 mm).
- **Strict AI ↔ engine contract** (`docs/contract.md`): the LLM answers only with JSON (`LLMResponse → PartSpec`);
  parameter names (`*_mm`, `*_count`), units (mm), ranges and geometric constraints are validated; errors → repair
  loop → deterministic question. **Geometry is computed by OCCT, never by the LLM.**
- **AI finds dimensions itself:** if the user doesn't know a size, the model doesn't interrogate — it looks it
  up: built-in standards reference (ISO 273 clearance holes, DIN 912/974, DIN 934 nuts, heat-set inserts,
  bearings 608…6205, MX keycaps, VESA 75/100, Raspberry Pi, fans, pipes, ISO 261 threads, photo scale references),
  its own knowledge of standards, optional web `research` action (Brave/Tavily key or custom URL), then explicit
  assumptions. Sources go to `assumptions` (“M3 → 3.4 mm (ISO 273)”).
- **LLM backends** (no vendor lock-in): offline interviewer (no network, no keys), DeepSeek / OpenAI-compatible
  API, or any installed CLI agent the user already pays for: `opencode` (verified live), `claude`, `codex`,
  `gemini`, `copilot`, `cursor`, `custom`.
- **iPhone LiDAR scans** (Polycam, Scaniverse, 3D Scanner App, KIRI): STL/OBJ/PLY/GLB/GLTF, auto units,
  OBB dimensions, volume if watertight; USDZ → export OBJ/STL/PLY/GLB.
- **Photo + scale reference** (OpenCV): coins 1₽ 20.5 / 2₽ 23 / 5₽ 25 / 10₽ 22 mm, bank card 85.6 mm, A4 297 mm
  → rough part dimensions (±5–10 %) as interview candidates.
- **Technical drawing → model:** PNG/JPG/HEIC (PDF: first page is rasterized by the app) read by a vision LLM
  through the CLI agent (`opencode run --file`; model from `REVCAD_VISION_MODEL`, e.g.
  `opencode-go/gemini-4-argon`); template/params/unclear go into the interview, the model is built with
  assumptions “по чертежу: …”.
- **Printability checks:** min wall and small-hole warnings, volume, mass (PLA 1.24 g/cm³).
- **App:** chat interview, inspector (editable params + apply, assumptions, checks, volume/mass), **3D preview**
  (SceneKit: orbit/zoom, wireframe, reset view), **Import scan / photo / drawing**, **Export STEP/STL**,
  LLM backend picker, web-search settings, **environment check & auto-install** (“Check environment” /
  “Install missing”), AI status badge, **Clear chat / New dialog**.
- **MCP server** for OpenCode / Claude Code / Codex: `list_templates`, `lookup_reference`, `analyze_scan`,
  `validate_part`, `build_part`.
- **Tests:** 256 pytest tests (schema, templates, geometry, scan, photo, drawing, interview, CLI, agent backends, MCP).

## Download

Pre-built files are attached to GitHub Releases and produced locally into `dist/` by `scripts/make_release.sh`:

| File | What it is |
|---|---|
| `RevCAD-0.1.0-macOS.zip` / `.dmg` | macOS app (macOS 15+, Apple Silicon, ad-hoc signed) |
| `revcad-engine-0.1.0.tar.gz` | Python engine (`engine/` — extract into `~/revcad`) |
| `SHA256SUMS.txt` | SHA-256 checksums |

> The app is ad-hoc signed (not notarized). On first launch: right-click → Open, or
> `xattr -dr com.apple.quarantine /Applications/RevCAD.app`.

## Install

### Option A — release build (recommended)

1. Download `RevCAD-0.1.0-macOS.zip` and move `RevCAD.app` to `/Applications`.
2. Download `revcad-engine-0.1.0.tar.gz` and extract it into your home folder so `~/revcad/engine` exists:
   ```sh
   mkdir -p ~/revcad && tar -xzf revcad-engine-0.1.0.tar.gz -C ~/revcad
   ```
3. Install Python dependencies (Python 3.10–3.13, recommended 3.12; `uv` or Homebrew Python work):
   ```sh
   python3 ~/revcad/engine/scripts/bootstrap.py install
   ```
   It creates `~/revcad/.venv` (`uv venv --python 3.12` or `python -m venv`), installs build123d/OCCT, trimesh,
   OpenCV, pydantic, openai, mcp, and re-checks. In the app you can do the same:
   **Settings → Environment → Check environment → Install missing**.
4. Launch **RevCAD**. Settings (⌘,): Python path (`~/revcad/.venv/bin/python`), engine dir (`~/revcad/engine`),
   LLM backend, optional API keys (DeepSeek, Brave/Tavily for web research).

### Option B — from source

```sh
git clone https://github.com/vadimivanenko/revcad.git ~/revcad && cd ~/revcad
python3 engine/scripts/bootstrap.py install
cd app && xcodegen generate && xcodebuild -project RevCAD.xcodeproj -scheme RevCAD \
  -configuration Debug -derivedDataPath build build
open build/Build/Products/Debug/RevCAD.app
```

Requirements: macOS 15+, Xcode 26+ (tested on Xcode 27.3), XcodeGen (`brew install xcodegen`), git.

## How to use

### App — 3 steps

1. *(optional)* **Import scan / photo / drawing** from the toolbar — it attaches to the first message of a new
   dialog. The drawing is read by the vision LLM immediately; the photo uses a scale reference (pick the
   coin/card); the scan reports OBB dimensions and volume.
2. **Describe the part** in the chat, e.g.:
   - «нужен уголок 60×25×4 мм, отверстия под M3»
   - «сделай кейкап 2u под Cherry MX, высота 9 мм»
   - «адаптерная пластина под VESA 100 — размеры подбери сам»
   - «сделай по чертежу» (with a drawing attached)

   The AI asks only what it cannot derive; unknown standard sizes come from the reference library with sources
   in **Assumptions**.
3. **Inspect the 3D preview**, tweak parameters if needed, press **Export STEP** / **Export STL**.

### CLI

```sh
cd ~/revcad/engine
CLI="../.venv/bin/python -m revcad_engine.cli"

$CLI templates                                           # template registry
$CLI new --text "нужен уголок 60x25x4 мм под M3"         # → State (JSON)
$CLI export --session-id <ID> --format step --out ~/Desktop/bracket.step
$CLI scan --file ~/Downloads/scan.stl                    # scan report
$CLI new --text "нужен уголок" --scan ~/Downloads/scan.stl
$CLI photo --file ~/Desktop/part.jpg --ref coin10        # photo with a coin10 reference
$CLI drawing --file ~/Desktop/drawing.png --model opencode-go/gemini-4-argon
$CLI new --text "сделай по чертежу" --drawing ~/Desktop/drawing.png
$CLI backends                                            # active LLM backend
$CLI reference --query "подшипник 608"                   # standards reference
$CLI clear --session-id <ID>                             # clear chat, keep the part
```

One JSON object is printed to stdout, errors go to the `error` field, exit code is always 0. Sessions live in
`~/Library/Application Support/RevCAD/sessions/<id>/` (`session.json`, `spec.json`, `part.step`, `part.stl`).
Full CLI/State contract — `docs/contract.md` §6 (Russian).

### Choosing an LLM backend

`REVCAD_LLM_BACKEND` = `auto` (default: API key → installed CLI agent → offline) | `opencode` | `claude` |
`codex` | `gemini` | `copilot` | `cursor` | `deepseek` | `none` (always offline). Optional:
`REVCAD_AGENT_MODEL` (e.g. `opencode-go/deepseek-v4.1-flash`), `REVCAD_VISION_MODEL` (for drawings),
`REVCAD_SEARCH_API_KEY` (Brave/Tavily web research). Details — `docs/backends.md` (Russian).

### MCP server

```sh
opencode mcp add revcad --global --env PYTHONPATH="$HOME/revcad/engine" \
  -- "$HOME/revcad/.venv/bin/python" -m revcad_engine.mcp_server
```

Then in the OpenCode chat: «Нужен уголок 60×25×4 мм под M3 — сделай STEP».

## Templates (v1)

| id | Part | Required params | Optional (default) |
|---|---|---|---|
| `bracket` | L-bracket | length_mm, width_mm, thickness_mm, hole_diameter_mm | holes_per_flange (1), hole_inset_mm, hole_pitch_mm |
| `adapter_plate` | 4-hole plate | length_mm, width_mm, thickness_mm, hole_diameter_mm, hole_spacing_x_mm, hole_spacing_y_mm | corner_radius_mm (0) |
| `bushing` | Bushing / flanged bush | outer_diameter_mm, inner_diameter_mm, length_mm | flange_diameter_mm (0), flange_thickness_mm (0) |
| `spacer` | Spacer / washer | outer_diameter_mm, inner_diameter_mm, length_mm | — |
| `box` | Open-top box | length_mm, width_mm, height_mm | wall_mm (2.4), corner_radius_mm (0) |
| `keycap` | Cherry MX keycap | — | width_mm (18.2), depth_mm (18.2), height_mm (8.0), wall_mm (1.4), taper_mm (2.0), corner_radius_mm (2.5), top_thickness_mm (1.6), dish_depth_mm (0.5), stem_depth_mm (4.2) |

## Project layout

```
revcad/
  app/                     XcodeGen project + SwiftUI app (7 Swift files)
  engine/
    revcad_engine/         schema, templates, geometry, scan, photo, drawing, reference, websearch,
                           agent_backends, llm, interview, prompts, cli, mcp_server
    tests/                 13 pytest modules (256 tests)
    scripts/               bootstrap.py (environment check / install), export_schemas.py
  docs/contract.md         AI ↔ engine ↔ app standard (v1, RU)
  docs/backends.md         LLM backends by subscription + MCP (RU)
  docs/RELEASE.md          release artifacts & GitHub release steps
  scripts/make_release.sh  builds app + engine artifacts into dist/
  .github/FUNDING.yml      GitHub “Sponsor” link (Telegram Wallet)
```

## Tests

```sh
cd ~/revcad/engine && ../.venv/bin/python -m pytest -q      # 256 passed
```

## Limitations & honest caveats

- LLM never computes geometry; sizes come from the user, the reference library, standards, or explicit
  assumptions. 6 templates cover typical printed parts; arbitrary geometry is v2 (LLM-written build123d code in
  a sandbox — contract in `docs/contract.md` §7, not implemented).
- Scan is a measurement source, not B-rep; LiDAR accuracy ~±1–2 mm, holes/fits need calipers. USDZ is not
  supported directly; drawing PDF — first page only.
- Photo dimensions are candidates (±5–10 %, reference must lie in the part plane). Reading drawings requires a
  vision-capable CLI backend + model (`REVCAD_VISION_MODEL`).
- Web research (`research` action) requires a Brave/Tavily API key or custom URL; free scraping is blocked.
- Offline parser is heuristic; ambiguous phrasing → re-ask or `set-params`.
- CLI-agent subscriptions: `opencode` is verified live; `claude/codex/gemini/copilot/cursor` are best-effort
  presets (check on your machine; use `REVCAD_AGENT_CMD` for anything custom).
- Safety: do not use for safety-critical parts (load-bearing, gas, electrics). After a validation error old
  `part.step/part.stl` may remain in the session folder.
- The app is ad-hoc signed (no Developer ID / notarization yet).
- License: MIT — see [LICENSE](LICENSE).

## Support the project (donations)

Global channel only — **Telegram Wallet / TON**, works from any country.

**USDT (TON):** `UQA9Ms005tPbz63Ire2meFuG8EAxUWseb5FfdAjz9YnZUyiC`

![USDT (TON) QR](docs/donate-qr.png)

- In Telegram: open [@wallet](https://t.me/wallet) → “Send” → **USDT (TON)** → `@vadimivanenko`,
  or scan the QR / paste the address above.
- Transfer link (opens in a TON wallet): `ton://transfer/UQA9Ms005tPbz63Ire2meFuG8EAxUWseb5FfdAjz9YnZUyiC?text=donate`
- Bounceable form (for exchange withdrawals): `EQA9Ms005tPbz63Ire2meFuG8EAxUWseb5FfdAjz9YnZU7ob`

Send **USDT in the TON network only** (another network may lose the funds). TON fees are cents.

## License

MIT © 2026 [Vadim Ivanenko](https://github.com/vadimivanenko). See [LICENSE](LICENSE).

## Stack & licenses

build123d + OpenCASCADE Technology (LGPL-2.1 with exception), trimesh (MIT), NumPy/SciPy, OpenCV, pydantic,
openai, mcp (Python SDK), SwiftUI/AppKit/SceneKit, XcodeGen.
