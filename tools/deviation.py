"""First explicit departure from a scenario. Never infer one from a short run."""

from .atlas import IDENTIFIER


def _require(condition):
    if not condition:
        raise ValueError("Недопустимая запись расхождения маршрута")


def _identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value)


def validate_deviation(row, scenario=None, modules=None):
    """Validate the closed CI schema and, when available, the exact revision.

    The enclosing report has already checked the ordered step prefix. The
    expected action is always read from the model, never supplied by CI.
    """
    value = row["deviation"]
    _require(isinstance(value, dict) and row["status"] in ("failed", "incomplete"))
    kind, step, observed = value.get("kind"), value.get("step"), value.get("observed")
    _require(kind in ("transition", "via", "missing"))
    _require(set(value) == ({"kind", "step"} if kind == "missing" else {"kind", "step", "observed"}))
    _require(_identifier(step) and step not in row["steps"])
    if kind == "transition":
        _require(isinstance(observed, str) and observed.count(".") == 1)
        instance, action = observed.split(".")
        _require(_identifier(instance) and _identifier(action))
    elif kind == "via":
        _require(observed is None or (_identifier(observed) and observed in row["steps"]))

    if scenario is not None:
        offset = len(row["steps"])
        _require(offset < len(scenario["steps"]))
        expected = scenario["steps"][offset]
        _require(expected["id"] == step)
        if kind == "transition":
            module = scenario["use"].get(instance)
            _require(module in modules and action in modules[module]["transitions"])
            _require((instance, action) != (expected["instance"], expected["transition"]))
        elif kind == "via":
            _require(observed != expected["via"])
    return dict(value)
