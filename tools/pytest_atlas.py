"""Экспорт фактических трасс pytest в Atlas. Подключение — -p tools.pytest_atlas."""
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest

from tools.atlas import AtlasError, load
from tools.deviation import validate_deviation


def pytest_addoption(parser):
    group = parser.getgroup("atlas")
    group.addoption("--atlas-model", default="atlas", help="Каталог модели от текущего каталога")
    group.addoption("--atlas-report", help="Файл отчёта JSON для CI")
    group.addoption("--atlas-environment", default="local", help="Метка окружения")
    group.addoption("--atlas-revision", help="SHA исходного коммита для архива без Git")


def revision(config):
    supplied = config.getoption("atlas_revision")
    if supplied is not None:
        if not re.fullmatch(r"[a-fA-F0-9]{40}", supplied):
            raise pytest.UsageError("--atlas-revision требует полный SHA из 40 символов")
        markers = (p / ".git" for p in (config.rootpath, *config.rootpath.parents))
        if not any(path.is_file() or (path / "HEAD").is_file() for path in markers):
            return supplied.lower()

    def git(*args):
        try:
            return subprocess.check_output(
                ["git", *args], cwd=config.rootpath, stderr=subprocess.PIPE, text=True
            ).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise pytest.UsageError("Для отчёта нужен Git с HEAD или --atlas-revision") from exc

    sha = git("rev-parse", "--verify", "HEAD")
    if supplied and sha != supplied.lower():
        raise pytest.UsageError("--atlas-revision не совпадает с текущим HEAD")
    if not re.fullmatch(r"[a-f0-9]{40}", sha) or git("status", "--porcelain"):
        raise pytest.UsageError("Для отчёта нужен чистый репозиторий с SHA-1")
    return sha


class Trace:
    def __init__(self, binding, scenario, modules):
        self.binding = binding
        self.scenario = scenario
        self.modules = modules
        self.deviation = None
        self.stopped = False
        self.steps = []
        self.checks = []
        self.phases = {}
        self.invalid = False

    def reject(self, message):
        self.invalid = True
        raise AssertionError(f"Atlas {self.binding['id']} — {message}")

    def step(self, action: str, *, via: str | None = None) -> str:
        """Сопоставить выполненную операцию и её причину с очередным шагом."""
        route = self.scenario["steps"]
        if self.stopped:
            self.reject("маршрут уже прерван")
        if len(self.steps) == len(route):
            self.reject(f"лишний шаг {action}")
        step = route[len(self.steps)]
        expected = f"{step['instance']}.{step['transition']}"
        if (action, via) != (expected, step["via"]):
            # Keep the first mismatch even if the test catches AssertionError.
            self.stopped = True
            kind, observed = ("transition", action) if action != expected else ("via", via)
            record = {"step": step["id"], "kind": kind, "observed": observed}
            try:
                self.deviation = validate_deviation(
                    {"status": "failed", "steps": self.steps, "deviation": record}, self.scenario, self.modules
                )
            except ValueError:
                # Unknown values stay in the local assertion. They can contain private text.
                pass
            self.reject(f"ожидался {expected} via {step['via']}, получен {action} via {via}")
        self.steps.append(str(step["id"]))
        return self.steps[-1]

    def check(self, expectation: str, passed: bool) -> None:
        """В отчёт попадают только отдельные успешные проверки этого теста."""
        if expectation not in self.binding["covers"] or expectation in self.checks:
            self.reject(f"чужая или повторная проверка {expectation}")
        if passed is not True:
            self.reject(f"не выполнено {expectation} — {self.scenario['expects'][expectation]}")
        self.checks.append(expectation)

    def status(self):
        if "failed" in self.phases.values():
            return "failed"
        if "skipped" in self.phases.values():
            return "skipped"
        if self.invalid:
            return "failed"
        complete = (
            self.phases == {"setup": "passed", "call": "passed", "teardown": "passed"}
            and len(self.steps) == len(self.scenario["steps"])
            and set(self.checks) == set(self.binding["covers"])
        )
        return "passed" if complete else "incomplete"

    def result(self):
        result = {"test": str(self.binding["id"]), "status": self.status(),
                  "steps": self.steps, "checks": self.checks}
        if self.deviation and result["status"] == "failed":
            result["deviation"] = self.deviation
        return result


TRACE = pytest.StashKey[Trace]()


@pytest.fixture
def atlas(request):
    if TRACE not in request.node.stash:
        pytest.fail(f"Atlas — нет привязки теста для {request.node.nodeid}")
    return request.node.stash[TRACE]


class Run:
    def __init__(self, config, model):
        self.report = config.getoption("atlas_report")
        self.environment = config.getoption("atlas_environment").strip()
        if not 0 < len(self.environment) <= 120 or not self.environment.isprintable():
            raise pytest.UsageError("Нужна метка --atlas-environment от 1 до 120 печатных символов")
        self.sha = revision(config) if self.report else None
        self.scenarios = model["scenarios"]
        self.modules = model["modules"]
        self.targets = {}
        self.traces = {}
        for binding in model["tests"].values():
            # The optional adapter also understands plain source markers.
            if binding["runner"] not in (None, "pytest"):
                continue
            target = binding["target"]
            if loc := binding.get("marker"):
                target = loc["path"] + "::" + loc["symbol"]
            if target in self.targets:
                raise pytest.UsageError(f"Atlas — несколько тестов для {target}")
            self.targets[target] = binding

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        binding = self.targets.get(item.nodeid)
        if binding:
            if item.nodeid in self.traces:
                self.traces[item.nodeid].invalid = True
                pytest.fail("Atlas — повтор запуска в одном отчёте")
            trace = Trace(binding, self.scenarios[binding["scenario"]], self.modules)
            self.traces[item.nodeid] = item.stash[TRACE] = trace

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        if TRACE in item.stash:
            # Ни ожидаемое падение, ни неожиданный успех xfail не подтверждают маршрут.
            outcome = "skipped" if hasattr(report, "wasxfail") else report.outcome
            item.stash[TRACE].phases[report.when] = outcome
        return report

    def pytest_sessionfinish(self, session, exitstatus):
        results = [trace.result() for trace in self.traces.values()]
        gaps = [r["test"] for r in results if r["status"] in {"incomplete", "failed"}]
        if gaps and exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
            terminal = session.config.pluginmanager.getplugin("terminalreporter")
            if terminal:
                terminal.write_line(f"Atlas — неполная или неверная трасса у {', '.join(gaps)}")
        if self.report and not session.config.option.collectonly:
            if not results:
                if exitstatus == pytest.ExitCode.OK:
                    raise pytest.UsageError("Atlas — нет запущенных тестов с привязкой к модели")
                return
            if self.sha != revision(session.config):
                raise pytest.UsageError("Во время тестов изменилась ревизия Git")
            data = {"revision": self.sha, "environment": self.environment,
                    "created": datetime.now(timezone.utc).isoformat(), "results": results}
            write_report(Path(self.report), data)


def write_report(path, data):
    pending = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as file:
            pending = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
        pending.replace(path)
    except OSError as exc:
        if pending:
            pending.unlink(missing_ok=True)
        raise pytest.UsageError(f"Не удалось сохранить отчёт Atlas — {exc}") from exc


def pytest_configure(config):
    if getattr(config.option, "numprocesses", None) or hasattr(config, "workerinput"):
        raise pytest.UsageError("Atlas поддерживает только однопроцессный запуск pytest")
    try:
        model = load(config.getoption("atlas_model"))
    except AtlasError as exc:
        raise pytest.UsageError(str(exc)) from exc
    config.pluginmanager.register(Run(config, model))
