"""Use the same bounded module-level declaration grammar as the source link checker."""
from bisect import bisect_right
from collections import Counter

from ..links import javascript_spans
from .core import digest


def collect(files, graph):
    for path, text in files.items():
        if not path.endswith((".js", ".mjs")):
            continue
        try:
            spans = javascript_spans(text, path)
        except ValueError:
            graph.issue(path, "Не удалось разобрать JavaScript", "invalid")
            continue
        names = Counter(row[0] for row in spans)
        breaks = [i for i, char in enumerate(text) if char == "\n"]
        for name, start, body, end in spans:
            if names[name] > 1:
                graph.issue(path, "Неоднозначная функция JavaScript", "ambiguous")
                continue
            graph.node(f"js:{path}::{name}", "function", name, path,
                       bisect_right(breaks, start) + 1, bisect_right(breaks, end - 1) + 1,
                       language="javascript", symbol=name, digest=digest(text[body:end]),
                       signature=digest(text[start:body]))
