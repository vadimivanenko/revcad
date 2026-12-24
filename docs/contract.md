# RevCAD — стандарт обмена «ИИ ↔ движок ↔ приложение» (v1.0)

Главное правило: **LLM не передаёт программе свободный текст и не пишет геометрию**.
Любой ответ модели — один JSON-объект по схеме ниже. Числа и геометрию проверяет
движок (Python, build123d/OCCT); невалидный ответ отклоняется до сборки модели.

## 1. Поток

```
пользователь → LLM (интервью) → LLMResponse (JSON) → PartSpec → валидатор шаблона
→ build123d/OCCT → part.step + part.stl + проверки → приложение (SwiftUI)
```

## 2. Ответ LLM — `LLMResponse` (`schemas/llm_response.schema.json`)

| Поле | Тип | Обязательно | Правила |
|---|---|---|---|
| `revcad` | `"1.0"` | да | версия протокола |
| `action` | `"ask" \| "build" \| "revise" \| "research"` | да | см. ниже |
| `message` | string | да | текст пользователю по-русски; для `ask` — ровно один вопрос |
| `template` | `string \| null` | нет | id шаблона; для `ask` — выбранный моделью шаблон (или `null`, пока не выбран); для `build`/`revise` необязателен (истина в `spec.template`) |
| `spec` | `PartSpec \| null` | да (null для `ask`/`research`) | обязателен для `build` и `revise` |
| `query` | `string \| null` | нет | только для `research`: поисковый запрос; для остальных действий отсутствует/`null` |

* `ask` — задать вопрос о недостающем размере. `spec` = `null`; `template` — id выбранного
  шаблона (обязателен, если модель уже поняла, что за деталь; иначе `null`).
* `research` — попросить движок выполнить веб-поиск (`query`), когда нужного значения нет в справочнике
  и в знаниях модели. `spec` = `null`. Движок возвращает результаты и вызывает модель ещё раз
  (не более 2 `research` подряд за один ход). Если веб-поиск не настроен или не дал результатов —
  движок сообщает об этом, и модель обязана продолжить со справочником/знаниями/предположением.
* **Если пользователь не знает размер** — модель не спрашивает его, а ищет сама: справочник
  STANDARD REFERENCE (в системном промпте) → знания стандартов/спецификаций → `research` →
  типовое значение как явное предположение. Найденное значение → в `params`, источник → в `assumptions`
  (например, «M3 → 3.4 мм (ISO 273)», «2u → 37.25 мм (19.05·2 − 0.85)»).
* `build` — все обязательные параметры шаблона известны; `spec` — полный PartSpec.
* `revise` — изменить готовую модель; `spec` — **полный** обновлённый PartSpec, не патч.
* Лишние поля запрещены (`additionalProperties: false`).

В `message` запрещено: несколько вопросов в одном `ask`, вопрос о параметре, который
уже известен, числа «из головы». Числа берутся только из: (а) ответов пользователя,
(б) стандартных таблиц (например M3 → 3.4 мм), (в) явных предположений — тогда в
`spec.assumptions` пишется текстом, что именно предположено.

## 3. PartSpec (`schemas/part_spec.schema.json`)

```json
{
  "spec_version": "1.0",
  "template": "adapter_plate",
  "units": "mm",
  "params": {
    "length_mm": 80.0, "width_mm": 60.0, "thickness_mm": 6.0,
    "hole_diameter_mm": 4.5, "hole_spacing_x_mm": 64.0, "hole_spacing_y_mm": 44.0
  },
  "assumptions": ["Отверстия под M4 — диаметр взят 4.5 мм"]
}
```

### Правила имён и значений

| Суффикс | Смысл | Пример |
|---|---|---|
| `_mm` | линейный размер, **миллиметры**, число (int/float) | `thickness_mm: 4.0` |
| `_deg` | угол, градусы | `angle_deg: 45` |
| `_count` | количество, целое ≥ 1 | `holes_per_flange: 2` |
| без суффикса | булево (`true`/`false`) | — |

* Только миллиметры; «60mm», «6 см», `"4"` (строка) — запрещены.
* Только конечные числа (`NaN`, `Infinity` запрещены), без выражений (`length/2`).
* Обязательные диапазоны: длина `0.5…1000`, счётчик `1…8`, угол `0.5…180`.

## 4. Шаблоны v1

| `template` | Название | Обязательные параметры | Опциональные (default) |
|---|---|---|---|
| `bracket` | Уголок (L-кронштейн) | `length_mm`, `width_mm`, `thickness_mm`, `hole_diameter_mm` | `holes_per_flange` (1), `hole_inset_mm` (hole_d/2+2), `hole_pitch_mm` (2.5×hole_d) |
| `adapter_plate` | Адаптерная пластина (4 отверстия) | `length_mm`, `width_mm`, `thickness_mm`, `hole_diameter_mm`, `hole_spacing_x_mm`, `hole_spacing_y_mm` | `corner_radius_mm` (0) |
| `bushing` | Втулка (с фланцем или без) | `outer_diameter_mm`, `inner_diameter_mm`, `length_mm` | `flange_diameter_mm` (0), `flange_thickness_mm` (0) |
| `spacer` | Проставка/шайба | `outer_diameter_mm`, `inner_diameter_mm`, `length_mm` | — |
| `box` | Коробка (открытая сверху) | `length_mm`, `width_mm`, `height_mm` | `wall_mm` (2.4), `corner_radius_mm` (0) |
| `keycap` | Кейкап (клавиша механической клавиатуры, Cherry MX) | — | `width_mm` (18.2), `depth_mm` (18.2), `height_mm` (8.0), `wall_mm` (1.4), `taper_mm` (2.0), `corner_radius_mm` (2.5), `top_thickness_mm` (1.6), `dish_depth_mm` (0.5), `stem_depth_mm` (4.2) |

Геометрия шаблонов реализована в `engine/revcad_engine/geometry.py`:
* `bracket`: L-профиль (две полки L×W толщиной T), на каждой полке `holes_per_flange` отверстий (центры на расстоянии `hole_inset_mm` от свободного края с шагом `hole_pitch_mm`).
* `adapter_plate`: пластина L×W×T, скругление вертикальных углов `corner_radius_mm`, 4 отверстия в углах прямоугольника `hole_spacing_x_mm × hole_spacing_y_mm` с центром в центре пластины.
* `bushing`: цилиндр `outer_diameter × length` с осевым отверстием `inner_diameter`, опционально фланец `flange_diameter × flange_thickness` с одного торца.
* `spacer`: полый цилиндр.
* `box`: открытая сверху коробка (стенки и дно `wall_mm`, внешние вертикальные рёбра скруглены `corner_radius_mm`).
* `keycap`: колпачок клавиши под MX-совместимый свитч: скруглённый корпус со скосом `taper_mm`, полость
  снизу (стенка `wall_mm`, верх `top_thickness_mm`), центральный бобышек Ø7.6 мм с крестовым пазом
  4.25×1.3 мм (глубина `stem_depth_mm`), цилиндрическая выемка сверху глубиной `dish_depth_mm`.
  1u = 18.2×18.2 мм; для N u ширина ≈ 19.05·N − 0.85 мм (2u ≈ 37.25 мм).

## 4.1 Сканы iPhone LiDAR (ScanReport)

Скан (Polycam, Scaniverse, 3D Scanner App, KIRI, RealityKit Object Capture) — это
треугольный меш, а не B-rep. Движок принимает его как **источник размеров** и подсказку
для интервью, но геометрию всё равно строит шаблон.

* Форматы: `STL`, `OBJ`, `PLY`, `GLB/GLTF`. `USDZ` — пока нет: экспортируйте в OBJ/STL/PLY/GLB
  из приложения сканера (позже — конвертация через ModelIO в Swift-приложении).
* Единицы: `auto` — если максимальный габарит < 3, считаем метры (так отдают iPhone-сканы),
  иначе миллиметры; можно задать явно `--unit mm|cm|m`.
* Ориентация: минимальный ориентированный параллелепипед (OBB по выпуклой оболочке; PCA — fallback);
  `dims_sorted_mm` — габариты по убыванию: `[длина, ширина, высота]`. OBB устойчив к дыркам и
  неравномерной триангуляции скана.
* `watertight` — замкнут ли меш; если да — считается `volume_cm3`, иначе `null`.
* Сводка `scan_summary_text()` добавляется в контекст LLM-интервьюера: модель спрашивает
  пользователя, подтвердить ли размеры со скана, и использует их как известные значения.

ScanReport:

```json
{
  "file": "/…/scan.stl",
  "format": "stl",
  "vertices": 12034,
  "faces": 24064,
  "watertight": true,
  "unit_assumed": "m",
  "scale_applied": 1000.0,
  "dims_sorted_mm": [60.12, 25.04, 4.01],
  "bbox_mm": {"x": 60.12, "y": 25.04, "z": 4.01},
  "volume_cm3": 5.98,
  "area_cm2": 78.4,
  "notes": ["единицы определены автоматически: m"]
}
```

## 4.2 Фото с эталоном масштаба (PhotoReport)

Одно фото детали + эталон в её плоскости → оценка габаритов (аналог скана, но грубее).

* Эталоны (`--ref`): `coin1` 20.5 мм, `coin2` 23.0, `coin5` 25.0, `coin10` 22.0 (монеты Банка России),
  `card` 85.6 мм (банковская карта, длинная сторона), `a4` 297 мм (длинная сторона листа).
* `auto`: ищет карту/A4 по пропорциям (aspect карты ≈1.586, A4 ≈1.414, допуск 8%), иначе монету — но
  номинал монеты в `auto` неизвестен → мм не считаются, пока не указан `--ref coinN`.
* Деталь — крупнейший контур, отличный от фона (медиана рамки); эталон исключается из маски;
  габариты — по минимальному описанному прямоугольнику (minAreaRect), длинная сторона первая.
* Точность ±5–10% (перспектива); точные размеры — штангенциркулем. В `notes` всегда оговорка.
* `photo_summary_text()` идёт в контекст LLM («габариты ≈ … — попроси подтвердить»); подтверждённые — в params.

PhotoReport:

```json
{
  "file": "/…/photo.jpg",
  "width_px": 1600,
  "height_px": 1200,
  "reference": {"type": "coin10", "found": true, "known_mm": 22.0, "size_px": 110.0},
  "mm_per_px": 0.2,
  "object": {"found": true, "dims_mm": [60.0, 25.0], "angle_deg": 0.0, "width_px": 300.0, "height_px": 125.0},
  "notes": ["Габариты по фото — оценка (±5–10%, зависит от перспективы); точные размеры — штангенциркулем."]
}
```

## 4.3 Справочник стандартных размеров и действие `research`

`engine/revcad_engine/reference.py` — локальный курируемый справочник (без сети): проходные отверстия
ISO 273, метчики, heat-set вставки, DIN 912 / DIN 974, гайки DIN 934, подшипники (608, 624, 6000/6001/…,
6200…6205), кейкапы MX (19.05 / 18.2 / формула / пазы), VESA 75/100, Raspberry Pi 3/4/5,
вентиляторы 80/92/120, трубы 1/2"–1", резьбы ISO 261, эталоны для фото.
Каждая запись: `id, title, brief, data, source, note`.

* `catalog_text()` добавляется в системный промпт — модель всегда видит стандартные числа и источники;
* `search(query, limit=5)` → записи по запросу (CLI `reference`, MCP `lookup_reference`);
* политика интервью: «не знаешь размер — не спрашивай: справочник → знания стандартов → research →
  явное предположение»; найденное значение в `params`, источник — в `assumptions`.

`engine/revcad_engine/websearch.py` — опциональный веб-поиск для действия `research`:
`REVCAD_SEARCH_PROVIDER` = `brave` | `tavily` | `custom`; `REVCAD_SEARCH_API_KEY` — ключ Brave/Tavily;
`REVCAD_SEARCH_URL` — свой JSON-прокси (`GET ?q=…&limit=N` → `{"results":[{title,url,snippet}]}`).
Если не настроено — `search_available()` = False, движок отвечает модели «веб-поиск недоступен»,
и та продолжает со справочником/знаниями.

## 4.4 Чертёж (DrawingReport)

`engine/revcad_engine/drawing.py` — чтение технического чертежа (PNG/JPG/WEBP/TIFF/BMP/HEIC; PDF
конвертируется в PNG в приложении через PDFKit): vision-LLM через CLI-агента с мультимодальной моделью
(`opencode run --file <изображение>`, Claude Code, Gemini) получает изображение и промпт со списком
шаблонов; возвращает JSON: `template`, `params` (мм), `found_dimensions`, `summary`, `unclear`, `notes`.
Движок нормализует параметры через `prepare()`, неизвестное/ошибки кладёт в `unclear`/`notes`.

* Модель для vision: `REVCAD_VISION_MODEL` (например `opencode-go/gemini-4-argon` — проверено вживую),
  иначе модель агента по умолчанию; можно задать `--model` в команде `drawing`.
* Без настроенного CLI-агента чертёж не читается: `analyzed=false` + заметка с подсказкой.
* `drawing_summary_text()` идёт в контекст LLM; политика: размеры с чертежа — источник №0,
  подтверждать у пользователя не нужно (только `unclear`), в `assumptions` — «по чертежу: …».
* `DrawingReport`: `file, width_px, height_px, analyzed, backend, model, template, params,
  found_dimensions, summary, unclear, notes`.

```json
{
  "file": "/…/drawing.png",
  "width_px": 1100,
  "height_px": 700,
  "analyzed": true,
  "backend": "opencode",
  "model": "opencode-go/gemini-4-argon",
  "template": "adapter_plate",
  "params": {"length_mm": 80.0, "width_mm": 60.0, "thickness_mm": 6.0, "hole_diameter_mm": 4.5,
             "hole_spacing_x_mm": 64.0, "hole_spacing_y_mm": 44.0, "corner_radius_mm": 0},
  "found_dimensions": ["80x60x6", "4x Ø4.5 THRU", "64x44"],
  "summary": "Монтажная пластина 80×60×6 с 4 отверстиями Ø4.5",
  "unclear": [],
  "notes": ["все размеры в мм"]
}
```

## 5. Проверки и коды ошибок

| Код | Тип | Когда |
|---|---|---|
| `E_SCHEMA` | error | JSON не прошёл схему |
| `E_JSON` | error | невалидный JSON |
| `E_UNKNOWN_TEMPLATE` | error | шаблона нет в реестре |
| `E_UNKNOWN_PARAM` | error | параметра нет у шаблона |
| `E_MISSING_PARAM` | error | нет обязательного параметра |
| `E_TYPE` | error | неверный тип значения |
| `E_RANGE` | error | значение вне диапазона |
| `E_CONSTRAINT` | error | геометрическое противоречие (отверстие не помещается и т.п.) |
| `W_MIN_WALL` | warning | стенка < 1.2 мм (FDM) |
| `W_SMALL_HOLE` | warning | отверстие < 2.0 мм |

Repair-loop: если LLM вернул невалидный JSON/спеку — движок отправляет модели текст
ошибки и ждёт исправленный JSON (до 2 попыток). Если всё ещё невалидно или не хватает
обязательных параметров — движок сам задаёт следующий недостающий вопрос
(детерминированно, из `ParamDef.question`).

## 6. Контракт «приложение ↔ движок» (CLI)

Запуск: `<python> -m revcad_engine.cli <command> [opts]`, рабочий каталог —
`~/revcad/engine` (или `PYTHONPATH` указывает на него).
Все команды печатают **один** JSON-объект в stdout (UTF-8) и завершаются с кодом 0;
ошибка — в поле `error`.

Общие опции: `--sessions-dir DIR` (default: `$REVCAD_SESSIONS_DIR` или
`~/Library/Application Support/RevCAD/sessions`).
Выбор LLM: `REVCAD_LLM_BACKEND` — `auto` (default), `deepseek`/`api` (встроенный
OpenAI-совместимый API: `DEEPSEEK_API_KEY` или `REVCAD_LLM_API_KEY`,
`REVCAD_LLM_BASE_URL` default `https://api.deepseek.com`, `REVCAD_LLM_MODEL` default
`deepseek-chat`), `opencode|claude|codex|gemini|copilot|cursor|custom` (CLI-агент по
подписке, см. `docs/backends.md`), `none`/`off` (офлайн-интервьюер). В режиме `auto`
берётся API, если задан ключ, иначе первый доступный CLI-агент, иначе офлайн.

### Команды

| Команда | Ответ |
|---|---|
| `templates` | `{"revcad":"1.0","templates":[{id,title,description,params:[{name,label,kind,required,min,max,default,question,hint}]}]}` |
| `backends` | `{"revcad":"1.0","backends":[{id,title,binary,available,verified,description}],"active":"deepseek"\|"opencode"\|…\|null}` (активный бэкенд по логике выбора выше) |
| `reference --query "M3" [--limit 5]` | `{"revcad":"1.0","query":"M3","entries":[{id,title,brief,data,source,note,score}]}` (см. §4.3) |
| `scan --file PATH [--unit auto\|mm\|cm\|m]` | `{"revcad":"1.0","scan":ScanReport}` (см. §4.1) или `{"revcad":"1.0","error":"…"}` |
| `photo --file PATH [--ref auto\|coin1\|coin2\|coin5\|coin10\|card\|a4]` | `{"revcad":"1.0","photo":PhotoReport}` (см. §4.2) или `{"revcad":"1.0","error":"…"}` |
| `drawing --file PATH [--model M]` | `{"revcad":"1.0","drawing":DrawingReport}` (см. §4.4) или `{"revcad":"1.0","error":"…"}` |
| `new --text "<описание>" [--scan PATH] [--scan-unit …] [--photo PATH] [--photo-ref …] [--drawing PATH]` | State |
| `reply --session-id ID --text "<ответ>"` | State |
| `set-params --session-id ID --params '<json-объект>'` | State (частичное обновление params + пересборка) |
| `get --session-id ID` | State |
| `clear --session-id ID` | State — очищает переписку (`messages`, `question`, `error`, внутренний `llm_messages`), сохраняя шаблон, `params`, `assumptions`, `spec`, `artifacts`, `scan`, `photo`; статус пересчитывается: есть модель → `model_ready`; иначе задаётся текущий недостающий вопрос |
| `export --session-id ID --format step\|stl --out PATH` | `{"revcad":"1.0","format":"step","path":"...","bytes":123}` |

### State

```json
{
  "revcad": "1.0",
  "session_id": "8f2c…",
  "status": "asking | model_ready | error",
  "messages": [{"role": "user | assistant", "text": "…"}],
  "question": "текущий вопрос (или null)",
  "template": "bracket | null",
  "params": {"length_mm": 60.0},
  "missing": ["thickness_mm", "hole_diameter_mm"],
  "assumptions": ["…"],
  "spec": { "…PartSpec…" },
  "scan": { "…ScanReport…" },
  "photo": { "…PhotoReport…" },
  "drawing": { "…DrawingReport…" },
  "artifacts": {"step": "/…/part.step", "stl": "/…/part.stl"},
  "checks": [{"code": "W_MIN_WALL", "severity": "warning", "param": "wall_mm", "text": "…"}],
  "volume_cm3": 12.3,
  "mass_g": 15.2,
  "error": null
}
```

`spec` и `artifacts` равны `null`, пока модель не собрана. `checks` — предупреждения и
ошибки последней валидации/сборки (`Issue`).

Файлы сессии: `<sessions-dir>/<session_id>/session.json`, `part.step`, `part.stl`, `spec.json`.

## 7. Слой 2 (v2): контракт для LLM-генерируемого кода (build123d)

Включаем только после стабилизации v1. Если модель пишет код, то по жёсткому шаблону:

```python
# model.py — генерируется LLM, проверяется движком
PARAMS: dict[str, float | int | bool] = {...}   # имена по правилам раздела 3

def build(params: dict):   # -> build123d Part
    ...
```

* Разрешённые импорты: `build123d`, `math`. Запрещены: `os`, `sys`, `subprocess`,
  `socket`, `importlib`, работа с файлами/сетью.
* Запуск — отдельный процесс, таймаут 20 с, лимит памяти, без сети.
* Проверки после запуска: один валидный солид, `volume > 0`, габариты ≤ 2000 мм,
  watertight STL, STEP читается обратно.
* `PARAMS` — только скалярные числа по правилам имён; JSON Schema проверяется до запуска.
