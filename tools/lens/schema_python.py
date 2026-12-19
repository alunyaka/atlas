"""Optional static edges from the Python index to declared SQLite tables."""
import ast
import re
import warnings
from collections import defaultdict

from .schema_sql import Reference

_DB_CALLS = {"execute", "executescript", "executemany", "exec_driver_sql"}
_ORM = {"select": "reads", "query": "reads", "get": "reads", "add": "writes",
        "delete": "writes", "insert": "writes", "update": "writes"}
_WRITES = {"create", "get_or_create", "update_or_create", "update", "delete", "bulk_create", "bulk_update"}
_FILTER = re.compile(r"\b(execute(script|many)?|exec_driver_sql|__tablename__|db_table|objects|select|query"
                     r"|session|add|update|delete|insert)\b")


def _literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _constants(scope, inherited=None):
    """Direct assignments only. Any other binding in the scope cancels substitution."""
    values, bound = {}, set()
    for statement in scope.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and _literal(statement.value) is not None:
                values[target.id] = statement.value
    work = list(scope.body)
    while work:
        item = work.pop()
        if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store):
            if item.id in bound:
                values.pop(item.id, None)
            bound.add(item.id)
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            work.extend(ast.iter_child_nodes(item))
    if inherited:
        # Do not substitute a global SQL string for a dynamic argument or a
        # local name that shadows it.
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bound.update(arg.arg for arg in ast.walk(scope.args) if isinstance(arg, ast.arg))
        values.update({k: v for k, v in inherited.items() if k not in bound})
    return values


def _models(tree):
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        name = _constants(node).get("__tablename__")
        for child in node.body:
            if isinstance(child, ast.ClassDef) and child.name == "Meta":
                name = _constants(child).get("db_table", name)
        if name is not None:
            yield node.name, _span(name), name.lineno


def _orm(call):
    """Find one query root even if the outer ORM call chains filters."""
    func = call.func
    writes = isinstance(func, ast.Attribute) and func.attr in _WRITES
    while isinstance(func, ast.Attribute) and isinstance(func.value, ast.Call):
        call = func.value
        func = call.func
    if isinstance(func, ast.Attribute):
        if isinstance(func.value, ast.Attribute) and func.value.attr == "objects":
            return func.value.value, "writes" if writes else "reads"
        action = func.attr
    elif isinstance(func, ast.Name):
        action = func.id
    else:
        return None
    if action in _ORM and call.args:
        model = call.args[0]
        if isinstance(model, ast.Call) and action == "add":
            model = model.func
        return model, "writes" if writes else _ORM[action]
    return None


def _span(expr):
    # Only coordinates are persisted. Even a literal SQL query may contain
    # credentials or business data that must never appear in the parser cache.
    return expr.lineno, expr.col_offset, expr.end_lineno, expr.end_col_offset


class Calls(ast.NodeVisitor):
    def __init__(self, tree, path, symbols):
        self.path, self.symbols = path, symbols
        self.actions = []
        self.source = "file:" + path
        self.constants = _constants(tree)
        self.chained = set()

    def visit_FunctionDef(self, node):
        source, constants = self.source, self.constants
        prefix = f"py:{self.path}" if source.startswith("file:") else source
        key = f"{prefix}::{node.name}"
        if key in self.symbols:
            self.source = key
        self.constants = _constants(node, constants)
        self.generic_visit(node)
        self.source, self.constants = source, constants

    visit_ClassDef = visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in _DB_CALLS and node.args:
            self._query(node)
        if node not in self.chained:
            inner = node.func
            while isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Call):
                self.chained.add(inner.value)
                inner = inner.value.func
            model = _orm(node)
            if model:
                cls, operation = model
                if isinstance(cls, ast.Name):
                    self.actions.append((operation, node.lineno, self.source, (cls.id,)))
                elif isinstance(cls, ast.Attribute) and isinstance(cls.value, ast.Name):
                    self.actions.append((operation, node.lineno, self.source, (cls.value.id, cls.attr)))
        self.generic_visit(node)

    def _query(self, call):
        expr = call.args[0]
        if isinstance(expr, ast.Name):
            value = self.constants.get(expr.id)
            if value is not None and value.lineno < call.lineno:
                expr = value
        if isinstance(expr, ast.Call) and expr.args:
            if isinstance(expr.func, ast.Name) and expr.func.id == "text":
                expr = expr.args[0]
            elif _orm(expr):
                return  # SQLAlchemy expression, visited by its own handler
        sql = _literal(expr)
        if sql is not None:
            first = sql.lstrip().split(None, 1)
            if not first or (first[0].upper() not in {"CREATE", "ALTER", "DROP", "SELECT", "UPDATE",
                                                       "REPLACE", "DELETE", "INSERT", "WITH"}
                             and not sql.lstrip().startswith(("--", "/*"))):
                return
            line = expr.lineno if first[0].upper() in ("CREATE", "ALTER", "DROP") else call.lineno
            self.actions.append(("sql", line, self.source, _span(expr)))
        elif (call.func.attr != "execute" or len(call.args) <= 2
              or isinstance(expr, (ast.JoinedStr, ast.BinOp))):
            self.actions.append(("dynamic", call.lineno, self.source, None))


def query_facts(tree, path, text, rows):
    """Extract local facts while the Python collector still has this one AST."""
    if not _FILTER.search(text):
        return None
    symbols = {f"py:{path}::{row['symbol']}" for row in rows}
    visitor = Calls(tree, path, symbols)
    try:
        visitor.visit(tree)
    except RecursionError:
        visitor.actions.append(("recursion", 0, None, None))
    models = list(_models(tree))
    if models or visitor.actions:
        return models, visitor.actions


class _Literals:
    """Read only the recorded string spans from this exact, authorized blob."""

    def __init__(self, text):
        self.text = text.encode()
        # AST offsets count UTF-8 bytes from the beginning of a physical line.
        self.starts = [0] + [m.end() for m in re.finditer(rb"\r\n?|\n", self.text)]

    def read(self, span):
        row, start, end_row, end = span
        value = self.text[self.starts[row - 1] + start:self.starts[end_row - 1] + end]
        # Consecutive literals may originally have spanned multiple lines.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return _literal(ast.parse("(" + value.decode() + "\n)", mode="eval").body)


def python_queries(files, db):
    from .python_index import _module

    # Resolve modules afresh, including ORM models added in other files.
    facts = getattr(db.graph, "python_sql", {})
    models = defaultdict(dict)
    for path, (_, declarations, _) in facts.items():
        if not declarations:
            continue
        literals = _Literals(files[path])
        for name, span, line in declarations:
            source = f"py:{path}::{name}"
            if source in db.graph.nodes:
                table = literals.read(span)
                models[_module(path)][name] = table
                db.refs.append(Reference(path, line, source, "maps", table, "orm"))
    for path, (imports, _, actions) in facts.items():
        names = models[_module(path)].copy()
        aliases = {}
        for alias, qualified in imports.items():
            module, _, name = qualified.rpartition(".")
            if name in models.get(module, {}):
                names[alias] = models[module][name]
            for name, table in models.get(qualified, {}).items():
                aliases[alias, name] = table
        literals = None
        for action, line, source, arg in actions:
            if action == "dynamic":
                db.graph.issue(path, f"Строка {line}. Динамический SQL не сопоставлен", code="sql")
            elif action == "recursion":
                db.graph.issue(path, "Вложенность вызовов SQL превышает предел", code="sql")
            elif action == "sql":
                if literals is None:
                    literals = _Literals(files[path])
                db.python(path, literals.read(arg), line, source)
            else:
                table = names.get(arg[0]) if len(arg) == 1 else aliases.get(tuple(arg))
                if table:
                    db.refs.append(Reference(path, line, source, action, table, "orm"))
    facts.clear()
