"""Command-line interface for the RevCAD engine.

Every invocation prints exactly one JSON object to stdout (UTF-8) and exits
with code 0; errors are reported in the ``error`` field. Logs go to stderr.

Commands: templates, scan, photo, drawing, reference, backends, new, reply, set-params, clear, get, export.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from . import agent_backends, interview, llm as llm_mod, reference
from .drawing import DrawingError, analyze_drawing
from .photo import PhotoError, analyze_photo
from .scan import ScanError, analyze_scan
from .schema import REVCAD_VERSION, State


class _ArgError(Exception):
    """Raised instead of argparse's SystemExit; rendered as JSON error."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise _ArgError(message)

    def exit(self, status: int = 0, message: str | None = None) -> None:  # type: ignore[override]
        raise _ArgError(message or "ошибка аргументов")


def _add_common(sub: argparse.ArgumentParser) -> None:
    # SUPPRESS keeps a value given before the subcommand unless overridden after.
    sub.add_argument("--sessions-dir", default=argparse.SUPPRESS)


def _build_parser() -> _Parser:
    parser = _Parser(prog="revcad-engine", add_help=False)
    parser.add_argument("--sessions-dir", default=None)
    sub = parser.add_subparsers(dest="command")

    p_templates = sub.add_parser("templates", add_help=False)
    _add_common(p_templates)

    p_scan = sub.add_parser("scan", add_help=False)
    _add_common(p_scan)
    p_scan.add_argument("--file", required=True)
    p_scan.add_argument("--unit", default="auto", choices=("auto", "mm", "cm", "m"))

    p_photo = sub.add_parser("photo", add_help=False)
    _add_common(p_photo)
    p_photo.add_argument("--file", required=True)
    p_photo.add_argument(
        "--ref",
        default="auto",
        choices=("auto", "coin1", "coin2", "coin5", "coin10", "card", "a4"),
    )

    p_drawing = sub.add_parser("drawing", add_help=False)
    _add_common(p_drawing)
    p_drawing.add_argument("--file", required=True)
    p_drawing.add_argument("--model", default=None)

    p_backends = sub.add_parser("backends", add_help=False)
    _add_common(p_backends)

    p_reference = sub.add_parser("reference", add_help=False)
    _add_common(p_reference)
    p_reference.add_argument("--query", required=True)
    p_reference.add_argument("--limit", type=int, default=5)

    p_new = sub.add_parser("new", add_help=False)
    _add_common(p_new)
    p_new.add_argument("--text", required=True)
    p_new.add_argument("--scan", default=None)
    p_new.add_argument(
        "--scan-unit", default="auto", choices=("auto", "mm", "cm", "m")
    )
    p_new.add_argument("--photo", default=None)
    p_new.add_argument(
        "--photo-ref",
        dest="photo_ref",
        default="auto",
        choices=("auto", "coin1", "coin2", "coin5", "coin10", "card", "a4"),
    )
    p_new.add_argument("--drawing", default=None)

    p_reply = sub.add_parser("reply", add_help=False)
    _add_common(p_reply)
    p_reply.add_argument("--session-id", required=True)
    p_reply.add_argument("--text", required=True)

    p_set = sub.add_parser("set-params", add_help=False)
    _add_common(p_set)
    p_set.add_argument("--session-id", required=True)
    p_set.add_argument("--params", required=True)

    p_get = sub.add_parser("get", add_help=False)
    _add_common(p_get)
    p_get.add_argument("--session-id", required=True)

    p_clear = sub.add_parser("clear", add_help=False)
    _add_common(p_clear)
    p_clear.add_argument("--session-id", required=True)

    p_export = sub.add_parser("export", add_help=False)
    _add_common(p_export)
    p_export.add_argument("--session-id", required=True)
    p_export.add_argument("--format", required=True, choices=("step", "stl"))
    p_export.add_argument("--out", required=True)

    return parser


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _state_payload(state: State) -> dict[str, Any]:
    return state.model_dump(mode="json")


def _dispatch(ns: argparse.Namespace) -> dict[str, Any]:
    cmd = getattr(ns, "command", None)
    sessions_dir = getattr(ns, "sessions_dir", None)

    if cmd == "templates":
        return interview.templates_payload()

    if cmd == "scan":
        try:
            report = analyze_scan(ns.file, unit=ns.unit)
        except ScanError as exc:
            return {"revcad": REVCAD_VERSION, "error": str(exc)}
        except Exception as exc:
            return {"revcad": REVCAD_VERSION, "error": str(exc)}
        return {
            "revcad": REVCAD_VERSION,
            "scan": report.model_dump(mode="json"),
        }

    if cmd == "photo":
        try:
            photo_report = analyze_photo(ns.file, reference=ns.ref)
        except PhotoError as exc:
            return {"revcad": REVCAD_VERSION, "error": str(exc)}
        except Exception as exc:
            return {"revcad": REVCAD_VERSION, "error": str(exc)}
        return {
            "revcad": REVCAD_VERSION,
            "photo": photo_report.model_dump(mode="json"),
        }

    if cmd == "drawing":
        try:
            drawing_report = analyze_drawing(ns.file, model=ns.model)
        except DrawingError as exc:
            return {"revcad": REVCAD_VERSION, "error": str(exc)}
        except Exception as exc:
            return {"revcad": REVCAD_VERSION, "error": str(exc)}
        return {
            "revcad": REVCAD_VERSION,
            "drawing": drawing_report.model_dump(mode="json"),
        }

    if cmd == "backends":
        return {
            "revcad": REVCAD_VERSION,
            "backends": agent_backends.available_backends(),
            "active": llm_mod.active_backend_id(),
        }

    if cmd == "reference":
        return {
            "revcad": REVCAD_VERSION,
            "query": ns.query,
            "entries": reference.search(ns.query, limit=ns.limit),
        }

    if cmd == "new":
        return _state_payload(
            interview.create_session(
                sessions_dir,
                ns.text,
                scan=ns.scan,
                scan_unit=ns.scan_unit,
                photo=ns.photo,
                photo_ref=ns.photo_ref,
                drawing=ns.drawing,
            )
        )

    if cmd == "reply":
        return _state_payload(
            interview.reply(sessions_dir, ns.session_id, ns.text)
        )

    if cmd == "set-params":
        try:
            patch = json.loads(ns.params)
        except Exception as exc:
            return {
                "revcad": REVCAD_VERSION,
                "error": f"Поле --params должно быть JSON-объектом: {exc}",
            }
        if not isinstance(patch, dict):
            return {
                "revcad": REVCAD_VERSION,
                "error": "Поле --params должно быть JSON-объектом вида {\"имя\": значение}.",
            }
        return _state_payload(
            interview.set_params(sessions_dir, ns.session_id, patch)
        )

    if cmd == "get":
        return _state_payload(interview.get(sessions_dir, ns.session_id))

    if cmd == "clear":
        return _state_payload(
            interview.clear_session(sessions_dir, ns.session_id)
        )

    if cmd == "export":
        return interview.export(sessions_dir, ns.session_id, ns.format, ns.out)

    return {
        "revcad": REVCAD_VERSION,
        "error": (
            "Не указана команда. Доступны: templates, scan, photo, drawing, "
            "reference, backends, new, reply, set-params, clear, get, export."
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    if any(a in ("-h", "--help") for a in args):
        _emit(
            {
                "revcad": REVCAD_VERSION,
                "error": "Справка: " + " ".join(parser.format_usage().split()),
            }
        )
        return 0
    try:
        ns = parser.parse_args(args)
    except _ArgError as exc:
        _emit(
            {
                "revcad": REVCAD_VERSION,
                "error": f"Ошибка аргументов: {exc}",
            }
        )
        return 0
    except SystemExit as exc:  # pragma: no cover - defensive
        _emit(
            {
                "revcad": REVCAD_VERSION,
                "error": f"Ошибка аргументов: {exc}",
            }
        )
        return 0
    try:
        payload = _dispatch(ns)
    except Exception as exc:  # CLI must always return JSON with code 0
        payload = {
            "revcad": REVCAD_VERSION,
            "error": f"Внутренняя ошибка CLI: {exc}",
        }
    _emit(payload)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
