# RevCAD

[English](README.md) | **Русский**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/vadimivanenko/revcad)](https://github.com/vadimivanenko/revcad/releases/latest)
[![Tests](https://img.shields.io/badge/tests-256%20passed-brightgreen)](engine/tests)
[![Website](https://img.shields.io/badge/website-vadimivanenko.github.io%2Frevcad-7cc4ff)](https://vadimivanenko.github.io/revcad/)

**AI-реверс-инжиниринг CAD для 3D-печати на macOS.** Опишите деталь (или приложите скан, фото, чертёж) —
ИИ-интервьюер спросит только то, что не может найти сам: подберёт стандартные размеры из встроенного
справочника (или найдёт в интернете), построит параметрическую B-rep-модель на OpenCASCADE и экспортирует
**STEP + STL**, готовые к печати.

Приложение — нативный SwiftUI-клиент для macOS; геометрия и ИИ-цикл — в локальном Python-движке
(`build123d` / OpenCASCADE).

![RevCAD демо](docs/demo.gif)

*Демо: «сделай 3д модель кнопки для механической клавиатуры» → кейкап Cherry MX → 3D-предпросмотр → STEP/STL.*

## Что умеет (v1)

- **6 параметрических шаблонов:** `bracket` (L-кронштейн), `adapter_plate` (пластина с 4 отверстиями),
  `bushing` (втулка, опционально с фланцем), `spacer` (проставка/шайба), `box` (открытая сверху коробка),
  `keycap` (кейкап механической клавиатуры под Cherry MX: 1u 18.2×18.2×8 мм, паз 4.25×1.3 мм, скос стенок,
  выемка сверху; ширина N u ≈ 19.05·N − 0.85 мм).
- **Строгий стандарт «ИИ ↔ движок»** (`docs/contract.md`): LLM отвечает только JSON (`LLMResponse → PartSpec`);
  имена (`*_mm`, `*_count`), единицы (мм), диапазоны и геометрические ограничения проверяются; ошибка →
  repair-loop → детерминированный вопрос. **Геометрию считает OCCT, а не LLM.**
- **ИИ сам находит размеры:** если пользователь не знает размер, модель не спрашивает его, а ищет сама:
  встроенный справочник стандартов (ISO 273, DIN 912/974, гайки DIN 934, heat-set вставки, подшипники
  608…6205, кейкапы MX, VESA 75/100, Raspberry Pi, вентиляторы, трубы, резьбы ISO 261, эталоны для фото),
  знания стандартов, опциональный веб-поиск (действие `research`: ключ Brave/Tavily или свой URL), затем
  явные предположения. Источники пишутся в «Допущения» (`assumptions`), например «M3 → 3.4 мм (ISO 273)».
- **LLM-бэкенды** (без привязки к вендору): офлайн-интервьюер (без сети и ключей), DeepSeek /
  OpenAI-совместимый API, или любой установленный CLI-агент по подписке: `opencode` (проверен вживую),
  `claude`, `codex`, `gemini`, `copilot`, `cursor`, `custom`.
- **Сканы iPhone LiDAR** (Polycam, Scaniverse, 3D Scanner App, KIRI): STL/OBJ/PLY/GLB/GLTF, единицы авто,
  габариты по OBB, объём если меш замкнут; USDZ — экспортируйте OBJ/STL/PLY/GLB.
- **Фото с эталоном масштаба** (OpenCV): монеты 1₽ 20.5 / 2₽ 23 / 5₽ 25 / 10₽ 22 мм, карта 85.6 мм, A4 297 мм
  → черновые габариты детали (±5–10%) как кандидаты для интервью.
- **Чертёж → модель:** PNG/JPG/HEIC (PDF — первая страница растрируется приложением) читает vision-LLM
  через CLI-агента (`opencode run --file`; модель из `REVCAD_VISION_MODEL`, напр. `opencode-go/gemini-4-argon`);
  шаблон/параметры/unclear попадают в интервью, модель собирается с допущениями «по чертежу: …».
- **Проверки печатаемости:** тонкие стенки и мелкие отверстия (предупреждения), объём, масса (PLA 1.24 г/см³).
- **Приложение:** чат-интервью, инспектор (параметры можно править и «Применить», допущения, проверки,
  объём/масса), **3D-предпросмотр** (SceneKit: орбита/зум, каркас, сброс вида), **Импорт скана / фото /
  чертежа**, **Экспорт STEP/STL**, выбор LLM-бэкенда, настройки веб-поиска, **проверка окружения и
  авто-установка** («Проверить окружение» / «Установить недостающее»), бейдж статуса ИИ,
  **«Очистить чат» / «Новый диалог»**.
- **MCP-сервер** для OpenCode / Claude Code / Codex: `list_templates`, `lookup_reference`, `analyze_scan`,
  `validate_part`, `build_part`.
- **Тесты:** 256 pytest-тестов (schema, templates, geometry, scan, photo, drawing, interview, CLI, agent
  backends, MCP).

## Скачать

Готовые файлы прикладываются к GitHub Releases и собираются локально в `dist/` скриптом `scripts/make_release.sh`:

| Файл | Что это |
|---|---|
| `RevCAD-0.1.0-macOS.zip` / `.dmg` | приложение для macOS (macOS 15+, Apple Silicon, ad-hoc подпись) |
| `revcad-engine-0.1.0.tar.gz` | Python-движок (`engine/` — распаковать в `~/revcad`) |
| `SHA256SUMS.txt` | контрольные суммы SHA-256 |

> Приложение подписано ad-hoc (без нотаризации). При первом запуске: правый клик → «Открыть» или
> `xattr -dr com.apple.quarantine /Applications/RevCAD.app`.

## Установка

### Вариант А — релизная сборка (рекомендуется)

1. Скачайте `RevCAD-0.1.0-macOS.zip` и перенесите `RevCAD.app` в `/Applications`.
2. Скачайте `revcad-engine-0.1.0.tar.gz` и распакуйте в домашний каталог, чтобы появился `~/revcad/engine`:
   ```sh
   mkdir -p ~/revcad && tar -xzf revcad-engine-0.1.0.tar.gz -C ~/revcad
   ```
3. Установите Python-зависимости (нужен Python 3.10–3.13, рекомендуется 3.12; подойдут `uv` или python из
   Homebrew):
   ```sh
   python3 ~/revcad/engine/scripts/bootstrap.py install
   ```
   Скрипт создаст `~/revcad/.venv` (`uv venv --python 3.12` или `python -m venv`), поставит build123d/OCCT,
   trimesh, OpenCV, pydantic, openai, mcp и перепроверит. То же самое можно сделать в приложении:
   **Настройки → «Окружение» → «Проверить окружение» → «Установить недостающее»**.
4. Запустите **RevCAD**. В настройках (⌘,): путь к Python (`~/revcad/.venv/bin/python`), каталог движка
   (`~/revcad/engine`), LLM-бэкенд, при необходимости API-ключи (DeepSeek, Brave/Tavily для веб-поиска).

### Вариант Б — из исходников

```sh
git clone https://github.com/vadimivanenko/revcad.git ~/revcad && cd ~/revcad
python3 engine/scripts/bootstrap.py install
cd app && xcodegen generate && xcodebuild -project RevCAD.xcodeproj -scheme RevCAD \
  -configuration Debug -derivedDataPath build build
open build/Build/Products/Debug/RevCAD.app
```

Требования: macOS 15+, Xcode 26+ (проверено на Xcode 27.3), XcodeGen (`brew install xcodegen`), git.

## Как пользоваться

### Приложение — 3 шага

1. *(опционально)* **«Импорт скана / фото / чертежа»** на панели инструментов — вложение приложится к первому
   сообщению нового диалога. Чертёж ИИ читает сразу (vision); фото использует эталон масштаба (выберите
   монету/карту); скан даёт габариты (OBB) и объём.
2. **Опишите деталь** в чате, например:
   - «нужен уголок 60×25×4 мм, отверстия под M3»
   - «сделай кейкап 2u под Cherry MX, высота 9 мм»
   - «адаптерная пластина под VESA 100 — размеры подбери сам»
   - «сделай по чертежу» (с приложенным чертежом)

   ИИ спросит только то, что нельзя вывести; неизвестные стандартные размеры возьмёт из справочника и
   укажет источники в «Допущениях».
3. **Посмотрите 3D-предпросмотр**, при необходимости поправьте параметры и нажмите **«Экспорт STEP»** /
   **«Экспорт STL»**.

### CLI

```sh
cd ~/revcad/engine
CLI="../.venv/bin/python -m revcad_engine.cli"

$CLI templates                                            # реестр шаблонов
$CLI new --text "нужен уголок 60x25x4 мм под M3"          # → State (JSON)
$CLI export --session-id <ID> --format step --out ~/Desktop/bracket.step
$CLI scan --file ~/Downloads/scan.stl                     # отчёт по скану
$CLI new --text "нужен уголок" --scan ~/Downloads/scan.stl
$CLI photo --file ~/Desktop/part.jpg --ref coin10         # фото с эталоном-монетой 10₽
$CLI drawing --file ~/Desktop/drawing.png --model opencode-go/gemini-4-argon
$CLI new --text "сделай по чертежу" --drawing ~/Desktop/drawing.png
$CLI backends                                             # активный LLM-бэкенд
$CLI reference --query "подшипник 608"                    # справочник стандартных размеров
$CLI clear --session-id <ID>                              # очистить чат, сохранив деталь
```

В stdout печатается один JSON-объект, ошибки — в поле `error`, код выхода всегда 0. Сессии:
`~/Library/Application Support/RevCAD/sessions/<id>/` (`session.json`, `spec.json`, `part.step`, `part.stl`).
Полный контракт CLI/State — `docs/contract.md` §6.

### Выбор LLM-бэкенда

`REVCAD_LLM_BACKEND` = `auto` (по умолчанию: API-ключ → установленный CLI-агент → офлайн) | `opencode` |
`claude` | `codex` | `gemini` | `copilot` | `cursor` | `deepseek` | `none` (всегда офлайн). Опционально:
`REVCAD_AGENT_MODEL` (напр. `opencode-go/deepseek-v4.1-flash`), `REVCAD_VISION_MODEL` (для чертежей),
`REVCAD_SEARCH_API_KEY` (Brave/Tavily для веб-поиска). Подробности — `docs/backends.md`.

### MCP-сервер

```sh
opencode mcp add revcad --global --env PYTHONPATH="$HOME/revcad/engine" \
  -- "$HOME/revcad/.venv/bin/python" -m revcad_engine.mcp_server
```

Дальше в чате OpenCode: «Нужен уголок 60×25×4 мм под M3 — сделай STEP».

## Шаблоны (v1)

| id | Деталь | Обязательные параметры | Опциональные (по умолчанию) |
|---|---|---|---|
| `bracket` | Уголок (L-кронштейн) | length_mm, width_mm, thickness_mm, hole_diameter_mm | holes_per_flange (1), hole_inset_mm, hole_pitch_mm |
| `adapter_plate` | Пластина с 4 отверстиями | length_mm, width_mm, thickness_mm, hole_diameter_mm, hole_spacing_x_mm, hole_spacing_y_mm | corner_radius_mm (0) |
| `bushing` | Втулка (опц. фланец) | outer_diameter_mm, inner_diameter_mm, length_mm | flange_diameter_mm (0), flange_thickness_mm (0) |
| `spacer` | Проставка / шайба | outer_diameter_mm, inner_diameter_mm, length_mm | — |
| `box` | Коробка (открытая сверху) | length_mm, width_mm, height_mm | wall_mm (2.4), corner_radius_mm (0) |
| `keycap` | Кейкап Cherry MX | — | width_mm (18.2), depth_mm (18.2), height_mm (8.0), wall_mm (1.4), taper_mm (2.0), corner_radius_mm (2.5), top_thickness_mm (1.6), dish_depth_mm (0.5), stem_depth_mm (4.2) |

## Структура

```
revcad/
  app/                     проект XcodeGen + SwiftUI-приложение (7 Swift-файлов)
  engine/
    revcad_engine/         schema, templates, geometry, scan, photo, drawing, reference, websearch,
                           agent_backends, llm, interview, prompts, cli, mcp_server
    tests/                 13 pytest-модулей (256 тестов)
    scripts/               bootstrap.py (проверка/установка окружения), export_schemas.py
  docs/contract.md         стандарт «ИИ ↔ движок ↔ приложение» (v1)
  docs/backends.md         LLM-бэкенды по подписке + MCP
  docs/RELEASE.md          релизные артефакты и шаги GitHub Release
  scripts/make_release.sh  сборка приложения и движка в dist/
  .github/FUNDING.yml      кнопка «Sponsor» на GitHub (Telegram Wallet)
```

## Тесты

```sh
cd ~/revcad/engine && ../.venv/bin/python -m pytest -q      # 256 passed
```

## Ограничения и честные оговорки

- LLM не считает геометрию; размеры — из ответов пользователя, справочника, стандартов или явных допущений.
  6 шаблонов покрывают типовые печатные детали; произвольная геометрия — слой v2 (LLM-код build123d в sandbox,
  контракт в `docs/contract.md` §7, не реализован).
- Скан — источник размеров, не B-rep; точность LiDAR ~±1–2 мм, отверстия и посадки — калипером. USDZ напрямую
  не читается; PDF-чертёж — только первая страница.
- Фото даёт кандидатов (±5–10%, эталон должен лежать в плоскости детали). Для чтения чертежа нужен
  vision-бэкенд с мультимодальной моделью (`REVCAD_VISION_MODEL`).
- Веб-поиск (действие `research`) требует ключ Brave/Tavily или свой URL; бесплатный скрапинг заблокирован.
- Офлайн-парсер эвристический; неоднозначные формулировки → переспрос или `set-params`.
- CLI-агенты по подписке: `opencode` проверен вживую; `claude/codex/gemini/copilot/cursor` — best-effort
  пресеты (проверяйте на своей машине; для своего CLI — `REVCAD_AGENT_CMD`).
- Безопасность: не использовать для ответственных узлов (нагрузка, газ, электричество). После ошибки
  валидации старые `part.step/part.stl` в каталоге сессии могут остаться.
- Приложение подписано ad-hoc (Developer ID/нотаризации пока нет).
- Лицензия: MIT — см. [LICENSE](LICENSE).

## Поддержать проект (донаты)

Единый глобальный канал — **Telegram Wallet / TON**, работает из любой страны.

**USDT (TON):** `UQA9Ms005tPbz63Ire2meFuG8EAxUWseb5FfdAjz9YnZUyiC`

![USDT (TON) QR](docs/donate-qr.png)

- В Telegram: открыть [@wallet](https://t.me/wallet) → «Отправить» → **USDT (TON)** → `@vadimivanenko`,
  либо отсканируйте QR / вставьте адрес выше.
- Ссылка на перевод (откроется в TON-кошельке): `ton://transfer/UQA9Ms005tPbz63Ire2meFuG8EAxUWseb5FfdAjz9YnZUyiC?text=donate`
- Bounceable-вариант (для вывода с бирж): `EQA9Ms005tPbz63Ire2meFuG8EAxUWseb5FfdAjz9YnZU7ob`

Отправляйте **USDT только в сети TON** (в другой сети средства могут потеряться). Комиссии в сети TON — центы.

## Лицензия

MIT © 2026 [Vadim Ivanenko](https://github.com/vadimivanenko). См. [LICENSE](LICENSE).

## Стек и лицензии

build123d + OpenCASCADE Technology (LGPL-2.1 с исключением), trimesh (MIT), NumPy/SciPy, OpenCV, pydantic,
openai, mcp (Python SDK), SwiftUI/AppKit/SceneKit, XcodeGen.
