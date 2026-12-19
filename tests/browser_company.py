"""Проверка корпоративного Atlas в Chromium. Нужны Git, Playwright и pytest 8.

Запуск из корня Atlas — python tests/browser_company.py
Если pytest в другом окружении, добавьте --pytest-python /path/to/venv/bin/python.
База, пользователи, ключ CI и два репозитория создаются только во временном каталоге.
"""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from socketserver import ThreadingMixIn
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from playwright.sync_api import Error, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.admin import Store
from tools.company import App
from tools.seed import sample


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


@contextmanager
def serve(state, *, app=None):
    with make_server(
        "127.0.0.1", 0, app or App(state, secure=False), server_class=LocalServer, handler_class=QuietHandler
    ) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def run_pilot(home, pytest_python):
    """Сборка проверяет именно коммит, который затем откроет браузер."""
    work = home / "build"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "PYTHONPATH": str(ROOT),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTHONUTF8": "1",
    }
    subprocess.run(
        ["git", "clone", "-q", "--no-local", str(home / "samples/helpdesk.git"), str(work)],
        env=env,
        check=True,
        timeout=30,
    )
    path = home / "run.json"
    subprocess.run(
        [
            pytest_python,
            "-m",
            "pytest",
            "-q",
            "-p",
            "tools.pytest_atlas",
            "--atlas-environment",
            "browser-ci",
            "--atlas-report",
            str(path),
        ],
        env=env,
        cwd=work,
        check=True,
        timeout=60,
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["results"] and all(r["status"] == "passed" for r in data["results"])
    return data


def upload(home, url, report):
    token = subprocess.check_output(
        [sys.executable, "-m", "tools.admin", "ci-token", "helpdesk"],
        cwd=ROOT,
        env=dict(os.environ, ATLAS_HOME=str(home)),
        text=True,
        timeout=10,
    ).strip()
    req = Request(
        url + "api/run?project=helpdesk&branch=main",
        data=json.dumps(report).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    with build_opener(ProxyHandler({})).open(req, timeout=10) as response:
        assert json.load(response)["revision"] == report["revision"]


def api(action):
    return lambda response: urlsplit(response.url).path == "/api/" + action


def login(page, url, name, password):
    page.goto(url)
    page.locator("input[name=name]").fill(name)
    secret = page.locator("input[name=password]")
    expect(secret).to_be_visible()
    try:
        secret.fill(password)
    except Error:
        # Диагностика fill может содержать переданное значение.
        raise AssertionError("Не удалось ввести пароль") from None
    with page.expect_response(api("workspace")) as opened:
        secret.press("Enter")
    assert opened.value.ok, opened.value.status
    data = opened.value.json()
    assert data["source"]["project"] == "helpdesk" and data["source"]["branch"] == "main"
    expect(page.locator("main h1").first).to_be_visible()
    return data


def route(page, target):
    page.goto(page.url.partition("#")[0] + target)
    expect(page.locator("main")).to_have_attribute("data-route", target)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), target


def check_trace(page, model, report):
    route(page, "#/test/timeout")
    binding = model["tests"]["timeout"]
    scenario = model["scenarios"][binding["scenario"]]
    result = next(r for r in report["results"] if r["test"] == "timeout")
    assert result["steps"] == [s["id"] for s in scenario["steps"]]
    actual = page.locator("main [data-step]").evaluate_all("els => els.map(e => e.dataset.step)")
    assert actual == result["steps"]
    checks = page.locator("main [data-check][data-covered=true]")
    assert set(checks.evaluate_all("els => els.map(e => e.dataset.check)")) == set(result["checks"])
    summary = page.locator("main .run-summary")
    expect(summary.locator(".pill.done")).to_be_visible()
    expect(summary).to_contain_text(report["revision"])
    expect(summary).to_contain_text(report["environment"])
    expect(summary.locator("time")).to_have_attribute("datetime", report["created"])
    expect(summary.locator("[data-via] span")).to_have_text(result["steps"])
    for name in result["checks"]:
        expect(summary).to_contain_text(name)

    summary.locator("[data-via=escalated]").click()
    expect(page.locator("#step-escalated .inside")).to_contain_text("helpdesk.work.tick")
    for ref, text in [("code:Work.escalate", "def tick("), ("tests:timeout", "def test_timeout(")]:
        page.locator(f'main [data-open-source="{ref}"]').click()
        expect(page.locator("dialog[open]")).to_contain_text(text)
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(0)

    page.locator('.check-panel a[href="#/requirement/deadline"]').click()
    expect(page.locator("main .rule-text")).to_have_text(model["requirements"]["deadline"]["text"])
    expect(page.locator('main a[href="#/module/Work/escalate"]')).to_be_visible()
    expect(page.locator('main a[href="#/test/timeout"]').first).to_be_visible()
    page.locator("[data-action=history]").click()
    expect(page.locator("dialog[open]")).to_contain_text(report["revision"][:8])
    page.keyboard.press("Escape")


def push_agent_change(home, branch):
    """Агент меняет тот же файл, пока человек просматривает свой черновик."""
    work = home / "build"

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Agent",
                "-c",
                "user.email=agent@example.invalid",
                *args,
            ],
            env={"HOME": str(home), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"},
            cwd=work,
            text=True,
            timeout=30,
        ).strip()

    path = work / "atlas/requirements.atlas"
    old = "Следующие события не дублируют уведомление."
    new = "Повторный сигнал таймера не дублирует уведомление."
    original = path.read_text(encoding="utf-8")
    assert old in original
    path.write_text(original.replace(old, new), encoding="utf-8")
    git("commit", "-qm", "Уточнить поведение таймера", "--", "atlas/requirements.atlas")
    git("push", "-q", "origin", "HEAD:refs/heads/" + branch)
    return git("rev-parse", "HEAD"), old, new


def check_commit(page, url, before, home):
    page.locator("[data-action=edit]").click()
    # Обе операции перезагружают страницу. Читаем состояние после перехода,
    # когда браузер уже мог освободить тело предыдущего ответа.
    with page.expect_response(api("workspace")) as opened, page.expect_response(api("create")) as created:
        page.locator("[data-action=create]").click()
    assert created.value.ok, created.value.status
    branch = opened.value.json()["source"]["branch"]
    assert branch.startswith("atlas/")
    expect(page.locator(".ed-branch")).to_contain_text(branch)
    page.locator('[data-file="requirements.atlas"]').click()
    page.locator("[data-picker]").select_option("requirement deadline")
    title = "Передача дежурному через 30 минут"
    page.locator('.ed-body input[data-field="0"]').fill(title)
    expect(page.locator(".ed-preview")).to_contain_text(title)
    commit = page.locator("[data-ed=commit]")
    expect(commit).to_be_enabled()

    # Отдельно проверяем диагностику DSL и восстановление после ошибки.
    page.locator("[data-ed=dsl]").click()
    editor = page.locator(".ed-source textarea")
    valid = editor.input_value()
    assert title in valid
    editor.fill(valid + "\ninvalid\n")
    expect(page.locator(".ed-invalid [data-ed=jump]")).to_be_visible()
    expect(commit).to_be_disabled()
    editor.fill(valid)
    expect(commit).to_be_enabled()
    files = url + "api/files?project=helpdesk&branch=" + branch
    draft = page.request.get(files, fail_on_status_code=True).json()["draft"]
    assert draft["changes"]["requirements.atlas"] == valid
    commit.click()
    dialog = page.locator("dialog[open]")
    expect(dialog.locator(".ed-diff")).to_contain_text(title)
    dialog.locator("input[name=message]").fill("Уточнить название правила эскалации")
    agent, old, new = push_agent_change(home, branch)
    with page.expect_response(api("commit")) as conflict:
        dialog.locator("button.primary").click()
    assert conflict.value.status == 409
    page.locator("[data-ed=merge]").click()
    expect(dialog.locator(".ed-pair textarea").first).to_have_value(
        valid.replace(title, before["model"]["requirements"]["deadline"]["title"]).replace(old, new)
    )
    merged = dialog.locator("textarea[name=merged0]")
    expect(merged).to_have_value(valid)
    merged.fill(valid.replace(old, new))
    dialog.locator(".ed-agree input").check()
    dialog.locator("button.primary").click()
    expect(commit).to_be_enabled()
    commit.click()
    expect(dialog.locator(".ed-diff")).to_contain_text(title)
    dialog.locator("input[name=message]").fill("Согласовать название правила с уточнением таймера")
    with page.expect_response(api("workspace")) as refreshed, page.expect_response(api("commit")) as saved:
        dialog.locator("button.primary").click()
    assert saved.value.ok, saved.value.status
    fresh = refreshed.value.json()
    revision = fresh["source"]["revision"]
    assert revision != before["source"]["revision"]
    expect(page.locator("main")).to_have_attribute("data-route", "#/")
    assert not page.request.get(files, fail_on_status_code=True).json()["draft"]
    workspace = url + "api/workspace?project=helpdesk&branch="
    assert fresh["source"]["branch"] == branch and fresh["source"]["report"] is None
    assert fresh["model"]["requirements"]["deadline"]["title"] == title
    assert new in fresh["model"]["requirements"]["deadline"]["text"]
    git_history = page.request.get(url + "api/history?project=helpdesk&branch=" + branch).json()
    assert [c["sha"] for c in git_history["commits"]] == [revision, agent, before["source"]["revision"]]
    main = page.request.get(workspace + "main", fail_on_status_code=True).json()
    assert main["source"]["revision"] == before["source"]["revision"]
    assert main["model"]["requirements"] == before["model"]["requirements"]
    assert main["source"]["report"] == before["source"]["report"]

    # Новому коммиту нельзя показывать отчёт старой версии. Возвращаемся к
    # проверенному коммиту через историю после просмотра разницы с main.
    route(page, "#/test/timeout")
    expect(page.locator("main #target")).to_be_visible()
    expect(page.locator("main .run-summary")).to_have_count(0)
    page.locator("#top [data-action=history]").click()
    dialog.locator("[data-action=diff]").click()
    dialog.locator(".change summary").click()
    expect(dialog.locator(".change")).to_contain_text(title)
    expect(dialog.locator(".change")).to_contain_text(main["model"]["requirements"]["deadline"]["title"])
    dialog.locator("[data-action=history]").click()
    old_sha = before["source"]["revision"]
    dialog.locator(f'a[href*="revision={old_sha}"]').click()
    expect(page.locator("main .run-summary")).to_contain_text(old_sha)
    expect(page.locator("#top [data-action=edit]")).to_have_count(0)


def check_guest(page, url, data):
    assert not data["model"]["implements"] and not data["model"]["tests"]
    assert not data["source"]["sources"] and not data["source"]["report"]
    route(page, "#/requirement/deadline")
    expect(page.locator(".rule-text")).to_have_text(data["model"]["requirements"]["deadline"]["text"])
    expect(
        page.locator("[data-open-source], [data-group=tests], [data-action=edit]:enabled")
    ).to_have_count(0)
    page.locator('main a[href="#/scenario/sla_boundary"]').click()
    expect(page.locator("main [data-check=before]")).to_be_visible()
    expect(page.locator(".code-row, .run-summary, main [data-covered]")).to_have_count(0)
    for endpoint in (
        "file?project=helpdesk&ref=code:Work.escalate",
        "file?project=helpdesk&ref=tests:timeout",
        "files?project=helpdesk",
    ):
        assert page.request.get(url + "api/" + endpoint).status == 403


def check(browser, url, passwords, report, home):
    for role, width in [("owner", 1440), ("guest", 390)]:
        errors = []
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.set_default_timeout(7000)
        page.on("pageerror", lambda error: errors.append(error.name))
        try:
            data = login(page, url, role, passwords[role])
            if role == "owner":
                assert data["source"]["report"] == report
                assert len(report["results"]) == len(data["model"]["tests"])
                route(page, "#/summary")
                expect(page.locator(".metric.reported strong")).to_contain_text("6 из 6")
                expect(page.locator("#runs .pill.done")).to_have_count(6)
                check_trace(page, data["model"], report)
                check_commit(page, url, data, home)
            else:
                check_guest(page, url, data)
            assert not errors, errors
            print(f"OK · {width}px · {role}")
        finally:
            page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pytest-python", default=sys.executable, help="Python с pytest 8")
    args = parser.parse_args()
    # Преобразуем путь до смены cwd, сохранив ссылку на интерпретатор venv.
    pytest_python = Path(shutil.which(args.pytest_python) or args.pytest_python).absolute()
    with TemporaryDirectory() as folder:
        home = Path(folder)
        state = Store(home)
        with patch.dict(
            os.environ, {"PATH": os.environ["PATH"], "HOME": folder, "GIT_CONFIG_NOSYSTEM": "1"}, clear=True
        ):
            sample(state, "helpdesk", "Внутренняя поддержка")
        passwords = {role: secrets.token_urlsafe(24) for role in ("owner", "guest")}
        for role, password in passwords.items():
            state.account(role, password, role + "@example.invalid")
            state.grant(role, "helpdesk", role)
        report = run_pilot(home, pytest_python)
        with serve(state) as url, sync_playwright() as pw:
            upload(home, url, report)
            chromium = (
                shutil.which("chromium")
                or shutil.which("chromium-browser")
                or shutil.which("google-chrome")
            )
            browser = pw.chromium.launch(executable_path=chromium)
            try:
                check(browser, url, passwords, report, home)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
