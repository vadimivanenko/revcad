# Reddit — r/MechanicalKeyboards (кейкап-генератор)

**Title:** I made a free generator for printable Cherry MX keycaps: type "2u, height 9 mm" → STEP/STL (macOS, open source)

**Body:**

Hi keeb folks,

Part of building my AI-CAD tool I added a **Cherry MX keycap generator** — and honestly it turned out to be the
most fun feature to demo: you just say what you want (e.g. «сделай кейкап 2u под Cherry MX, высота 9 мм» or
"1u MX keycap, 18.2 wide") and it builds a parametric keycap and gives you STEP + STL.

What the keycap model has:

- MX-compatible cross slot: **4.25×1.3 mm**, depth 4.2 mm, cut into a center boss Ø7.6 mm (printable clearance
  for the 4.1×1.17 mm stem);
- dimensions: 1u = **18.2×18.2×8.0 mm**, N u width = **19.05·N − 0.85 mm** (2u = 37.25, 6.25u = 118.2…);
- tapered walls (`taper_mm` 2.0), wall 1.4 mm, top thickness 1.6 mm, corner radius 2.5 mm;
- optional cylindrical dish on top (`dish_depth_mm` 0.5, set 0 for flat);
- all parameters editable in the app's inspector before exporting.

Things it does not do (yet): Alps/Choc stems, Cherry/OEM/DSA row profiles, and **stabilizer cutouts for 2u+**
(so 2u+ will need a stabilizer or a plate-mounted build — 1u/1.25u/1.5u print fine without).

How to try (free, MIT): macOS 15+ app, Apple Silicon. Download + screenshots:
https://github.com/vadimivanenko/revcad — or run the Python engine on any OS
(`pip install build123d`, then the `keycap` template).

Feedback: what stem/profile would you add next? I can add stabilizer pockets for 2u if there's interest.
