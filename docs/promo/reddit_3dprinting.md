# Reddit — r/3Dprinting / r/functionalprint

**Title:** I built an open-source tool that turns a sentence, a scan, a photo or a drawing into printable STEP/STL (macOS, MIT)

**Body:**

Hey everyone,

I print a lot of "boring" functional parts — brackets, adapter plates, spacers, bushings, keycaps — and I got
tired of redrawing the same primitives in a full CAD every time. So I built RevCAD (free, MIT): you describe
the part in plain language, it asks only what it can't figure out itself, builds a parametric model with
OpenCASCADE, and exports STEP + STL.

What's inside:

- **Templates (v1):** L-bracket, 4-hole adapter plate, bushing (with optional flange), spacer/washer,
  open-top box, and a Cherry MX keycap generator (1u 18.2×18.2×8 mm, 2u = 37.25 mm, cross slot 4.25×1.3 mm).
- **It finds standard sizes itself:** if you say "hole for M3" or "VESA 100" or "608 bearing", it looks the
  dimension up in a built-in standards reference (ISO 273, DIN 912/934, bearings, VESA, keycaps…) and lists
  the source in "Assumptions" — e.g. "M3 → 3.4 mm (ISO 273)". Example: "make a VESA 100 adapter plate, pick
  the rest yourself" → 120×120×4, Ø4.5, 100×100, R5.
- **Bring your own inputs:**
  - iPhone LiDAR scans (Polycam/Scaniverse exports — STL/OBJ/PLY/GLB): reports bounding dimensions + volume;
  - a photo with a scale reference (coin, bank card, A4) → rough dimensions (±5–10%);
  - a technical drawing (PNG or PDF) → read by a vision LLM, template + dimensions extracted.
- **Sanity checks for printing:** thin wall / small hole warnings, volume, mass (PLA).
- **No lock-in on the AI:** works fully offline (deterministic interviewer), with a DeepSeek/OpenAI-compatible
  key, or with a CLI agent you already have (opencode, claude, codex, gemini…).

Honest limits: geometry is template-based (six shapes so far), scans are a measurement source not B-rep,
LiDAR accuracy is ±1–2 mm, photo dims need a reference in the part plane, and the app is ad-hoc signed
(right-click → Open on first launch). It's macOS-only for now (Apple Silicon).

Screenshots, downloads and the full "what it does / doesn't" list: https://github.com/vadimivanenko/revcad

I'd really like to know: what part would you generate first? And which template is missing for your typical
prints? (I'll read every answer — it directly decides what I add next.)
