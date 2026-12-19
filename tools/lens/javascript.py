"""Use the same bounded module-level declaration grammar as the source link checker."""
from bisect import bisect_right
from collections import Counter

from ..links import javascript_spans
from .blob_cache import parse
from .core import digest


def _declarations(text, path):
    try:
        spans = javascript_spans(text, path)
    except ValueError:
        return None
    names = Counter(row[0] for row in spans)
    breaks = [i for i, char in enumerate(text) if char == "\n"]
    return [(name, bisect_right(breaks, start) + 1, bisect_right(breaks, end - 1) + 1,
             digest(text[body:end]), digest(text[start:body])) if names[name] == 1 else None
            for name, start, body, end in spans]


def collect(files, graph):
    for path, text in files.items():
        if not path.endswith((".js", ".mjs")):
            continue
        rows = parse(graph, "javascript", path, text, _declarations)
        if rows is None:
            graph.issue(path, "Не удалось разобрать JavaScript", "invalid")
            continue
        for row in rows:
            if row is None:
                graph.issue(path, "Неоднозначная функция JavaScript", "ambiguous")
                continue
            name, line, end, body, signature = row
            graph.node(f"js:{path}::{name}", "function", name, path, line, end,
                       language="javascript", symbol=name, digest=body, signature=signature)
