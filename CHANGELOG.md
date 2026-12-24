# Changelog / История изменений

## 0.1.0 — 2026-12-24

First public version.

### Engine

- Strict JSON contract between the AI and the engine (`LLMResponse → PartSpec`), validation of names/units/ranges/
  constraints, repair loop (`docs/contract.md`).
- 6 parametric templates: `bracket`, `adapter_plate`, `bushing`, `spacer`, `box`, `keycap` (Cherry MX).
- Interviewer: offline deterministic, DeepSeek/OpenAI-compatible API, subscription CLI agents
  (`opencode` verified live; `claude`, `codex`, `gemini`, `copilot`, `cursor`, `custom`).
- AI finds dimensions itself: standards reference library (ISO 273, DIN 912/974, DIN 934, heat-set inserts,
  bearings 608…6205, MX keycaps, VESA, Raspberry Pi, fans, pipes, threads) + `research` web-search action
  (Brave/Tavily key or custom URL).
- Inputs: iPhone LiDAR scans (STL/OBJ/PLY/GLB), photos with a scale reference (OpenCV), technical drawings via
  vision LLM (`opencode run --file`, `REVCAD_VISION_MODEL`).
- CLI: `templates`, `new`, `reply`, `set-params`, `get`, `clear`, `export`, `scan`, `photo`, `drawing`,
  `backends`, `reference`; MCP server (`list_templates`, `lookup_reference`, `analyze_scan`, `validate_part`,
  `build_part`); environment check/install (`scripts/bootstrap.py`, stdlib-only).
- 256 pytest tests.

### macOS app (SwiftUI)

- Chat interview, inspector (editable params, assumptions, checks, volume/mass), STEP/STL export.
- 3D preview (SceneKit): orbit/zoom, wireframe, reset view.
- Import scan / photo / drawing (PDF first page → PNG via PDFKit), LLM backend picker, web-search settings,
  vision model setting.
- Environment check & auto-install, AI status badge, Clear chat / New dialog.

### По-русски (кратко)

- Первая публичная версия: движок (6 шаблонов; контракт «ИИ ↔ движок»; офлайн / DeepSeek API / CLI-агенты по
  подписке; справочник стандартов + веб-поиск `research`; сканы, фото с эталоном, чертежи; CLI; MCP; проверка и
  авто-установка окружения; 256 тестов) и macOS-приложение (чат, инспектор, 3D-предпросмотр, экспорт STEP/STL,
  импорт скана/фото/чертежа, настройки бэкенда и веб-поиска, «Очистить чат» / «Новый диалог»).
