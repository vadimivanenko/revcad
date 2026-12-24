# Reddit — r/macapps / r/macOS

**Title:** RevCAD – open-source macOS app that turns a sentence / scan / photo / drawing into STEP+STL for 3D printing (native SwiftUI + local Python engine, MIT)

**Body:**

Hi r/macapps,

I've built RevCAD, a native macOS app for something I do a lot: turning a rough idea or a broken part into a
printable model. It's free and MIT-licensed.

Why it might be interesting for this sub:

- **Native SwiftUI app** (macOS 15+, Apple Silicon): chat interview on the left, inspector with editable
  parameters, assumptions, printability checks, volume/mass — and a **SceneKit 3D preview** (orbit/zoom with
  mouse or trackpad, wireframe toggle, reset view) that updates after every build.
- **Local Python engine** does the geometry (build123d / OpenCASCADE) and can run fully offline — the
  offline interviewer works without network or keys. Or connect your own LLM: DeepSeek API or a CLI agent
  you already pay for (opencode verified; claude/codex/gemini/copilot/cursor as presets).
- **AI finds dimensions itself** when you don't know them: built-in standards reference (ISO 273, DIN 912/934,
  heat-set inserts, bearings 608…6205, VESA 75/100, Raspberry Pi, MX keycaps, fans, pipes, threads) + sources
  in Assumptions. Try «адаптерная пластина под VESA 100 — размеры подбери сам» → 120×120×4, Ø4.5, 100×100, R5.
- **Inputs beyond chat:** iPhone LiDAR scans (STL/OBJ/PLY/GLB), photos with a coin/card/A4 as a scale
  reference, and technical drawings (PNG/PDF) read by a vision LLM.
- **No sandbox problems:** the app spawns the local engine, STEP/STL export to where you want; an
  «Environment» panel checks Python/packages and can install the missing ones with one click.
- **MCP server** included, if you also want to drive it from OpenCode / Claude Code / Codex.

Honest caveats: ad-hoc signed (no notarization yet → right-click → Open on first launch); 6 parametric
templates so far (bracket, adapter plate, bushing, spacer, box, keycap); scans and photos give candidate
dimensions, not exact B-rep.

Repo + screenshots + release: https://github.com/vadimivanenko/revcad
Feedback very welcome.
