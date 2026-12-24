# Show HN

**Title:** Show HN: RevCAD – AI CAD for 3D printing on macOS: chat, scan, photo, drawing → STEP/STL

**URL:** https://github.com/vadimivanenko/revcad

**Text:**

I built RevCAD: a macOS app + local Python engine that turns a description, an iPhone LiDAR scan, a photo,
or a technical drawing into a parametric B-rep part exported as STEP + STL ready to print.

What it does today:

- 6 parametric templates: L-bracket, adapter plate, bushing, spacer, open-top box, and a Cherry MX keycap
  generator (1u 18.2×18.2×8 mm; N u width = 19.05·N − 0.85; cross slot 4.25×1.3 mm in a center boss; wall
  taper, cavity, dished top).
- Strict JSON contract between the LLM and the engine: the model returns only JSON (`action` + `PartSpec`);
  names (`*_mm`), units, ranges and geometric constraints are validated; bad answers go to a repair loop.
  Geometry is computed by OCCT (build123d), never by the LLM.
- If the user doesn't know a size, the model doesn't interrogate them — it looks it up: built-in standards
  reference (ISO 273 clearance holes, DIN 912/974, DIN 934 nuts, heat-set inserts, 608…6205 bearings,
  VESA 75/100, Raspberry Pi, PC fans, pipes, ISO 261 threads, MX keycap dimensions), its own knowledge,
  optional web `research`, then explicit assumptions with sources ("M3 → 3.4 mm (ISO 273)").
  Example: "make an adapter plate for VESA 100, pick the rest yourself" → 120×120×4 mm, Ø4.5, 100×100 hole
  pattern, R5 corners, with the assumptions listed.
- Inputs: iPhone LiDAR scans (STL/OBJ/PLY/GLB — OBB dimensions, volume, auto units), photos with a scale
  reference (coin / bank card / A4 via OpenCV, ±5–10%), technical drawings (PNG/PDF read by a vision LLM
  through the CLI agent).
- LLM backends: offline deterministic interviewer, DeepSeek/OpenAI-compatible API, or an installed CLI
  agent you already pay for (opencode, claude, codex, gemini, copilot, cursor). No mandatory API key.
- SwiftUI app: chat, SceneKit 3D preview (orbit/zoom/wireframe), editable params, STEP/STL export, scan/
  photo/drawing import, environment check & auto-install.
- MCP server for OpenCode / Claude Code / Codex.

What it is NOT (yet): geometry is template-based, not arbitrary B-rep; scans give ±1–2 mm and dimensions
need confirming; LLM-written build123d code in a sandbox is still a contract, not code. The app is ad-hoc
signed (no notarization yet).

macOS 15+, Apple Silicon. MIT. Engine: Python, build123d, OpenCASCADE, trimesh, OpenCV. 256 pytest tests.

Screenshots and downloads: https://github.com/vadimivanenko/revcad

Happy to answer questions — especially from people who print functional parts.

---

**Первый комментарий (от автора, сразу после поста):**

Author here. Things I'd love feedback on:
1. Which template would you add next (e.g. enclosure, bracket with gusset, pulley, gear, pipe clip)?
2. For scans: is OBB + volume enough as a measurement hint, or do you want hole/cylinder detection on the mesh?
3. "AI finds dimensions itself": would you trust the built-in reference + explicit assumptions, or do you
   always want to confirm the numbers before build?
