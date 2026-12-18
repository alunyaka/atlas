"""Check navigation, links and live updates with temporary helpdesk repositories."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import secrets
from shutil import which
from tempfile import TemporaryDirectory
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import git, read, request_url
from browser_company import Store, api, login, route, sample, serve, upload
from browser_explore import session


WORK = "atlas/peer/timer"
EDIT = "atlas/peer/editor"
RULE = "#/requirement/deadline"
STEP = "#/scenario/sla_boundary/escalated"
TEST = "#/test/timeout"
BASE_TITLE = "Эскалация через 30 минут"
TITLE = "Передача дежурному через 30 минут"
SUBJECT = "Привязать проверку таймера NAV-91"


def project(url, branch, screen, revision=None):
    query = {"project": "helpdesk", "branch": branch}
    if revision:
        query["revision"] = revision
    return url + "?" + urlencode(query) + screen


def replace(work, name, old, new):
    path = work / "atlas" / name
    body = path.read_text(encoding="utf-8")
    assert body.count(old) == 1
    path.write_text(body.replace(old, new), encoding="utf-8")


def publish(work, branch, message):
    git(work, "commit", "-qam", message)
    git(work, "push", "-q", "origin", "HEAD:refs/heads/" + branch)
    return git(work, "rev-parse", "HEAD").strip()


def fixture(state):
    sample(state, "helpdesk", "Поддержка")
    origin = state.home / "samples/helpdesk.git"
    work = state.home / "peer"
    git(state.home, "clone", "-q", str(origin), str(work))
    base = git(work, "rev-parse", "main").strip()
    git(work, "push", "-q", "origin", "main:refs/heads/" + EDIT, "main:refs/heads/internal")
    git(work, "switch", "-qc", WORK)
    replace(work, "requirements.atlas", BASE_TITLE, TITLE)
    end = "}\n\nimplement Work.ignore"
    replace(work, "implementation.atlas", end, '  ticket "NAV-91"\n  group "Дежурство / Таймеры"\n' + end)
    replace(work, "tests.atlas", "test timeout for sla_boundary {",
            'test timeout for sla_boundary {\n  runner "pytest"')
    tip = publish(work, WORK, SUBJECT)
    git(work, "tag", "nav-review")
    git(work, "push", "-q", "origin", "refs/tags/nav-review")
    return work, base, tip


def action(page, key):
    # Narrow screens move history and sharing into the profile.
    control = page.locator(f'#top [data-action="{key}"]')
    if not control.is_visible():
        page.click("#top [data-action=account]")
        control = page.locator(f'#modal [data-action="{key}"]')
    control.click()


def choose_branch(page, branches):
    route(page, RULE)
    expect(page.locator("main h1")).to_have_text(BASE_TITLE)
    action(page, "branches")
    choices = page.locator("#modal .picker-row b")
    expect(choices).to_have_count(len(branches))
    assert set(choices.all_text_contents()) == branches
    page.locator("#modal a").filter(has_text=WORK).click()
    expect(page.locator("main h1")).to_have_text(TITLE)
    assert parse_qs(urlsplit(page.url).query) == {"branch": [WORK], "project": ["helpdesk"]}
    assert urlsplit(page.url).fragment == RULE[1:]


def no_poll(page):
    requests = []

    def observe(request):
        if api("head")(request) or api("workspace")(request):
            requests.append(request.url)

    page.on("request", observe)
    try:
        page.clock.fast_forward(12000)
        expect(page.locator("main")).to_have_attribute("data-route", RULE)
        assert not requests, requests
    finally:
        page.remove_listener("request", observe)


def verify_working_history(page, url, base, tip, shot):
    """Both history comparisons, a read-only snapshot and a return to the same working branch."""
    choose_branch(page, {"main", WORK, EDIT})
    with page.expect_response(api("history")) as response:
        action(page, "history")
    data = response.value.json()
    assert [row["sha"] for row in data["commits"]] == [tip, base]
    assert data["tags"] == [{"name": "nav-review", "sha": tip}]
    expect(page.locator("#modal .commit b")).to_have_text([SUBJECT, "Исходная модель Поддержка"])
    shot("navigation-history")
    for selector in ("[data-action=diff]", f'[data-compare="{base}"]'):
        with page.expect_response(api("diff")) as response:
            page.locator("#modal " + selector).click()
        diff = response.value.json()
        assert (diff["from"], diff["to"]) == (base, tip)
        assert [row["id"] for row in diff["changes"]] == ["deadline", "Work.escalate", "timeout"]
        expect(page.locator("#modal .change summary")).to_have_text([
            "Изменено Требование · deadline", "Изменено Код · Work.escalate", "Изменено Тест · timeout"
        ])
        page.click("#modal [data-action=history]")
    page.locator("#modal .commit a").last.click()
    expect(page.locator("main h1")).to_have_text(BASE_TITLE)
    assert page.url == project(url, WORK, RULE, base)
    expect(page.locator("[data-action=edit]")).to_have_count(0)
    no_poll(page)
    expect(page.locator("#top .branch code")).to_have_text(base[:8])
    page.click('#top [aria-label="К последней версии"]')
    expect(page.locator("main h1")).to_have_text(TITLE)
    assert page.url == project(url, WORK, RULE)
    expect(page.locator("[data-action=edit]")).to_be_visible()


def verify_guest_history(page, tip, shot):
    """The guest sees commit identity but neither subjects, tags nor changes to code and tests."""
    choose_branch(page, {"main", WORK, EDIT})
    with page.expect_response(api("history")) as response:
        action(page, "history")
    history = response.value.json()
    label = "Изменения в репозитории"
    assert history["tags"] == []
    assert [row["subject"] for row in history["commits"]] == [label, label]
    expect(page.locator("#modal .commit b")).to_have_text([label, label])
    expect(page.locator("#modal .commit").first).to_contain_text(tip[:8])
    shot("navigation-guest-history")
    with page.expect_response(api("diff")) as response:
        page.click("#modal [data-action=diff]")
    assert [row["id"] for row in response.value.json()["changes"]] == ["deadline"]
    expect(page.locator("#modal .change summary")).to_have_text(["Изменено Требование · deadline"])
    expect(page.locator("#modal")).not_to_contain_text("NAV-91")
    page.keyboard.press("Escape")


def copy_link(page):
    page.bring_to_front()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    action(page, "share")
    expect(page.locator("#toast.visible")).to_have_text("Ссылка на текущий экран скопирована")
    address = page.evaluate("navigator.clipboard.readText()")
    if page.locator("#modal").is_visible():
        page.keyboard.press("Escape")
    assert address == page.url
    return address


def verify_share_step(page, guest, url, base, tip, shot):
    """Open actual clipboard contents in another session, first a branch and then its snapshot."""
    for revision in (None, base):
        address = project(url, WORK, STEP, revision)
        page.goto(address)
        expect(page.locator("#step-escalated[open]")).to_contain_text("helpdesk.work.tick")
        copied = copy_link(page)
        assert copied == address
        guest.goto(copied)
        expect(guest.locator("#step-escalated[open] .inside")).to_be_visible()
        assert guest.url == address
        data = read(guest, "workspace")
        assert data["source"]["revision"] == (revision or tip)
        assert data["source"]["user"] == "guest" and data["source"]["branch"] == WORK
        assert data["model"]["implements"] == data["model"]["tests"] == data["source"]["sources"] == {}
        expect(guest.locator(".code-row, .test-link, [data-open-source], [data-group=tests]")).to_have_count(0)
        expect(guest.locator("main")).not_to_contain_text("helpdesk.work.tick")
        if revision:
            shot("navigation-guest-link")


def verify_share_test(page, guest, url, shot):
    """A test link grants no access. Check manual copying after denying clipboard permission."""
    page.goto(project(url, WORK, TEST))
    expect(page.locator("#target")).to_contain_text("test_flow.py::test_timeout")
    copied = copy_link(page)
    guest.goto(copied)
    expect(guest.locator("main h1")).to_have_text("Страница не найдена")
    expect(guest.locator("#target, .marker-link, .source, [data-open-source]")).to_have_count(0)
    expect(guest.locator("main")).not_to_contain_text("test_flow.py")
    page.bring_to_front()
    # Enforce an actual browser denial, even when clicking gives transient user activation.
    def deny_clipboard(request):
        response = request.fetch()
        request.fulfill(response=response, headers={**response.headers, "permissions-policy": "clipboard-write=()"})

    page.route(lambda address: urlsplit(address).path == "/", deny_clipboard, times=1)
    page.reload()
    expect(page.locator("#target")).to_contain_text("test_flow.py::test_timeout")
    action(page, "share")
    field = page.locator("#modal input.copy-field[readonly]")
    expect(field).to_have_value(copied)
    assert field.evaluate("el => el.selectionStart === 0 && el.selectionEnd === el.value.length")
    shot("navigation-manual")
    page.keyboard.press("Escape")


def search(page):
    page.keyboard.press("/")
    field = page.locator("#query")
    expect(field).to_be_focused()
    return field


def find_in_group(page, group, dest, terms):
    field = search(page)
    item = page.locator(f'nav a.{group}[href="{dest}"]')
    for term in terms:
        field.fill(term)
        expect(page.locator(f'[data-group="{group}"]')).to_have_attribute("aria-expanded", "true")
        expect(item).to_be_visible()
    return item


def verify_find_objects(page, url, shot):
    """Match both visible labels and undisplayed IDs, requirement text, given and expectations."""
    page.goto(project(url, "main", "#/summary"))
    expect(page.locator("main")).to_have_attribute("data-route", "#/summary")
    find_in_group(page, "requirements", RULE, (BASE_TITLE, "  dEaDLine ", "НЕ ДУБЛИРУЮТ уведомление"))
    page.locator("#query").press("Enter")
    expect(page.locator("main h1")).to_have_text(BASE_TITLE)
    expect(page.locator("#query")).to_have_value("")
    find_in_group(page, "modules", "#/module/Work", ("Обработка заявки", "WORK")).click()
    expect(page.locator("#edge-escalate summary")).to_contain_text("Work.escalate")
    target = "#/scenario/sla_boundary"
    match = find_in_group(page, "scenarios", target, (
        "Порог ожидания в 30 минут", "sla_boundary", "Таймер сообщает о 29", "На 29-й минуте"
    ))
    shot("navigation-scenario-search")
    match.click()
    expect(page.locator("main")).to_have_attribute("data-route", target)
    expect(page.locator("main h1")).to_have_text("Порог ожидания в 30 минут")
    field = search(page)
    field.fill("missing-nav-entry")
    expect(page.locator("nav .empty")).to_have_text("Ничего не найдено")
    expect(page.locator("nav a")).to_have_count(0)
    field.press("Escape")
    expect(field).to_have_value("")
    expect(page.locator("nav a.home")).to_be_visible()
    expect(page.locator("main")).to_have_attribute("data-route", target)
    page.keyboard.press("Escape")


def verify_find_code(page, guest, url, shot):
    """Follow a nested handler and a transition. Redacted bindings never enter guest search."""
    page.goto(project(url, WORK, "#/summary"))
    expect(page.locator("main")).to_have_attribute("data-route", "#/summary")
    dest = "#/module/Work/escalate"
    match = find_in_group(page, "handlers", dest, ("Таймеры", "helpdesk.work.tick", "Work.escalate"))
    expect(page.locator("nav .nav-folder[open] > summary")).to_have_text(["Дежурство", "Таймеры"])
    match.click()
    details = page.locator("#edge-escalate[open] .inside")
    expect(details).to_contain_text("helpdesk.work.tick")
    field = search(page)
    transition = page.locator(f'nav a[href="{dest}"]:not(.handlers)')
    for term in ("прошло 30 минут или больше", "Поступило время ожидания", "NAV-91"):
        field.fill(term)
        expect(transition).to_have_text("Work.escalate")
    transition.click()
    expect(field).to_have_value("")
    expect(details).to_contain_text("NAV-91")
    expect(details).to_contain_text("helpdesk.work.tick")
    shot("navigation-transition")
    guest.goto(project(url, WORK, "#/summary"))
    expect(guest.locator("main")).to_have_attribute("data-route", "#/summary")
    field = search(guest)
    expect(guest.locator("[data-group=handlers]")).to_have_count(0)
    for term in ("helpdesk.work.tick", "NAV-91"):
        field.fill(term)
        expect(guest.locator("nav .empty")).to_have_text("Ничего не найдено")
    field.press("Escape")
    expect(guest.locator("nav a.home")).to_be_visible()
    guest.keyboard.press("Escape")


def await_head(page, revision):
    # The Git cache lives on the server and expires after five *real* seconds.
    # Advancing the browser clock does not refresh it. Only use read-only GETs.
    until = time.monotonic() + 10
    while read(page, "head")["revision"] != revision:
        assert time.monotonic() < until, revision
        time.sleep(0.25)


def poll_and_reload(page):
    with page.expect_response(api("head")) as checked, page.expect_response(api("workspace")) as opened:
        page.clock.fast_forward(12000)
    assert checked.value.ok and opened.value.ok
    return opened.value.json()["source"]


def verify_follow_branch(page, url, work, tip, shot):
    """An external Git update waits for the open dialog to close and preserves the current route."""
    address = project(url, WORK, RULE)
    page.goto(address)
    expect(page.locator("main h1")).to_have_text(TITLE)
    action(page, "branches")
    next_title = "Срок передачи дежурному"
    replace(work, "requirements.atlas", TITLE, next_title)
    revision = publish(work, WORK, "Изменить срок в рабочей ветке")
    await_head(page, revision)
    no_poll(page)
    expect(page.locator("#modal")).to_be_visible()
    expect(page.locator("main h1")).to_have_text(TITLE)
    expect(page.locator("#top .branch code")).to_have_text(tip[:8])
    page.keyboard.press("Escape")
    current = poll_and_reload(page)
    assert current["revision"] == revision and current["branch"] == WORK
    expect(page.locator("main h1")).to_have_text(next_title)
    assert page.url == address
    shot("navigation-updated")


def verify_connection(page, state, url, base, shot):
    """Lose one GET request, restore the same version, then revoke the actual session."""
    page.goto(project(url, "main", RULE))
    expect(page.locator("main h1")).to_have_text(BASE_TITLE)
    page.route("**/api/head?*", lambda request: request.abort("internetdisconnected"), times=1)
    page.clock.fast_forward(12000)
    toast = page.locator("#toast.visible")
    expect(toast).to_contain_text("Синхронизация недоступна")
    expect(page.locator("main h1")).to_have_text(BASE_TITLE)
    shot("navigation-offline")
    with page.expect_response(api("head")) as restored:
        page.clock.fast_forward(12000)
    assert restored.value.json()["revision"] == base
    expect(toast).to_have_text("Соединение восстановлено")
    expect(page.locator("#top .branch code")).to_have_text(base[:8])
    state.grant("guest", "helpdesk", "revoke")
    with page.expect_response(api("head")) as blocked:
        page.clock.fast_forward(12000)
    assert blocked.value.status == 401
    expect(page.locator(".signin h1")).to_have_text("Вход в Atlas")
    expect(page.locator("main .rule-text")).to_have_count(0)


def verify_report_layout(page, url, home, base, shot):
    """Keep the SHA constant. First change just the report, then change just the project layout."""
    address = project(url, "main", TEST)
    page.goto(address)
    expect(page.locator("#target")).to_contain_text("test_flow.py::test_timeout")
    initial = read(page, "head")
    assert initial == {"revision": base, "layout": "", "run": 0}
    upload(home, url, {
        "revision": base, "created": datetime.now(timezone.utc).isoformat(),
        "environment": "navigation-fixture",
        "results": [{"test": "timeout", "status": "skipped", "steps": [], "checks": []}],
    })
    reported = poll_and_reload(page)
    assert reported["revision"] == base and reported["layout"] == "" and reported["run"] > 0
    expect(page.locator(".run-summary")).to_contain_text("navigation-fixture")
    expect(page.locator(".run-summary .pill")).to_have_text("Пропущен")
    assert page.url == address
    # Migrate the local demo to explicit layer paths via the same API as the settings form.
    layers = read(page, "paths")["layers"]

    def save_layout(version):
        page.request.post(
            request_url(page, "save-project"),
            headers={"X-Atlas": "1", "X-Atlas-CSRF": read(page, "session")["csrf"]},
            data={"id": "helpdesk", "title": "Поддержка", "edit": True, "layers": layers, "version": version},
            fail_on_status_code=True,
        )
        return poll_and_reload(page)

    migrated = save_layout(None)
    assert migrated["revision"] == base and migrated["layout"] and migrated["run"] == 0
    assert migrated["report"] is None and set(migrated["layers"]) == set(layers)
    expect(page.locator("#target")).to_contain_text("test_flow.py::test_timeout")
    # Migration also reset the report. Change the layout again, now keeping both run and SHA fixed.
    layers["analysis"]["paths"].reverse()
    reordered = save_layout(migrated["layout"])
    assert reordered["layout"] != migrated["layout"]
    assert reordered["revision"] == base and reordered["run"] == 0
    expect(page.locator("#target")).to_contain_text("test_flow.py::test_timeout")
    expect(page.locator(".run-summary")).to_have_count(0)
    assert page.url == address
    action(page, "branches")
    expect(page.locator("#modal p").filter(has_text="Git · helpdesk")).to_have_count(3)
    shot("navigation-layout")
    page.keyboard.press("Escape")


def verify_editor_changes(page, url, work, shot):
    """The editor follows its own head, replacing clean files but preserving a private draft."""
    git(work, "switch", "-qc", EDIT, "main")
    page.goto(project(url, EDIT, "#/edit"))
    field = page.locator('.ed-body input[data-field="0"]')
    expect(field).to_have_value("Приём заявок")

    def update(before, after):
        # Pause between polls while the remote peer commits and the server refreshes Git.
        with page.expect_response(api("head")) as response:
            page.clock.pause_at(page.evaluate("Date.now() / 1000") + 12)
        assert response.value.json()["revision"] == git(work, "rev-parse", "HEAD").strip()
        try:
            replace(work, "domain.atlas", before, after)
            revision = publish(work, EDIT, after)
            await_head(page, revision)
            with page.expect_response(api("files")) as files:
                page.clock.fast_forward(12000)
            assert files.value.json()["revision"] == revision
        finally:
            page.clock.resume()
        return revision

    first = update("Приём заявок", "Регистрация заявок")
    expect(field).to_have_value("Регистрация заявок")
    expect(page.locator(".ed-sha")).to_have_text(first[:8])
    local = "Личный вариант приёма"
    with page.expect_response(api("draft")) as saved:
        field.fill(local)
    assert saved.value.ok
    expect(page.locator(".ed-commit")).to_be_enabled()
    second = update("Регистрация заявок", "Регистрация обращений")
    expect(page.locator(".ed-banner")).to_contain_text(second[:8])
    expect(page.locator("[data-ed=merge]")).to_be_visible()
    expect(page.locator(".ed-commit")).to_be_disabled()
    expect(page.locator(".ed-sha")).to_have_text(first[:8])
    expect(field).to_have_value(local)
    draft = read(page, "files")["draft"]
    assert draft["revision"] == first and local in draft["changes"]["atlas/domain.atlas"]
    shot("navigation-draft")


def run(browser, workdir, width, output):
    state = Store(workdir)
    work, base, tip = fixture(state)
    passwords = {role: secrets.token_urlsafe(20) for role in ("developer", "guest", "owner")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        state.grant(role, "helpdesk", role)
    state.admin("owner")
    with serve(state) as url:
        with session(browser, width, output, "developer") as (page, shot), \
                session(browser, width, output, "guest") as (guest, guest_shot):
            for actor, role in ((page, "developer"), (guest, "guest")):
                actor.clock.install()
                login(actor, url, role, passwords[role])
            verify_working_history(page, url, base, tip, shot)
            verify_guest_history(guest, tip, guest_shot)
            print("OK", width, "history", flush=True)
            verify_share_step(page, guest, url, base, tip, guest_shot)
            verify_share_test(page, guest, url, shot)
            print("OK", width, "sharing", flush=True)
            verify_find_objects(page, url, shot)
            verify_find_code(page, guest, url, shot)
            print("OK", width, "search", flush=True)
            verify_connection(guest, state, url, base, guest_shot)
            verify_follow_branch(page, url, work, tip, shot)
            print("OK", width, "connection and Git", flush=True)
        with session(browser, width, output, "owner") as (page, shot):
            page.clock.install()
            login(page, url, "owner", passwords["owner"])
            verify_report_layout(page, url, workdir, base, shot)
            verify_editor_changes(page, url, work, shot)
            print("OK", width, "report, layout and editor", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1280, 390])
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        for width in args.width:
            with TemporaryDirectory() as workdir:
                run(browser, Path(workdir), width, args.screenshots)
        browser.close()
