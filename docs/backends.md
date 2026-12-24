# RevCAD — LLM-бэкенды и MCP-подключение

Три способа подключить ИИ к RevCAD:

| Способ | Что нужно | Когда выбирать |
|---|---|---|
| Встроенный API (OpenAI-compatible) | `DEEPSEEK_API_KEY` (или `REVCAD_LLM_API_KEY`) | есть API-ключ; предсказуемо и дёшево |
| CLI-агент «по подписке» | установленный CLI + вход в аккаунт; `REVCAD_LLM_BACKEND=opencode\|claude\|codex\|gemini\|copilot\|cursor\|custom` | у пользователя уже куплена подписка (OpenCode Go, Claude Pro/Max, ChatGPT Plus, Google, Copilot, Cursor) |
| MCP-сервер RevCAD | `opencode mcp add revcad ...` | работать из чата агента (OpenCode / Claude Code / Codex / …): агент сам вызывает инструменты RevCAD |

## 1. Выбор бэкенда

Порядок выбора: `REVCAD_LLM_BACKEND` (по умолчанию `auto`).

* `auto` — первый доступный CLI в порядке: `opencode → claude → codex → gemini → copilot → cursor → custom`;
* конкретный id — только он (если не найден — офлайн-интервьюер);
* `none` / `off` — всегда офлайн-интервьюер (без сети).

Переменные окружения:

| Переменная | Назначение |
|---|---|
| `REVCAD_LLM_BACKEND` | выбор бэкенда (см. выше) |
| `REVCAD_AGENT_MODEL` | переопределить модель CLI (например `opencode-go/deepseek-v4.1-flash`) |
| `REVCAD_AGENT_TIMEOUT` | таймаут CLI в секундах (по умолчанию 240) |
| `REVCAD_AGENT_CMD` | своя команда для `custom`: `mycli --json --prompt {prompt}` (или промпт уйдёт в stdin, если плейсхолдера нет) |
| `REVCAD_AGENT_PARSER` | парсер вывода для `custom`: `text` \| `opencode_json` \| `claude_json` \| `gemini_json` |
| `REVCAD_AGENT_CWD` | рабочий каталог CLI (по умолчанию `~/Library/Application Support/RevCAD/agent-cwd`) |

### Пресеты CLI-агентов

| id | команда | парсер | verified |
|---|---|---|---|
| `opencode` | `opencode run --standalone --archived --format json [-m MODEL] <prompt>` | JSONL-события, `type=="text"` → `part.text` | **да**, вживую на этой машине (OpenCode v2.6.7) |
| `claude` | `claude -p <prompt> --output-format json [--model MODEL]` | JSON, поле `result` | нет (best-effort) |
| `codex` | `codex exec --skip-git-repo-check [--model MODEL] <prompt>` | текст stdout | нет (best-effort) |
| `gemini` | `gemini -p <prompt> --output-format json [--model MODEL]` | JSON, `response`/`result` | нет (best-effort) |
| `copilot` | `copilot -p <prompt> [--model MODEL]` | текст stdout | нет (best-effort) |
| `cursor` | `cursor-agent -p <prompt> --output-format json [--model MODEL]` | JSON, `result` | нет (best-effort) |
| `custom` | `REVCAD_AGENT_CMD` | `REVCAD_AGENT_PARSER` | — |

Как это работает: сообщения диалога (system + история + реплика пользователя) склеиваются в один
промпт (`agent_backends.build_prompt`), CLI запускается без `--auto` (агент не может выполнять
действия без подтверждения), из вывода извлекается текст, который движок парсит как `LLMResponse`
(с repair-loop, как для API-режима). В v2 (LLM-код build123d) сюда же добавится sandbox-исполнение.

## 2. RevCAD как MCP-сервер

Запуск (stdio): `<python> -m revcad_engine.mcp_server` (из каталога `engine/` или с `PYTHONPATH`).

Инструменты (префикс в OpenCode: `revcad_`):

| tool | что делает |
|---|---|
| `list_templates` | реестр шаблонов v1 и их параметры |
| `lookup_reference(query, limit)` | стандартные размеры из справочника (крепёж, подшипники, кейкапы, VESA, …) с источником |
| `analyze_scan(file, unit="auto")` | размеры по скану (STL/OBJ/PLY/GLB): `dims_sorted_mm`, объём, `watertight`, сводка |
| `validate_part(template, params)` | проверка PartSpec без сборки: missing / errors / warnings |
| `build_part(template, params, assumptions, out_dir)` | сборка B-rep → STEP + STL + `spec.json`, объём/масса/предупреждения |

Подключение к OpenCode (глобально):

```sh
opencode mcp add revcad --global \
  --env PYTHONPATH=/Users/vadim/revcad/engine \
  -- /Users/vadim/revcad/.venv/bin/python -m revcad_engine.mcp_server
opencode mcp list
```

Или в `opencode.json(c)`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "revcad": {
        "type": "local",
        "command": ["/Users/vadim/revcad/.venv/bin/python", "-m", "revcad_engine.mcp_server"],
        "cwd": "/Users/vadim/revcad/engine"
      }
    }
  }
}
```

Пример запроса в чате OpenCode: «Нужен уголок 60×25×4 мм под винты M3 — сделай STEP для печати».
Агент вызовет `revcad_list_templates`, уточнит размеры, `revcad_build_part` и вернёт пути STEP/STL.
