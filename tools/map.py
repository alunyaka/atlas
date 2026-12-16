"""Проекции модели в GitHub Markdown. Запуск из корня — python -m tools.map PATH."""

import argparse
import re
import sys
from collections import defaultdict
from html import escape

from .atlas import AtlasError, load


def label(text):
    """Только текст, без команд Mermaid и управляющих символов."""
    return re.sub(r"[^\w .А-Яа-яЁё,()₽–—+-]", " ", text).strip() or "…"


def cell(text):
    return escape(" ".join(text.split())).replace("|", "&#124;").replace("`", "&#96;")


def project(model):
    """Используем только связи из сценариев, без перебора всех пар emit/on."""
    links = defaultdict(set)
    used = set()
    for case in model["scenarios"].values():
        sources = {}
        for step in case["steps"]:
            module = case["use"][step["instance"]]
            name = step["transition"]
            used.add(f"{module}.{name}")
            if step["via"]:
                edge = model["modules"][module]["transitions"][name]
                links[sources[step["via"]], module].add(edge["on"])
            sources[step["id"]] = module
    return links, used


def overview(model):
    links, used = project(model)
    yield "```mermaid"
    yield "flowchart LR"
    for key, module in model["modules"].items():
        yield f'    m_{key}["{label(module["title"])}"]'
    for (a, b), events in sorted(links.items()):
        yield f'    m_{a} -->|"{", ".join(sorted(events))}"| m_{b}'
    yield "```"
    yield ""
    unused = [f"`{m}.{t}`" for m, mod in model["modules"].items()
              for t in mod["transitions"] if f"{m}.{t}" not in used]
    yield "Переходы без сценария — " + (", ".join(unused) if unused else "нет") + "."


def coverage(model):
    bindings = defaultdict(set)
    for test in model["tests"].values():
        bindings[test["scenario"]].update(test["covers"])
    yield "| Сценарий | Приоритет | Реализовано | С тестом | Без теста |"
    yield "|---|---|---:|---:|---|"
    for key, case in model["scenarios"].items():
        refs = {f"{case['use'][s['instance']]}.{s['transition']}" for s in case["steps"]}
        ready = sum(model["implements"].get(r, {}).get("status") == "done" for r in refs)
        gaps = [f"`{k}`" for k in case["expects"] if k not in bindings[key]]
        yield (f"| [{cell(case['title'])}](#case-{key}) | {case['priority']} "
               f"| {ready}/{len(refs)} | {len(bindings[key])}/{len(case['expects'])} "
               f"| {', '.join(gaps) or '—'} |")


def flow(mod):
    yield "```mermaid"
    yield "flowchart TD"
    for key, node in mod["states"].items():
        shape = {"initial": '(["{}"])', "state": '["{}"]', "final": '[["{}"]]'}[node["kind"]]
        yield f"    s_{key}" + shape.format(label(node["title"]))
    for key, edge in mod["transitions"].items():
        yield f'    s_{edge["source"]} -->|"{key}"| s_{edge["target"]}'
    yield "```"


def sequence(model, case):
    yield "```mermaid"
    yield "sequenceDiagram"
    yield "    autonumber"
    yield "    participant Env as Внешняя среда"
    for alias in case["use"]:
        yield f"    participant a_{alias} as {alias}"
    sources = {}
    for step in case["steps"]:
        alias = step["instance"]
        module = model["modules"][case["use"][alias]]
        edge = module["transitions"][step["transition"]]
        sender = sources.get(step["via"], "Env")
        yield f'    {sender}->>a_{alias}: {edge["on"]} → {step["transition"]}'
        sources[step["id"]] = f"a_{alias}"
    yield "```"


def render(model):
    out = [f"# {cell(model['product']['title'])} · карта модели", "",
           "Сгенерировано из `.atlas`. Стрелки объединяют связи `via` из сценариев. "
           "На них указаны внутренние события.", "", *overview(model), "",
           "## Готовность", "",
           "«Реализовано» считает различные переходы со статусом `done`. "
           "«С тестом» считает ожидания, перечисленные в `covers`. "
           "Данные о прогонах не учитываются.", "", *coverage(model), "",
           "## Модули", "",
           "Скруглённый блок означает начальное состояние, двойная рамка — конечное.", ""]
    for key, mod in model["modules"].items():
        out += [f"### {cell(mod['title'])} · `{key}`", "", *flow(mod), "",
                "| Переход | Триггер | Условие | Реализация |",
                "|---|---|---|---|"]
        for name, edge in mod["transitions"].items():
            b = model["implements"].get(f"{key}.{name}", {})
            trigger = model["triggers"][edge["on"]]["title"]
            status = " ".join(cell(s) for s in (b.get("status"), b.get("handler")) if s)
            out.append(f"| `{name}` | {cell(trigger)} | {cell(edge['when'] or '—')} | {status or '—'} |")
        out.append("")
    out += ["## Сценарии", "", "Стрелка показывает триггер и выбранный переход. "
            "Порядок задан шагами сценария. Внешняя среда включает покупателя, банк и таймеры.", ""]
    for key, case in model["scenarios"].items():
        aliases = ", ".join(f"`{a}` — {cell(model['modules'][m]['title'])}" for a, m in case["use"].items())
        out += [f'<a name="case-{key}"></a>', "", f"### {cell(case['title'])} · `{key}`", "",
                cell(case["given"]), "", aliases, "", *sequence(model, case), "",
                "| Ожидание | Проверка | Привязка |", "|---|---|---|"]
        for check, text in case["expects"].items():
            names = [f"`{t['id']}`" for t in model["tests"].values()
                     if t["scenario"] == key and check in t["covers"]]
            out.append(f"| `{check}` | {cell(text)} | {', '.join(names) or '**Нет теста**'} |")
        out.append("")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description="Собрать карту Atlas в Markdown")
    parser.add_argument("path", help="файл или каталог проекта")
    try:
        sys.stdout.write(render(load(parser.parse_args().path)))
    except AtlasError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
