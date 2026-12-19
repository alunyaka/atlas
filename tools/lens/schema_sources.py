"""Small lexical index for JVM/TypeScript sources. No builds or local imports."""
from collections import defaultdict
from pathlib import PurePosixPath
import re

from .blob_cache import parse
from .core import digest

LANG = {".ts": "typescript", ".tsx": "typescript", ".java": "java", ".scala": "scala"}
_JVM = {
    ("com.zaxxer", "hikaricp"): "com.zaxxer.hikari",
    ("com.mysql", "mysql-connector-j"): "com.mysql.cj",
    ("mysql", "mysql-connector-java"): "com.mysql.jdbc",
    ("org.postgresql", "postgresql"): "org.postgresql",
    ("org.mariadb.jdbc", "mariadb-java-client"): "org.mariadb.jdbc",
    ("org.xerial", "sqlite-jdbc"): "org.sqlite",
    ("com.typesafe.slick", "slick"): "slick",
    ("org.tpolecat", "doobie-core"): "doobie",
}
_LEX = re.compile(r'(?P<ignore>\s+|//[^\n]*|/\*.*?\*/)'
                  r'|(?P<literal>""".*?"""|"(?:[^"\\]|\\.)*"'
                  r"|'(?:[^'\\]|\\.)*'|\x60(?:[^\x60\\]|\\.)*\x60)"
                  r'|(?P<word>[\w$]+)|=>|.', re.S)
_IDENTIFIER = re.compile(r"[^\W\d]\w*")
_JDBC = re.compile(r'"jdbc:(mysql|postgresql|mariadb|sqlite|oracle|sqlserver):', re.I)


class Syntax:
    """Keep coordinates and delimiter pairs, skipping comments and quoted text."""

    def __init__(self, text):
        self.tokens, self.lines, self.pairs = [], [], {}
        expected, stack, line = {"(": ")", "{": "}", "[": "]"}, [], 1
        for match in _LEX.finditer(text):
            word, start = match.group(), line
            line += word.count("\n")
            if match.lastgroup == "ignore":
                continue
            if word in ('"', "'", "\x60") or text.startswith("/*", match.start()):
                raise ValueError("Незакрытый литерал или комментарий")
            index = len(self.tokens)
            if len(stack) > 128 or index >= 200000:
                raise ValueError("Слишком сложный файл")
            if word in expected:
                stack.append((expected[word], index))
            if word in (")", "}", "]"):
                if not stack or stack[-1][0] != word:
                    raise ValueError("Неверная скобка")
                self.pairs[stack.pop()[1]] = index
            self.tokens.append(word)
            self.lines.append(start)
        if stack:
            raise ValueError("Незакрытая скобка")


def _imports(tokens, language):
    for i, token in enumerate(tokens[:-1]):
        if language == "typescript":
            if token == "from" or token == "import":
                name = tokens[i + 1]
            elif token == "require" and tokens[i + 1] == "(" and i + 2 < len(tokens):
                name = tokens[i + 2]
            else:
                continue
            if name.startswith(('"', "'")):
                parts = name[1:-1].split("/")
                yield "/".join(parts[:2 if name.startswith(('"@', "'@")) else 1]), i
        elif token == "import":
            pos = i + 2 if tokens[i + 1] == "static" else i + 1
            parts = []
            while pos < len(tokens) and _IDENTIFIER.fullmatch(tokens[pos]):
                parts.append(tokens[pos])
                pos += 1
                if pos == len(tokens) or tokens[pos] != ".":
                    break
                pos += 1
            if parts:
                yield ".".join(parts), i


def _matches(imported, package):
    if package["ecosystem"] == "npm":
        return "explicit" if imported == digest(package["name"]) else None
    group = package.get("group", "").lower()
    name = re.sub(r"_\d+(?:\.\d+)?$", "", package["name"].lower())
    prefix = _JVM.get((group, name))
    if prefix and (imported + ".").startswith(prefix + "."):
        return "explicit"
    if group and (imported + ".").startswith(group + "."):
        return "candidate"
    return None


def _bindings(graph, path, imports, jdbc, language, dependencies):
    source = f"file:{path}"
    folder = PurePosixPath(path)
    ecosystem = "npm" if language == "typescript" else "maven"
    packages = next((dependencies[str(root), ecosystem] for root in folder.parents
                     if (str(root), ecosystem) in dependencies), [])
    for imported, line in imports:
        choices = [(pkg["id"], _matches(imported, pkg)) for pkg in packages]
        matches = [(key, status) for key, status in choices if status == "explicit"] or [
            (key, status) for key, status in choices if status]
        if len(matches) == 1:
            graph.edge(source, matches[0][0], "imports", line=line,
                       certainty=matches[0][1], evidence="import")
    for name, line in jdbc:
        key = f"tech:{path}::{name}"
        if key not in graph.nodes:
            graph.node(key, "technology", name, path, line, protocol="jdbc")
        graph.edge(source, key, "uses", line=line, evidence="jdbc", certainty="explicit")


def _jdbc(syntax):
    for i, word in enumerate(syntax.tokens):
        if i < 2 or syntax.tokens[i - 1] != "(":
            continue
        if syntax.tokens[i - 2] not in ("getConnection", "setJdbcUrl", "forURL", "setURL", "setUrl"):
            continue
        match = _JDBC.match(word)
        if match and syntax.tokens[i + 1:i + 2] in ([")"], [","]):
            yield match[1].lower(), syntax.lines[i]


def _symbols(syntax, language):
    tokens, lines, pairs = syntax.tokens, syntax.lines, syntax.pairs
    owners = []
    index = 0
    for i, token in enumerate(tokens[:-1]):
        while owners and owners[-1][0] < i:
            owners.pop()
        declared = token in ("class", "object", "trait", "interface", "enum", "record")
        if declared or token in ("def", "function"):
            name_at = i + 1
        elif (owners and language != "scala" and tokens[i + 1] == "("
              and token not in ("if", "for", "while", "switch", "try", "catch", "synchronized")
              and tokens[i - 1] not in (".", "new", "function", "def")):
            name_at = i
        else:
            continue
        name = tokens[name_at]
        if not _IDENTIFIER.fullmatch(name):
            continue
        pos = name_at + 1
        if not declared and pos in pairs and tokens[pos] == "(":
            pos = pairs[pos] + 1
        # Named declarations only. A method call followed by ';' is not a declaration.
        if name_at == i and pos < len(tokens) and tokens[pos] not in ("{", ":", "throws"):
            continue
        bound = min(pos + 80, len(tokens))
        while pos < bound and tokens[pos] not in ("{", "=", ";", "}", "=>"):
            if lines[pos] > lines[name_at] and tokens[pos] in ("class", "def", "val", "var"):
                break
            pos += 1
        if pos == bound:
            continue
        if tokens[pos] in ("=", "=>"):
            pos += 1
        if tokens[pos:pos + 1] == ["{"]:
            end = pairs[pos]
        elif name_at == i:
            continue
        else:
            end = min(len(tokens) - 1, pos)
            while end + 1 < len(tokens) and lines[end + 1] == lines[end] and tokens[end + 1] not in (";", "}"):
                end += 1
        owner = owners[-1][1] if owners else None
        kind = "class" if declared else "method" if owner is not None else "function"
        signature = " ".join(t if not t.startswith(("'", '"', "\x60")) else "…" for t in tokens[i:pos])
        yield name, kind, owner, lines[i], lines[end], signature, digest(tokens[pos:end + 1])
        if declared and tokens[pos:pos + 1] == ["{"]:
            owners.append((end, index))
        index += 1


def _declarations(text, path):
    language = LANG[PurePosixPath(path).suffix.lower()]
    try:
        syntax = Syntax(text)
    except ValueError:
        return None
    # TypeScript can import arbitrary literal strings, including private URLs.
    # Their hash is sufficient for comparison with the current package names.
    ts = language == "typescript"
    imports = [(digest(name) if ts else name, syntax.lines[i]) for name, i in _imports(syntax.tokens, language)]
    return imports, [] if ts else list(_jdbc(syntax)), list(_symbols(syntax, language))


def source_files(files, graph):
    dependencies = defaultdict(list)
    for node in graph.nodes.values():
        if node["kind"] == "package" and node.get("evidence") == "declaration":
            dependencies[node["module"], node["ecosystem"]].append(node)
    for path, text in sorted(files.items()):
        language = LANG.get(PurePosixPath(path).suffix.lower())
        if not language:
            continue
        graph.nodes["file:" + path]["language"] = language
        facts = parse(graph, language, path, text, _declarations)
        if facts is None:
            graph.issue(path, "Исходник не разобран. Проверьте синтаксис, размер и вложенность")
            continue
        imports, jdbc, rows = facts
        _bindings(graph, path, imports, jdbc, language, dependencies)
        symbols = []
        for name, kind, owner, start, end, signature, body in rows:
            symbol = symbols[owner][0] + "::" + name if owner is not None else name
            key = f"{language}:{path}::{symbol}"
            if key in graph.nodes:
                key += "@" + digest(signature)[:16]
            graph.node(key, kind, symbol.replace("::", "."), path, start, end,
                       language=language, symbol=symbol, signature=signature, digest=body, evidence="lexical")
            if owner is not None:
                graph.edge(symbols[owner][1], key, "contains")
            symbols.append((symbol, key))
