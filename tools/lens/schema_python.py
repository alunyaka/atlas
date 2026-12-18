"""Optional static edges from the Python index to declared SQLite tables."""
import ast
import re
import warnings
from collections import defaultdict

from .python_index import _imports, _module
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
            yield node.name, name.value, name.lineno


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


def _resolve(model, names, aliases):
    if isinstance(model, ast.Name):
        return names.get(model.id)
    if isinstance(model, ast.Attribute) and isinstance(model.value, ast.Name):
        return aliases.get((model.value.id, model.attr))
    return None


class Calls(ast.NodeVisitor):
    def __init__(self, db, tree, path, names, aliases):
        self.db, self.path = db, path
        self.names, self.aliases = names, aliases
        self.source = "file:" + path
        self.constants = _constants(tree)
        self.chained = set()

    def visit_FunctionDef(self, node):
        source, constants = self.source, self.constants
        prefix = f"py:{self.path}" if source.startswith("file:") else source
        key = f"{prefix}::{node.name}"
        if key in self.db.graph.nodes:
            self.source = key
        self.constants = _constants(node, constants)
        self.generic_visit(node)
        self.source, self.constants = source, constants

    visit_ClassDef = visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in _DB_CALLS and node.args:
            self._query(node)
        if node not in self.chained and (self.names or self.aliases):
            inner = node.func
            while isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Call):
                self.chained.add(inner.value)
                inner = inner.value.func
            model = _orm(node)
            if model:
                cls, operation = model
                table = _resolve(cls, self.names, self.aliases)
                if table:
                    self.db.refs.append(Reference(self.path, node.lineno, self.source, operation, table, "orm"))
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
            self.db.python(self.path, sql, line, self.source)
        elif (call.func.attr != "execute" or len(call.args) <= 2
              or isinstance(expr, (ast.JoinedStr, ast.BinOp))):
            self.db.graph.issue(self.path, f"Строка {call.lineno}. Динамический SQL не сопоставлен", code="sql")


def python_queries(files, db):
    models, trees = defaultdict(dict), {}
    for path, text in files.items():
        if not path.endswith(".py") or not _FILTER.search(text):
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(text)
        except (SyntaxError, ValueError, OverflowError, RecursionError):
            continue  # Already reported by the Python index.
        trees[path] = tree
        for name, table, line in _models(tree):
            source = f"py:{path}::{name}"
            if source in db.graph.nodes:
                models[_module(path)][name] = table
                db.refs.append(Reference(path, line, source, "maps", table, "orm"))
    for path, tree in trees.items():
        names = models[_module(path)].copy()
        aliases = {}
        for alias, qualified in _imports(tree, path).items():
            module, _, name = qualified.rpartition(".")
            if name in models.get(module, {}):
                names[alias] = models[module][name]
            for name, table in models.get(qualified, {}).items():
                aliases[alias, name] = table
        try:
            Calls(db, tree, path, names, aliases).visit(tree)
        except RecursionError:
            db.graph.issue(path, "Вложенность вызовов SQL превышает предел", code="sql")
