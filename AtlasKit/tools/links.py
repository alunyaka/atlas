"""Статическая проверка маркеров и обработчиков Python, JS и shell без исполнения кода проекта."""

import ast
import re
from urllib.parse import quote
from functools import cache
from pathlib import Path


def safe_path(name):
    """Проверка исходного пути до нормализации или обращения к диску."""
    return (
        isinstance(name, str)
        and name.isprintable()
        and "\\" not in name
        and ":" not in name
        and all(part and not part.startswith(".") for part in name.split("/"))
    )


def marker(value):
    """A marker is language independent. Lines are 1-based and inclusive."""
    path, sep, rest = value.partition("::")
    symbol, dash, span = rest.rpartition(" - ")
    if not sep or not dash or not safe_path(path) or path.strip() != path:
        raise ValueError("ожидается относительный путь::функция или класс - начало:конец")
    if not symbol.strip() or symbol != symbol.strip() or not symbol.isprintable():
        raise ValueError("укажите функцию или класс")
    if not re.fullmatch(r"[1-9][0-9]{0,8}:[1-9][0-9]{0,8}", span):
        raise ValueError("укажите две положительные строки через двоеточие")
    start, end = map(int, span.split(":"))
    if start > end:
        raise ValueError("последняя строка раньше первой")
    return {"path": path, "symbol": symbol, "start": start, "end": end}


def permalink(web, provider, sha, location):
    path = quote(location["path"], safe="/")
    a, b = location["start"], location["end"]
    prefix, second = ("/-/blob/", "-") if provider == "gitlab" else ("/blob/", "-L")
    return f"{web}{prefix}{sha}/{path}#L{a}" + (f"{second}{b}" if a != b else "")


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


def _python_symbols(path):
    """Индексируем функции модуля и методы классов, пропуская вложенные функции."""
    if path.suffix != ".py":
        raise ValueError(f"для проверки обработчика или теста нужен файл .py, получен {path.name!r}")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError(f"не удалось разобрать Python в {path.name!r}") from exc
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    names = {}

    def record(name, node):
        names.setdefault(name, []).append((node.lineno, node.end_lineno))

    for node in tree.body:
        if isinstance(node, functions):
            record(node.name, node)
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, functions):
                    record(f"{node.name}.{child.name}", child)
    return names


def check_python_markers(model, repo_root):
    """Строгий контракт «Самого Atlas». Каждый маркер точно охватывает одну функцию или метод."""
    root = Path(repo_root)
    if root.is_symlink() or not root.is_dir():
        return [f"{root} — нужен корневой каталог репозитория без символьной ссылки"]

    @cache
    def ranges(name):
        return _python_symbols(_file(root, name))

    errors, seen = [], set()
    for ref, binding in model["tests"].items():
        try:
            if not (loc := binding.get("marker")):
                raise ValueError("нужен маркер с диапазоном строк")
            path, symbol = loc["path"], loc["symbol"]
            parts = symbol.split("::")
            if Path(path).parent != Path("tests") or len(parts) > 2 or not all(p.isidentifier() for p in parts):
                raise ValueError("ожидается tests/файл.py::[Класс::]функция")
            if (path, symbol) in seen:
                raise ValueError(f"повторный маркер {path}::{symbol}")
            seen.add((path, symbol))
            actual = ranges(path).get(".".join(parts), [])
            if actual != [(loc["start"], loc["end"])]:
                raise ValueError(f"проверьте диапазон {path}::{symbol}, найдено в исходнике {actual}")
        except (ValueError, OSError) as exc:
            errors.append(f"test {ref} — {exc}")
    return errors


_JS_TOKEN = re.compile(
    r"""(?P<skip>\s+|//[^\n]*|/\*.*?\*/)|(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|[\w$]+|.""",
    re.DOTALL,
)
_JS_TEMPLATE = re.compile(r"(?:\\.|[^\\`$]|\$(?!\{))*(\$\{|`)", re.DOTALL)
_JS_REGEXP = re.compile(r"/(?:\\[^\n]|\[(?:\\[^\n]|[^\]\\\n])*\]|[^/\\[\n])+/[a-z]*")
_JS_DECLARATION = re.compile(r"(?:export (?:default )?)?(?:async )?function ((?:[^\W\d]|\$)[\w$]*) \( \)")
# В начале выражения / открывает регулярное выражение, после операнда обычно означает деление.
_JS_EXPRESSION = set("([{=,:;!?&|<>^~%+-*/") | {
    "", "return", "throw", "case", "yield", "await", "typeof", "void", "new",
}


def _js_symbols(path):
    """Имена верхнеуровневых [export [default]] [async] function в модулях JS.

    Узкая лексическая проверка. Стрелки, выражения, методы и вложенные функции
    не считаем объявлениями. Синтаксис модуля целиком здесь не проверяется.
    """
    return {name for name, *_ in javascript_spans(path.read_text(encoding="utf-8-sig"), path.name)}


def javascript_spans(text, name):
    """Return top-level function names and [declaration, body, end) character offsets."""
    invalid = f"не удалось разобрать JavaScript в {name!r}"
    closers = {"(": ")", "[": "]", "{": "}", "`": "`"}
    stack, header, spans = [], [], []
    active = None
    declaration = 0
    i = last_end = 0
    last = ""
    while i < len(text):
        if stack and stack[-1] == "`":
            # Внутри интерполяции могут быть строки, функции и другие шаблоны.
            part = _JS_TEMPLATE.match(text, i)
            if not part:
                raise ValueError(invalid)
            if part[1] == "${":
                stack.append("}")
                last = "{"
            else:
                stack.pop()
                last = "literal"
            i = last_end = part.end()
            continue

        start = i
        token = _JS_TOKEN.match(text, start)
        i = token.end()
        if token.lastgroup == "skip":
            continue
        value = token[0]
        if value in ("'", '"') or text.startswith("/*", start):
            raise ValueError(invalid)
        if value == "/" and last in _JS_EXPRESSION:
            pattern = _JS_REGEXP.match(text, start)
            if not pattern:
                raise ValueError(invalid)
            i, value = pattern.end(), "literal"
        elif token.lastgroup == "string":
            value = "literal"

        outer = not stack
        if value in closers:
            stack.append(closers[value])
        elif value in (")", "]", "}"):
            if not stack or stack.pop() != value:
                raise ValueError(invalid)
            outer = not stack
        if outer:
            # В заголовке сохраняем скобки, опуская параметры и вложенный код.
            new_statement = value in ("export", "async", "function") and last not in _JS_EXPRESSION
            if (header and header[-1] in (";", "}")) or (new_statement and "\n" in text[last_end:start]):
                header.clear()
            if value == "{" and (match := _JS_DECLARATION.fullmatch(" ".join(header))):
                active = (match[1], declaration, start)
            if value == "}" and active:
                spans.append((*active, i))
                active = None
            if not header:
                declaration = start
            header.append(value)
        last, last_end = value, i
    if stack:
        raise ValueError(invalid)
    return spans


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
    """Возвращает все ошибки привязок реализации и тестов за один проход."""
    root = Path(repo_root)
    if root.is_symlink() or not root.is_dir():
        return [f"{root} — нужен корневой каталог репозитория без символьной ссылки"]

    @cache
    def symbols(name):
        return _python_symbols(_file(root, name))

    @cache
    def javascript(name):
        return _js_symbols(_file(root, name))

    @cache
    def shell(name):
        # Match the documented, line-based POSIX convention. Never source project files.
        script = _file(root, name).read_text(encoding="utf-8-sig")
        return set(re.findall(r"^([a-zA-Z_][a-zA-Z0-9_]*)[ \t]*\([ \t]*\)[ \t]*\{[ \t]*$", script, re.M))

    def implementation(binding):
        source, handler = binding.get("source"), binding["handler"]
        if source:
            _file(root, source)
        if not handler:
            return
        if source and source.endswith(".sh"):
            if handler not in shell(source):
                raise ValueError(f"нет объявления shell-функции {handler!r} в {source!r}")
            return
        if source and source.endswith(".js"):
            if handler not in javascript(source):
                raise ValueError(f"нет объявления function {handler!r} верхнего уровня в {source!r}")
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
        if loc := binding.get("marker"):
            file = _file(root, loc["path"])
            length = len(file.read_bytes().splitlines())
            if loc["end"] > length:
                raise ValueError(f"{loc['path']} содержит {length} строк, запрошена {loc['end']}")
            return
        if binding["runner"] != "pytest":
            raise ValueError(f"поддерживается только pytest, указан {binding['runner']!r}")
        file, _, selector = binding["target"].partition("::")
        # Конкретный вариант параметризации проверяет pytest во время сбора.
        symbol, bracket, param = selector.partition("[")
        parts = symbol.split("::")
        if (
            len(parts) not in (1, 2)
            or not all(p.isidentifier() for p in parts)
            or (bracket and not param.endswith("]"))
        ):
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
