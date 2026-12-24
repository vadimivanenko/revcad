# X / Mastodon / Bluesky thread (EN)

**1/**
I built RevCAD — an open-source CAD for 3D printing that lives in a chat.

Describe a part (or drop a scan, a photo, a drawing) → it answers only what it can't look up → builds a
parametric B-rep model → exports STEP + STL.

macOS, MIT. 🧵

**2/**
Geometry is computed by OpenCASCADE (build123d), never by the LLM.

The model only returns JSON (`action` + `PartSpec`); names, units, ranges and geometric constraints are
validated; bad answers go to a repair loop. So no "hallucinated CAD".

**3/**
If you don't know a size, it doesn't ask you — it finds it:

• built-in standards reference (ISO 273 holes, DIN 912/934, heat-set inserts, 608 bearings, VESA, MX keycaps…)
• its own knowledge of standards
• optional web research
• then assumptions with sources: "M3 → 3.4 mm (ISO 273)"

"VESA 100 adapter, pick the rest yourself" → 120×120×4, Ø4.5, 100×100, R5 ✅

**4/**
Inputs beyond text:

🛰 iPhone LiDAR scan (STL/OBJ/PLY/GLB) → bounding dims + volume
📷 photo + coin/card/A4 → rough dims (±5–10%)
📐 technical drawing (PNG/PDF) → read by a vision LLM

**5/**
No mandatory API key:

• offline deterministic interviewer (works with no network)
• DeepSeek / OpenAI-compatible API
• or the CLI agent you already pay for (opencode, claude, codex, gemini…)

+ an MCP server so OpenCode / Claude Code / Codex can call RevCAD tools.

**6/**
6 templates today: L-bracket, adapter plate, bushing, spacer, box, and a Cherry MX keycap generator
(1u 18.2×18.2×8, 2u = 37.25, cross slot 4.25×1.3).

256 tests. Ad-hoc signed (right-click → Open). macOS 15+, Apple Silicon.

Download + screenshots 👇
https://github.com/vadimivanenko/revcad
