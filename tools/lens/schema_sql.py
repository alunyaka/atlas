"""Static SQLite subset. Never open a database or pass project text to a driver."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath


_TOKEN = re.compile(
    r"(?P<space>\s+|--[^\n]*|/\*.*?\*/)"
    r"|(?P<string>'(?:[^']|'')*')"
    r'|(?P<quoted>"(?:[^"]|"")*"|\x60(?:[^\x60]|\x60\x60)*\x60|\[[^\]]*\])'
    r"|(?P<name>[^\W\d][\w$]*)|(?P<number>\d+(?:\.\d+)?)|(?P<other>.)",
    re.S,
)
_VERSION = re.compile(r"^[vV]?(\d{1,18})(?:[._-].*)?\.sql$", re.I)
_DIALECT = re.compile(r"^\s*--\s*(?:atlas[: ]+)?dialect\s*[:= ]\s*([\w-]+)", re.I | re.M)
_DDL = {"CREATE", "ALTER", "DROP"}


class Unsupported(ValueError):
    """Safe, fixed diagnostic without SQL values."""


@dataclass(frozen=True)
class Token:
    text: str
    line: int
    kind: str

    @property
    def key(self):
        return self.text.upper() if self.kind == "name" else self.text if self.kind == "other" else ""

    @property
    def name(self):
        if self.kind == "name":
            return self.text
        if self.kind == "quoted" and len(self.text) > 2:
            return self.text[1:-1].replace(self.text[0] * 2, self.text[0])
        raise Unsupported("Ожидалось имя объекта SQLite")


def _statements(text, line):
    statement = []
    depth = 0
    for match in _TOKEN.finditer(text):
        raw, kind = match.group(), match.lastgroup
        tok = Token(raw, line, kind)
        line += raw.count("\n")
        if kind == "space":
            continue
        if kind == "other" and (raw in "'\"\x60[" or text.startswith("/*", match.start())):
            raise Unsupported("Незакрытая строка или комментарий SQL")
        if raw == ";":
            if depth:
                raise Unsupported("Незакрытая скобка SQL")
            if statement:
                yield statement
                statement = []
        else:
            if len(statement) >= 100000:
                raise Unsupported("Оператор SQL слишком велик для статического разбора")
            depth += (raw == "(") - (raw == ")")
            if depth < 0:
                raise Unsupported("Лишняя скобка SQL")
            statement.append(tok)
    if depth:
        raise Unsupported("Незакрытая скобка SQL")
    if statement:
        yield statement


def _digest(tokens):
    # Preserve semantics of literals without retaining their contents in reports.
    parts = [(t.kind, t.key or t.text) for t in tokens]
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def _items(tokens):
    if not tokens or tokens[0].key != "(" or tokens[-1].key != ")":
        raise Unsupported("Ожидался список в скобках")
    start, depth = 1, 0
    for i, token in enumerate(tokens[1:-1], 1):
        depth += (token.key == "(") - (token.key == ")")
        if token.key == "," and depth == 0:
            yield tokens[start:i]
            start = i + 1
    yield tokens[start:-1]


def _identifier(tokens, offset):
    if len(tokens) > offset + 1 and tokens[offset + 1].key == ".":
        if tokens[offset].name.lower() != "main":
            raise Unsupported("Внешняя схема SQL не сопоставлена")
        offset += 2
    return tokens[offset].name, offset + 1


def _targets(tokens):
    """Static relation references only. Never promote a name in a literal to a table."""
    keys = [t.key for t in tokens]
    first = keys[0]
    if first not in {"SELECT", "UPDATE", "REPLACE", "INSERT", "DELETE"}:
        raise Unsupported("Конструкция SQL вне статического подмножества")
    write = None
    if first == "DELETE" and keys[1:2] == ["FROM"]:
        write = 2
    elif first in ("INSERT", "REPLACE") and "INTO" in keys:
        write = keys.index("INTO") + 1
    elif first == "UPDATE":
        write = 3 if keys[1:2] == ["OR"] else 1
    elif first != "SELECT":
        raise Unsupported("Не определена цель записи SQL")
    if write is not None:
        yield "writes", _identifier(tokens, write)[0]
    in_from = set()
    depth = 0
    for i, key in enumerate(keys):
        if key == "(":
            depth += 1
        if key == ")":
            in_from.discard(depth)
            depth -= 1
        if key in {"WHERE", "GROUP", "ORDER", "LIMIT", "ON", "SET", "RETURNING", "UNION"}:
            in_from.discard(depth)
        if key in {"FROM", "JOIN"} or key == "," and depth in in_from:
            if i + 1 == write:
                continue
            in_from.add(depth)
            if keys[i + 1:i + 3] == ["(", "SELECT"]:
                continue
            name, end = _identifier(tokens, i + 1)
            if keys[end:end + 1] == ["("]:
                raise Unsupported("Табличная функция SQL не сопоставлена")
            yield "reads", name


@dataclass
class Entity:
    id: str
    kind: str
    name: str
    path: str
    line: int
    props: dict
    history: list = field(default_factory=list)
    children: dict = field(default_factory=dict)


class Schema:
    """One ordered chain. A missing predecessor prevents subsequent replay."""

    def __init__(self, scope, graph):
        self.scope = scope
        self.graph = graph
        self.tables = {}
        self.indexes = {}
        self.used = set()
        self.unknown = False
        self.path = ""
        self.migration = None
        self.operations = []

    def record(self, action, item):
        event = {"action": action, "name": item.name, "path": self.path, "line": item.line}
        if self.migration:
            event["migration"] = self.migration["id"]
        item.history.append(event)
        self.operations.append(dict(event, kind=item.kind, target=item.id))

    def add(self, kind, name, token, parent=None, **props):
        group = self.tables if kind == "table" else parent.children
        key = name.lower()
        # Tables and indexes share a namespace in SQLite. A column may have
        # the same name as an index, so use separate keys within the table.
        duplicate = key in group if kind == "column" else key in self.tables or key in self.indexes
        if duplicate:
            raise Unsupported("Повторное объявление объекта SQLite")
        stem = f"{kind}:{parent.id if parent else self.scope}::{key}"
        identity = stem if stem not in self.used else f"{stem}@{self.path}:{len(self.operations)}"
        self.used.add(identity)
        item = Entity(identity, kind, name, self.path, token.line, props)
        group[("index", key) if kind == "index" else key] = item
        if kind == "index":
            self.indexes[key] = parent
        self.record("creates", item)
        return item

    @staticmethod
    def column(spec):
        if any(t.key in {"SERIAL", "BIGSERIAL", "AUTO_INCREMENT", "IDENTITY", "ENUM"} for t in spec[1:]):
            raise Unsupported("Тип данных или ограничение другого диалекта SQL")
        return spec[0].name, spec[0], _digest(spec[1:])

    def apply(self, tokens):
        keys = [t.key for t in tokens]
        pos = 1
        verb = keys[0]
        unique = keys[1:2] == ["UNIQUE"]
        if unique:
            pos += 1
        kind = keys[pos]
        pos += 1
        if kind not in ("TABLE", "INDEX") or unique and (kind, verb) != ("INDEX", "CREATE"):
            raise Unsupported("Неподдерживаемый DDL SQLite")
        if keys[pos] == "IF":
            if not self.unknown:
                self.graph.issue(self.path, "Условный DDL SQLite, применимость неизвестна", code="sql")
            self.unknown = True
            if verb != "CREATE" or keys[pos:pos + 3] != ["IF", "NOT", "EXISTS"]:
                return
            pos += 3
        name, pos = _identifier(tokens, pos)
        key = name.lower()
        if verb == "CREATE" and kind == "TABLE":
            end = len(keys)
            if keys[-2:] == ["WITHOUT", "ROWID"]:
                end -= 2
            elif keys[-1] == "STRICT":
                end -= 1
            fields = [self.column(spec) for spec in _items(tokens[pos:end])
                      if spec[0].key not in {"CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN"}]
            if not fields or len({col.lower() for col, _, _ in fields}) != len(fields):
                raise Unsupported("Колонки SQLite отсутствуют или повторяются")
            table = self.add("table", name, tokens[0], definition=_digest(tokens[pos:]))
            for column, tok, definition in fields:
                self.add("column", column, tok, table, definition=definition)
            return
        if verb == "CREATE" and kind == "INDEX" and keys[pos] == "ON":
            target, pos = _identifier(tokens, pos + 1)
            table = self.tables[target.lower()]
            columns = []
            for spec in _items(tokens[pos:]):
                if [t.key for t in spec[1:]] not in ([], ["ASC"], ["DESC"]):
                    raise Unsupported("Индекс по выражению не поддержан")
                columns.append(table.children[spec[0].name.lower()].name)
            self.add("index", name, tokens[0], table, columns=columns, unique=unique,
                     definition=_digest(tokens[pos:]))
            return
        if verb == "DROP" and pos == len(keys):
            if kind == "INDEX":
                removed = self.indexes.pop(key).children.pop(("index", key))
            else:
                removed = self.tables.pop(key)
                for child in removed.children.values():
                    if child.kind == "index":
                        self.indexes.pop(child.name.lower())
            removed.line = tokens[0].line
            self.record("drops", removed)
            return
        if verb != "ALTER" or kind != "TABLE":
            raise Unsupported("Неподдерживаемая операция SQLite")
        table = self.tables[key]
        operation = keys[pos]
        pos += 1
        if keys[pos] == "COLUMN":
            pos += 1
        if operation == "ADD":
            column, tok, definition = self.column(tokens[pos:])
            self.add("column", column, tok, table, definition=definition)
            return
        if operation == "DROP" and pos + 1 == len(tokens):
            if sum(item.kind == "column" for item in table.children.values()) <= 1:
                raise Unsupported("Нельзя удалить последнюю колонку SQLite")
            col = tokens[pos].name.lower()
            if any(col in [c.lower() for c in item.props.get("columns", [])]
                   for item in table.children.values()):
                raise Unsupported("Удаляемая колонка входит в индекс")
            removed = table.children.pop(col)
            removed.line = tokens[0].line
            self.record("drops", removed)
            return
        if operation != "RENAME" or keys[-2] != "TO" or len(keys) - pos not in (2, 3):
            raise Unsupported("Неподдерживаемое изменение таблицы SQLite")
        new = tokens[-1].name
        group, old = (self.tables, key) if keys[pos] == "TO" else (table.children, tokens[pos].name.lower())
        item = group[old]
        if new.lower() in group or (item.kind == "table" and new.lower() in self.indexes):
            raise Unsupported("Конфликт при переименовании SQLite")
        # SQLite RENAME preserves the ordinal position of a column.
        renamed = {(new.lower() if k == old else k): v for k, v in group.items()}
        group.clear()
        group.update(renamed)
        item.name, item.path, item.line = new, self.path, tokens[0].line
        if item.kind == "column":
            for index in table.children.values():
                if index.kind == "index":
                    index.props["columns"] = [new if x.lower() == old else x for x in index.props["columns"]]
        self.record("renames", item)

    def emit(self, catalog):
        for table in self.tables.values():
            catalog[table.name.lower()].append((self.scope, table))
            table.props["columns"] = [item.name for item in table.children.values() if item.kind == "column"]
            for obj in (table, *table.children.values()):
                name = obj.name
                extras = {} if obj is table else {"table": table.name}
                self.graph.node(obj.id, obj.kind, name, obj.path, obj.line, dialect="sqlite",
                                history=obj.history, status="unknown" if self.unknown else "declared",
                                **extras, **obj.props)
                if obj is not table:
                    self.graph.edge(table.id, obj.id, "contains")
                for event in obj.history:
                    if "migration" in event:
                        self.graph.edge(event["migration"], obj.id, event["action"])


@dataclass(frozen=True)
class Reference:
    path: str
    line: int
    source: str
    operation: str
    table: str
    evidence: str = "sql"


class Database:
    """Build schema before resolving reads, writes and explicit mappings."""

    def __init__(self, graph):
        self.graph = graph
        self.catalog = defaultdict(list)
        self.refs = []
        self.inline = {}

    def script(self, schema, path, text, line=1, source=None):
        schema.path = path
        source = source or f"file:{path}"
        dialect = _DIALECT.search(text)
        try:
            if dialect and dialect[1].lower() not in ("sqlite", "sqlite3"):
                raise Unsupported("Диалект SQL вне поддержанного подмножества SQLite")
            for tokens in _statements(text, line):
                verb = tokens[0].key
                if verb in _DDL:
                    if schema.scope.startswith("python:"):
                        if not schema.unknown:
                            self.graph.issue(path, "Порядок DDL в исходном коде Python неизвестен", code="sql")
                        schema.unknown = True
                    schema.apply(tokens)
                elif verb in ("BEGIN", "COMMIT", "END") and len(tokens) == 1:
                    continue
                else:
                    for operation, table in _targets(tokens):
                        self.refs.append(Reference(path, tokens[0].line, source, operation, table))
            return True
        except (Unsupported, KeyError, IndexError) as exc:
            reason = str(exc) if isinstance(exc, Unsupported) else "Неполное объявление или неизвестный объект SQLite"
            self.graph.issue(path, reason, code="sql")
            schema.unknown = True
            return False

    def python(self, path, text, line, source):
        if path not in self.inline:
            self.inline[path] = Schema("python:" + path, self.graph)
        self.script(self.inline[path], path, text, line, source)

    def migrations(self, files):
        groups = defaultdict(list)
        for path in sorted(files):
            file = PurePosixPath(path)
            if file.suffix.lower() != ".sql":
                continue
            stem = file.name.lower()
            if stem.endswith(".down.sql"):
                self.graph.issue(path, "Обратная миграция вне прямой цепочки", code="info")
                continue
            version = _VERSION.match(stem)
            if version or stem in {"schema.sql", "base.sql", "init.sql"}:
                number = int(version[1]) if version else 0
                groups[str(file.parent)].append((number, path, version[1] if version else "base"))
            else:
                schema = Schema(path, self.graph)
                self.script(schema, path, files[path])
                if schema.operations:
                    self.graph.issue(path, "Для DDL без номера не задан порядок миграций", code="sql")
                    schema.unknown = True
                schema.emit(self.catalog)
        for scope, steps in sorted(groups.items()):
            schema = Schema(scope, self.graph)
            previous = None
            blocked = False
            ordered = sorted(steps)
            for i, (number, path, version) in enumerate(ordered):
                identity = "migration:" + path
                if not blocked:
                    ambiguous = i + 1 < len(ordered) and ordered[i + 1][0] == number
                    gap = number != ordered[i - 1][0] + 1 if i else number > 1
                    if ambiguous or gap:
                        self.graph.issue(path, "Повтор номера миграции" if ambiguous else
                                         "Пропущена основа или миграция SQLite", code="sql")
                        blocked = schema.unknown = True
                schema.operations = []
                schema.migration = {"id": identity}
                if not blocked:
                    blocked = not self.script(schema, path, files[path], source=identity)
                status = "unknown" if schema.unknown else "declared"
                dialect = _DIALECT.search(files[path])
                self.graph.node(identity, "migration", PurePosixPath(path).name, path,
                                end=max(1, len(files[path].splitlines())), version=version,
                                dialect=dialect[1].lower() if dialect else "sqlite", status=status,
                                operations=schema.operations,
                                digest=hashlib.sha256(files[path].encode()).hexdigest())
                if previous and not blocked:
                    self.graph.edge(identity, previous, "depends")
                previous = identity
            schema.emit(self.catalog)

    def resolve(self):
        for schema in self.inline.values():
            schema.emit(self.catalog)
        unresolved = set()
        for ref in self.refs:
            candidates = self.catalog.get(ref.table.lower(), [])
            if len(candidates) > 1:
                local = [(scope, table) for scope, table in candidates
                         if scope == "python:" + ref.path or ref.path.startswith(scope + "/")]
                if len(local) == 1:
                    candidates = local
            if len(candidates) == 1:
                self.graph.edge(ref.source, candidates[0][1].id, ref.operation, line=ref.line,
                                evidence=ref.evidence, certainty="candidate")
            elif not ref.table.lower().startswith("sqlite_") and ref.path not in unresolved:
                self.graph.issue(ref.path, "Не найдена однозначная таблица для статической ссылки", code="sql")
                unresolved.add(ref.path)
