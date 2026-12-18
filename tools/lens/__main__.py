"""One front door for the read-only scanner, review and delivery commands."""
import argparse
from collections import Counter
import json
import sys

from .core import scan, load, save


def _snapshot(args):
    if getattr(args, "snapshot", None):
        if args.base or args.root or args.staged or args.worktree or args.ref != "HEAD":
            raise ValueError("Для сравнения выберите репозиторий вместо готового снимка")
        doc = load(args.snapshot)
        if doc.get("schema") != "atlas-scan/1" or not all(isinstance(doc.get(k), list) for k in ("nodes", "edges")):
            raise ValueError("Ожидается снимок atlas-scan/1")
        return doc
    return scan(args.repo, args.ref, roots=args.root, profile=args.profile, staged=args.staged,
                worktree=args.worktree, cache=not args.no_cache)


def _open(args, doc):
    from .viewer import serve
    from .changes import diff, impact
    from .delivery import bind, read_model
    base = model = base_model = None
    if args.model:
        model = read_model(args.model) if getattr(args, "snapshot", None) else read_model(
            args.model, repo=args.repo, ref=None if args.worktree else doc["revision"])
    if args.base:
        base = scan(args.repo, args.base, profile=args.profile, roots=args.root, cache=not args.no_cache)
        if args.model:
            base_model = read_model(args.model, repo=args.repo, ref=base["revision"])
        doc["diff"] = diff(base, doc)
        doc["impact"] = impact(base, doc, model=model, base_model=base_model, analysis=doc["diff"])
    if model:
        doc["bindings"] = bind(doc, model, base=base, previous=base_model)
    if args.report:
        doc["report"] = load(args.report)
    serve(doc, None if getattr(args, "snapshot", None) else args.repo, base, args.port)


def run_scan(args):
    if not args.serve and (args.model or args.base or args.report):
        raise ValueError("Для --model, --base и --report используйте scan --serve или view")
    doc = _snapshot(args)
    if args.output:
        save(args.output, doc)
    if args.serve:
        return _open(args, doc)
    if args.json:
        return doc
    totals = Counter(n["kind"] for n in doc["nodes"])
    lines = [f"Atlas · {doc['repo']} · {doc['mode']} {doc['revision'][:12]} · {doc['profile']}",
             "   ".join(f"{key} {count}" for key, count in sorted(totals.items())),
             f"Связей {len(doc['edges'])} · диагностик {len(doc['issues'])} · "
             + ("неполный анализ" if doc["partial"] else "в пределах поддерживаемых форматов")]
    lines.extend(f"  {item['path']} · {item['reason']}" for item in doc["issues"][:8])
    if len(doc["issues"]) > 8:
        lines.append("Все сообщения доступны в --json и на карте.")
    if doc.get("mode") == "commit":
        lines.append("Снимок коммита. Правки рабочей копии не учитываются.")
    if args.output:
        lines.append(f"Снимок сохранён в {args.output}")
    lines.append("Добавьте --serve к команде сканирования, чтобы открыть интерактивную карту.")
    return "\n".join(lines)


def _sources(parser):
    parser.add_argument("--repo", default=".", help="Корень исследуемого проекта")
    parser.add_argument("--ref", default="HEAD", help="Коммит или ветка (по умолчанию HEAD)")
    parser.add_argument("--root", action="append", default=[], help="Область от корня проекта, можно повторять")
    parser.add_argument("--profile", default="default", help="Профиль сборки")
    parser.add_argument("--no-cache", action="store_true", help="Пересобрать без кеша")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--worktree", action="store_true", help="Явно включить локальные файлы, в том числе вне Git")
    modes.add_argument("--staged", action="store_true", help="Только подготовленное дерево индекса")
    parser.add_argument("--port", type=int, default=8318)
    parser.add_argument("--model", help="Модель .atlas для сверки")
    parser.add_argument("--base", help="Базовая ревизия для сравнения на карте")
    parser.add_argument("--report", help="Отчёт plan или release для просмотра")


def _add_json(parser):
    if "--json" not in parser._option_string_actions:
        parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Компактный JSON")
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                _add_json(child)


def parser():
    from . import packages, changes, catalog, delivery
    app = argparse.ArgumentParser(prog="atlas", description="Техническая карта и проверка изменений продукта")
    commands = app.add_subparsers(dest="command", required=True)
    scanner = commands.add_parser("scan", help="Собрать локальный снимок")
    _sources(scanner)
    scanner.add_argument("--output", "-o", help="Сохранить JSON")
    scanner.add_argument("--serve", action="store_true", help="Открыть локальную веб-карту")
    scanner.set_defaults(run=run_scan)
    viewer = commands.add_parser("view", help="Исследовать проект или сохранённый снимок")
    _sources(viewer)
    viewer.add_argument("snapshot", nargs="?", help="Готовый JSON без доступа к исходникам")
    viewer.set_defaults(run=lambda args: _open(args, _snapshot(args)))
    for module in (packages, changes, catalog, delivery):
        module.register(commands)
    _add_json(app)
    app.set_defaults(json=False)
    return app


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = args.run(args)
        code = result.pop("_exit", 0) if isinstance(result, dict) else 0
        if isinstance(result, dict):
            summary = result.pop("_text", None)
            if summary and not args.json:
                result = summary
        if result is not None:
            print(result if isinstance(result, str) else json.dumps(
                result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))
        return code
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, RecursionError, OverflowError) as exc:
        print("Atlas:", str(exc)[:650], file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
