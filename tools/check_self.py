"""Audit Atlas's own example and, optionally, the scope declared by a pull request."""

import argparse
import ast
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from .atlas import AtlasError, load
from .links import check_links, check_python_markers, safe_path
from .service import Problem, parse_files

ROOT = Path(__file__).resolve().parents[1]
DEMO = "examples/atlas/"
INVENTORY = ROOT / "docs/atlas-inventory.json"


def text(value):
    return isinstance(value, str) and bool(value.strip())


def _test_modules(root, pattern):
    """Parse test declarations without importing test code or its dependencies."""
    root = Path(root)
    folder = root / "tests"
    if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("Нужен каталог tests без символьных ссылок.")
    for path in sorted(folder.glob(pattern)):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{path} — нужен обычный файл тестов без символьных ссылок.")
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (ValueError, SyntaxError, RecursionError) as exc:
            raise ValueError(f"{path} — не удалось разобрать файл тестов.") from exc
        yield path, tree


def unittest_methods(root=ROOT):
    """Read the demo's test declarations without importing its test suite."""
    classes = {}
    for path, tree in _test_modules(root, "test_*.py"):
        imports = {}
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name.split(".")[0]
                    imports[alias.asname or name] = alias.name if alias.asname else name
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    imports[alias.asname or alias.name] = f"{node.module}.{alias.name}"
            elif isinstance(node, ast.ClassDef):
                name = f"{path.stem}.{node.name}"
                if name in classes:
                    raise ValueError(f"{path} — повторное объявление класса {node.name}.")
                bases = set()
                for base in node.bases:
                    first, dot, rest = ast.unparse(base).partition(".")
                    bases.add(imports.get(first, f"{path.stem}.{first}") + dot + rest)
                classes[name] = (bases, node)

    # Several modules derive from test_company.CompanyCase. Resolve these
    # independently of file order. CI also checks actual unittest discovery.
    cases = {"unittest.TestCase", "unittest.case.TestCase", "unittest.IsolatedAsyncioTestCase"}
    while children := {name for name, (bases, _) in classes.items() if bases & cases} - cases:
        cases.update(children)
    methods = Counter()
    for name, (_, node) in classes.items():
        if name not in cases:
            continue
        module, cls = name.rsplit(".", 1)
        for method in node.body:
            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith("test"):
                key = f"tests/{module}.py::{cls}::{method.name}"
                methods[key] += 1
                if methods[key] > 1:
                    raise ValueError(f"{key} — повторное объявление метода.")
    if not methods:
        raise ValueError("В tests/test_*.py не найдено ни одного метода unittest.")
    return methods


# New standalone browser checks use verify_*. These older entry points predate
# the naming convention. Setup, shared assertions and runners are not cases.
_LEGACY_BROWSER_CASES = {
    "browser_architecture": {"verify"},
    "browser_company": {"check_trace", "check_commit", "check_guest"},
    "browser_features": {"check"},  # guest branch. Owner delegates to browser_journeys.
    "browser_journeys": {"filter_code", "inspect_test_path", "compare_assertions",
                         "read_annotation", "switch_language", "compare_versions"},
    "browser_pipeline": {"run"},
    "browser_settings": {"check"},
    "browser_smoke": {"check_viewport", "check_navigation"},
}


def browser_entrypoints(root=ROOT):
    """Discover one case per declared function, regardless of viewports and parameters."""
    cases = Counter()
    for path, tree in _test_modules(root, "browser_*.py"):
        functions = Counter(
            node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        )
        names = _LEGACY_BROWSER_CASES.get(path.stem, set()) | {
            name for name in functions if name.startswith("verify_")
        }
        if not names:
            raise ValueError(f"{path} — нет самостоятельной проверки Playwright с префиксом verify_.")
        for name in sorted(names):
            if not functions[name]:
                raise ValueError(f"{path} — не найдена проверка Playwright {name}.")
            if functions[name] != 1:
                raise ValueError(f"{path} — повторное объявление проверки Playwright {name}.")
            cases[f"tests/{path.name}::{name}"] += 1
    return cases


def check_test_catalog(model, root=ROOT):
    """Require one binding per test entry point only in the current self-demo."""
    try:
        expected = {"unittest": unittest_methods(root), "playwright": browser_entrypoints(root)}
    except (OSError, ValueError) as exc:
        return [str(exc)]
    errors = []
    linked = {runner: Counter() for runner in expected}
    for ref, test in model["tests"].items():
        if test.get("level") not in ("unit", "integration", "e2e"):
            errors.append(f"{ref} — укажите уровень проверки unit, integration или e2e.")
        marker = test.get("marker")
        if not marker:
            errors.append(f"{ref} — нет маркера с диапазоном строк.")
            continue
        path, symbol = marker["path"], marker["symbol"]
        runner = test.get("runner")
        if runner not in ("unittest", "playwright"):
            errors.append(f"{ref} — проверьте runner и маркер {path}::{symbol}.")
            continue
        linked[runner][f"{path}::{symbol}"] += 1
    for runner, names in expected.items():
        references = linked[runner]
        for key in sorted(names - references):
            errors.append(f"{key} — нет привязки в модели для {runner}.")
        for key in sorted(references - names):
            if key in names:
                errors.append(f"{key} — повторная привязка в наборе {runner}.")
            else:
                errors.append(f"{key} — в наборе {runner} нет такой проверки.")
    return errors


def check_inventory(inventory, model, root=ROOT):
    """The denominator is the reviewed list, never a guess at all product features."""
    if not isinstance(inventory, dict) or not text(inventory.get("scope")) or not re.fullmatch(
        "[0-9a-f]{40}", str(inventory.get("revision"))
    ):
        return ["Укажите границы сверки и полный SHA в перечне функций."]
    entries = inventory.get("features")
    if not isinstance(entries, list) or not entries:
        return ["Перечень функций пуст."]
    errors = []
    ids, linked, symbols = set(), set(), {}
    for entry in entries:
        if not isinstance(entry, dict) or not text(entry.get("id")):
            errors.append("У функции отсутствует ID.")
            continue
        key = entry["id"]
        if key in ids or not text(entry.get("title")):
            errors.append(f"{key} — повтор ID или пустое название.")
        ids.add(key)
        paths = entry.get("sources")
        if not isinstance(paths, list) or not paths:
            errors.append(f"{key} — нет источников.")
        else:
            for source in paths:
                name, separator, handler = source.partition("::") if text(source) else ("", "", "")
                if not safe_path(name) or (separator and not handler):
                    errors.append(f"{key} — проверьте источник {source!r}.")
                else:
                    symbols[f"{key} · {source}"] = {"source": name, "handler": handler}
        required = entry.get("requirements")
        if not required and text(entry.get("gap")):
            continue
        if not isinstance(required, list) or not required or not all(map(text, required)) or entry.get("gap"):
            errors.append(f"{key} — нужны ID требований либо причина пробела.")
            continue
        for ref in required:
            linked.add(ref)
            if ref not in model["requirements"]:
                errors.append(f"{key} — в модели отсутствует требование {ref}.")
    for ref in sorted(model["requirements"].keys() - linked):
        errors.append(f"{ref} — требование отсутствует в перечне функций.")
    return errors + check_links({"implements": symbols, "tests": {}}, root)


def evidence(model, key):
    """Include the requirement's paths and bindings, excluding unrelated changes."""
    rule = model["requirements"].get(key)
    if not rule:
        return None
    cases = {s: model["scenarios"][s] for s in rule["scenarios"]}
    refs = set(rule["transitions"])
    for case in cases.values():
        refs.update(f'{case["use"][s["instance"]]}.{s["transition"]}' for s in case["steps"])
    edges, handlers, calls = {}, {}, {}
    for ref in refs:
        module, edge = ref.split(".")
        edges[ref] = model["modules"][module]["transitions"][edge]
        for name in edges[ref].get("path", []):
            calls[name] = model["connections"][name]
        handlers[ref] = model["implements"].get(ref)
    # A shared component's complete file list is not evidence for every
    # transition that visits it. The exact source is part of each handler.
    tests = {k: v for k, v in model["tests"].items() if v["scenario"] in cases}
    return rule, cases, edges, handlers, calls, tests


def check_change(body, paths, before, model):
    """Verify PR metadata against model content. Appropriateness still needs review."""
    if not any(p.startswith(("web/", "tools/", DEMO)) or p in ("Dockerfile", "requirements.txt")
               for p in paths):
        return []
    visible = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    values = re.findall(r"^Atlas-Requirements:[ \t]*(.*)$", visible, re.M)
    maintenance = re.findall(r"^Atlas-Maintenance:[ \t]*(.*)$", visible, re.M)
    ids = {key for value in values for key in re.split(r"[,\s]+", value) if key}
    if not ids and any(map(text, maintenance)):
        return []
    if not ids:
        return ["Укажите Atlas-Requirements с ID требований или Atlas-Maintenance с причиной."]
    errors = []
    for key in sorted(ids):
        if key not in model["requirements"]:
            errors.append(f"В PR указан неизвестный ID {key}.")
        elif not any(p.startswith(DEMO) and p.endswith(".atlas") for p in paths) or (
            evidence(before, key) == evidence(model, key)
        ):
            errors.append(f"{key} — в PR нет связанного изменения .atlas.")
    return errors


def check_pull_request(event, model):
    base = event["pull_request"]["base"]["sha"]
    if not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("Нужен полный SHA базовой версии PR.")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30).decode("utf-8")

    paths = git("diff", "--name-only", "--no-renames", "-z", base, "HEAD").split("\0")
    prefix = f"{base}:{DEMO[:-1]}"
    files = {
        name: git("show", prefix + "/" + name)
        for name in git("ls-tree", "-r", "--name-only", "-z", prefix).split("\0")
        if name == "atlas.project.json" or name.endswith(".atlas")
    }
    before, _ = parse_files(files)
    return check_change(event["pull_request"].get("body") or "", paths, before, model)


def main():
    parser = argparse.ArgumentParser(description="Сверить функции и маркеры «Самого Atlas»")
    parser.add_argument("--event", type=Path, help="Событие pull_request из GitHub Actions")
    parser.add_argument("--list", action="store_true", help="Показать функции, источники и пробелы")
    args = parser.parse_args()
    try:
        model = load(ROOT / DEMO)
        inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
        errors = check_inventory(inventory, model) + check_links(model, ROOT) + check_python_markers(model, ROOT)
        errors.extend(check_test_catalog(model))
        if args.event:
            errors.extend(check_pull_request(json.loads(args.event.read_text(encoding="utf-8")), model))
    except (OSError, ValueError, KeyError, AtlasError, Problem, subprocess.SubprocessError) as exc:
        errors = [str(exc)]
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    entries = inventory["features"]
    print(inventory["scope"], inventory["revision"])
    print(f'Связаны с требованиями {sum(bool(e.get("requirements")) for e in entries)} из {len(entries)} функций перечня.')
    counts = Counter(test["runner"] for test in model["tests"].values())
    print(f'Сверены привязки {counts["unittest"]} методов unittest и {counts["playwright"]} браузерных проверок. '
          "Тесты не запускались.")
    for entry in entries:
        if args.list or entry.get("gap"):
            result = entry.get("gap") or ", ".join(entry["requirements"])
            print(f'{entry["id"]} · {entry["title"]} — {result}')
            if args.list:
                print("   ", ", ".join(entry["sources"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
