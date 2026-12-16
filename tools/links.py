"""Статическая проверка ссылок на Python в рабочем дереве без импорта проекта."""

import ast
from functools import cache
from pathlib import Path


def safe_path(name):
    """Проверка исходного пути до нормализации или обращения к диску."""
    return (isinstance(name, str) and name.isprintable() and "\\" not in name and ":" not in name
            and all(part and not part.startswith(".") for part in name.split("/")))


def _file(root, name):
    if not safe_path(name):
        raise ValueError(f"недопустимый путь {name!r}")
    path = root
    for part in name.split("/"):
        path /= part
        if path.is_symlink():
            raise ValueError(f"символьная ссылка в пути {name!r}")
    if not path.is_file():
        raise FileNotFoundError(f"файл {name!r} не найден")
    return path


def _symbols(path):
    """Индексируем функции модуля и методы классов, пропуская вложенные функции."""
    if path.suffix != ".py":
        raise ValueError(f"для проверки обработчика или теста нужен файл .py, получен {path.name!r}")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError(f"не удалось разобрать Python в {path.name!r}") from exc
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    names = set()
    for node in tree.body:
        if isinstance(node, functions):
            names.add(node.name)
        if isinstance(node, ast.ClassDef):
            names.update(f"{node.name}.{child.name}" for child in node.body
                         if isinstance(child, functions))
    return names


def _locations(handler, source):
    """Различаем модуль.функция и модуль.Класс.метод по пути и объявлению."""
    parts = handler.split(".")
    if not all(part.isidentifier() for part in parts):
        raise ValueError(f"некорректное имя обработчика {handler!r}")
    for count in (1, 2):
        if count > len(parts):
            break
        symbol = ".".join(parts[-count:])
        module = "/".join(parts[:-count])
        if not module:
            if source:
                yield source, symbol
            continue
        for path in (module + ".py", module + "/__init__.py"):
            if not source:
                yield path, symbol
            elif source == path or source.endswith("/" + path):
                yield source, symbol


def check_links(model, repo_root):
    """Возвращает все ошибки привязок реализации и pytest за один проход."""
    root = Path(repo_root)
    if root.is_symlink() or not root.is_dir():
        return [f"{root} — нужен корневой каталог репозитория без символьной ссылки"]

    @cache
    def symbols(name):
        return _symbols(_file(root, name))

    def implementation(binding):
        source, handler = binding.get("source"), binding["handler"]
        if source:
            _file(root, source)
        if not handler:
            return
        for name, symbol in _locations(handler, source):
            try:
                if symbol in symbols(name):
                    return
            except FileNotFoundError:
                continue
        location = f" в {source!r}" if source else " в репозитории, уточните source"
        raise ValueError(f"обработчик {handler!r} не найден{location}")

    def test(binding):
        if binding["runner"] != "pytest":
            raise ValueError(f"поддерживается только pytest, указан {binding['runner']!r}")
        file, _, selector = binding["target"].partition("::")
        # Конкретный вариант параметризации проверяет pytest во время сбора.
        symbol, bracket, param = selector.partition("[")
        parts = symbol.split("::")
        if (len(parts) not in (1, 2) or not all(p.isidentifier() for p in parts)
                or (bracket and not param.endswith("]"))):
            raise ValueError(f"ожидался путь.py::[Класс::]функция, получено {binding['target']!r}")
        if ".".join(parts) not in symbols(file):
            raise ValueError(f"не найден тест {binding['target']!r}")

    errors = []
    for kind, check in (("implement", implementation), ("test", test)):
        for key, binding in model[kind + "s"].items():
            try:
                check(binding)
            except (ValueError, OSError) as exc:
                where = f"{key.location}: " if hasattr(key, "location") else ""
                errors.append(f"{where}{kind} {key} — {exc}")
    return errors
