"""Review repository findings and an anonymized test trace in a temporary Atlas."""

import argparse
import json
from pathlib import Path
import re
import secrets
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import read
from browser_company import Store, api, serve
from browser_explore import session, sign_in
from test_audit_api import (
    ATLAS, DESK, OLD, PROPOSED, WEBSITE, atlas_versions, bearer, finding, register_helpdesk,
)
from test_observations import demo_report


CASES = ("scan", "decisions", "observations", "restricted", "deviation")
VIEW = "[data-scan-view]"
DETAIL = "[data-scan-detail]"


def snapshot(shot, name, target, align="center"):
    target.evaluate("(el, block) => el.scrollIntoView({block})", align)
    shot("audit-" + name)


def decision_snapshot(shot, name, detail, state):
    snapshot(shot, name, detail, "start")
    expect(detail.locator(f'[data-state="{state}"]')).to_be_in_viewport(ratio=0.9)


def show_all(page, url):
    if page.url == url:
        page.reload()
    else:
        page.goto(url)
    expect(page.locator(VIEW)).to_be_visible()
    page.locator("[data-scan-filter]").select_option("all")


def back(page):
    control = page.locator("[data-scan-back]")
    if control.is_visible():
        control.click()
    expect(page.locator("[data-scan-search]")).to_be_visible()


def select(page, kind, ref):
    row = page.locator(f'[data-scan-id][data-kind="{kind}"][data-ref="{ref}"]')
    expect(row).to_have_count(1)
    row.click()
    detail = page.locator(DETAIL)
    expect(detail).to_be_visible()
    return detail


def action(page, name):
    return page.locator(f'[data-scan-action="{name}"]')


def save_decision(page, name):
    with page.expect_response(api("decision")) as response:
        action(page, name).click()
    assert response.value.ok, response.value.status
    return response.value.json()


def verify_scan(page, url, sha, shot):
    """Distinguish a missing implementation, a new route and a stale source range."""
    show_all(page, url)
    scope = page.locator("[data-scan-scope]")
    if not scope.evaluate("el => el.open"):
        scope.locator(":scope > summary").click()
    files = scope.locator(".rc-files > summary")
    expect(files).to_have_count(2)
    for summary in files.all():
        summary.click()
    for path in ("helpdesk/http.py", "helpdesk/legacy.sql", "tests/test_flow.py"):
        expect(scope.get_by_text(path, exact=True)).to_be_visible()
    expect(scope).to_contain_text("Язык не поддерживается")
    expect(page.locator(VIEW)).to_contain_text(sha[:8])
    snapshot(shot, "scope", scope.locator(":scope > summary"), "start")
    for label, path in (("files", "helpdesk/http.py"), ("limits", "helpdesk/legacy.sql")):
        entry = scope.get_by_text(path, exact=True)
        snapshot(shot, label, entry)
        expect(entry).to_be_in_viewport(ratio=0.9)
    scope.locator(":scope > summary").click()
    page.locator("[data-scan-kind]").select_option("route")
    page.locator("[data-scan-search]").fill("reopen")
    expect(page.locator("[data-scan-id]")).to_have_count(1)
    route = select(page, "route", "POST /api/reopen")
    expect(route).to_contain_text("POST /api/reopen")
    expect(route).to_contain_text("helpdesk/http.py")
    decision_snapshot(shot, "route", route, "pending")
    back(page)
    expect(page.locator("[data-scan-search]")).to_have_value("reopen")
    page.locator("[data-scan-search]").fill("")
    page.locator("[data-scan-kind]").select_option("all")
    missing = select(page, "implementation", "Work.deny")
    expect(missing).to_contain_text("Work.deny")
    expect(missing).to_contain_text("Нет привязки к реализации")
    expect(missing.locator('a[href="#/module/Work/deny"]')).to_contain_text("domain.atlas:41")
    expect(missing).to_contain_text("domain.atlas")
    expect(missing).to_contain_text("41")
    decision_snapshot(shot, "implementation", missing, "pending")
    back(page)
    marker = select(page, "marker", "unauthorized")
    expect(marker).to_contain_text("tests/test_flow.py")
    expect(marker).to_contain_text(re.compile(r"63\s*[:–-]\s*70"))
    expect(marker).to_contain_text(re.compile(r"65\s*[:–-]\s*72"))
    link = f"{WEBSITE}/blob/{sha}/tests/test_flow.py#L65-L72"
    expect(marker.locator(f'a[href="{link}"]').first).to_be_visible()
    decision_snapshot(shot, "marker", marker, "pending")


def verify_decisions(page, url, sha, shot):
    """A review records a decision. A task may only propose changes to the Atlas layer."""
    show_all(page, url)
    original = read(page, "reconcile")
    marker = finding(original, "marker", "unauthorized")
    detail = select(page, "marker", "unauthorized")
    accepted = save_decision(page, "accept")
    saved = finding(accepted, "marker", "unauthorized")
    assert saved["decision"]["action"] == "accept"
    expect(action(page, "reopen")).to_be_visible()
    expect(detail).to_contain_text(re.compile("Принят", re.I))
    decision_snapshot(shot, "accepted", detail, "accept")
    action(page, "task").click()
    task = page.locator("[data-scan-task]")
    expect(task).to_be_visible()
    expect(task).to_have_js_property("readOnly", True)
    document = json.loads(task.input_value())
    assert document["format"] == "atlas-agent-task/1"
    assert document["project"] == "helpdesk" and document["revision"] == document["commit"] == sha
    assert document["layout"] == original["layout"] and document["layer"] == "tests"
    assert document["allowedFiles"] == ["atlas/tests.atlas"] and ".atlas" in document["instruction"]
    assert document["finding"] == {k: v for k, v in marker.items() if k not in ("decision", "url")}
    assert document["finding"]["current"] == OLD and document["finding"]["proposed"] == PROPOSED
    snapshot(shot, "task", task)
    back(page)
    with page.expect_response(api("reconcile")) as refreshed:
        page.locator("[data-scan-refresh]").click()
    assert refreshed.value.ok and refreshed.value.request.method == "GET"
    after = refreshed.value.json()
    assert after["revision"] == read(page, "head")["revision"] == sha
    assert sorted(f["id"] for f in original["findings"]) == sorted(f["id"] for f in after["findings"])
    assert finding(after, "marker", "unauthorized") == saved
    page.locator("[data-scan-filter]").select_option("all")
    route = select(page, "route", "POST /api/reopen")
    action(page, "reject").click()
    field = page.locator("[data-scan-reason]")
    expect(field).to_be_visible()
    expect(field).to_have_js_property("required", True)
    action(page, "confirm").click()
    expect(field).to_be_focused()
    reason = "Предложение не учитывает отдельный сценарий повторного открытия."
    field.fill(reason)
    rejected = save_decision(page, "confirm")
    result = finding(rejected, "route", "POST /api/reopen")["decision"]
    assert result["action"] == "reject" and result["reason"] == reason
    expect(route).to_contain_text(reason)
    decision_snapshot(shot, "rejected", route, "reject")
    back(page)
    page.locator("[data-scan-filter]").select_option("reviewed")
    reviewed = page.locator("[data-scan-id]")
    expect(reviewed).to_have_count(2)
    snapshot(shot, "reviewed", page.locator("[data-scan-filter]"))
    for kind, ref in (("route", "POST /api/reopen"), ("marker", "unauthorized")):
        detail = select(page, kind, ref)
        restored = save_decision(page, "reopen")
        assert finding(restored, kind, ref)["decision"] is None
        expect(action(page, "accept")).to_be_visible()
        expect(action(page, "reject")).to_be_visible()
        expect(action(page, "reopen")).to_have_count(0)
        if kind == "route":
            back(page)
        else:
            decision_snapshot(shot, "reopened", detail, "pending")
    assert read(page, "reconcile")["findings"] == original["findings"]


def verify_observations(page, atlas, versions, shot):
    """Compare the CI outcome, separate checks and call evidence on two immutable tags."""
    first, second = versions
    page.goto(atlas + "&revision=" + first + "#/test/qa_commit")
    panel = page.locator("[data-observations]")
    expect(panel).to_have_attribute("data-obs-report", "passed")
    expect(panel).to_contain_text("Пройден")
    expect(page.locator("[data-action=branches] code")).to_have_text(first[:8])
    link = panel.locator("[data-obs-ci]")
    expect(link).to_have_attribute("href", "https://ci.example.org/runs/42")
    assert {"noreferrer", "noopener"} <= set(link.get_attribute("rel").split())
    snapshot(shot, "run", panel)
    panel.locator("summary[data-obs-open]").click()
    for check in ("scope", "denied", "published", "conflict"):
        expect(panel.locator(f"[data-obs-check={check}][data-obs-outcome=passed]")).to_be_visible()
    audit = panel.locator("[data-obs-check=audit][data-obs-outcome=unknown][data-obs-bound=false]")
    expect(audit).to_contain_text("Без привязки")
    expect(audit).to_contain_text("Нет данных")
    snapshot(shot, "checks", audit)
    denied = panel.locator('[data-obs-call="5.1"]')
    expect(denied.locator("[data-obs-status=error]")).to_be_visible()
    refusal = panel.locator("[data-obs-step=denied] h4")
    expect(refusal).to_contain_text("403")
    expect(refusal).to_contain_text("Подтверждено отчётом")
    expect(panel).to_contain_text("Ошибки операций, повторы и дополнительные вызовы")
    expect(panel.locator("[data-obs-first]")).to_contain_text("К первому событию")
    expect(denied).to_contain_text(re.compile(r"12\s*мс"))
    saved = panel.locator('[data-obs-call="6.1"]')
    expect(saved).to_contain_text(re.compile(r"21\s*мс"))
    expect(saved.locator("[data-obs-kind=repeat]")).to_contain_text(re.compile(r"32\s*мс"))
    snapshot(shot, "observed", saved)
    extra = panel.locator("[data-obs-step=save] [data-obs-kind=extra]")
    expect(extra).to_contain_text("GET /api/files")
    expect(extra).to_contain_text(re.compile(r"4\s*мс"))
    gap = panel.locator('[data-obs-call="6.2"]')
    expect(gap).to_contain_text("git push")
    expect(gap.locator("[data-obs-kind=unknown]")).to_be_visible()
    expect(gap).not_to_contain_text(re.compile(r"\d+\s*мс"))
    expect(panel.locator('[data-obs-call="7.1"] [data-obs-kind=unknown]')).to_be_visible()
    snapshot(shot, "unknown", gap)
    panel.locator("[data-obs-filter]").check()
    snapshot(shot, "operations", panel.locator("[data-obs-first]"))
    panel.locator("[data-obs-first]").click()
    expect(denied).to_be_focused()
    expect(gap).to_be_hidden()
    expect(saved.locator("[data-obs-kind=repeat]")).to_be_visible()
    expect(extra).to_be_visible()
    snapshot(shot, "differences", denied)

    page.goto(atlas + "&revision=" + first + "#/architecture?test=qa_commit&step=save&play=1&mode=run&zoom=3")
    expect(page.locator('.am-page[data-playing-step="save"]')).to_be_visible()
    expect(page.locator(".pb-controls")).to_have_attribute("data-pb-source", "run")
    expect(page.locator(".pb-calls")).to_contain_text("Сопоставление с трассой")
    checks = page.locator("details[data-pb-checks]")
    if not checks.evaluate("el => el.open"):
        checks.locator("summary").click()
    published = checks.locator("[data-pb-check=published][data-pb-recorded=true]")
    expect(published).to_be_visible()
    expect(published).to_contain_text("Пройден")
    snapshot(shot, "playback", published)
    back_to_test = page.locator(".pb-run-link")
    expect(back_to_test).to_have_attribute("href", "#/test/qa_commit/observations")
    back_to_test.click()
    expect(panel.locator("details[open] > summary[data-obs-open]")).to_be_visible()
    expect(denied.locator("[data-obs-status=error]")).to_be_visible()
    expect(panel).to_contain_text(first[:8])
    page.goto(atlas + "&revision=" + second + "#/test/qa_commit")
    expect(page.locator("[data-action=branches] code")).to_have_text(second[:8])
    expect(panel).to_have_attribute("data-obs-report", "unknown")
    expect(panel.locator("[data-obs-call], [data-obs-ci], [data-obs-report=passed]")).to_have_count(0)
    snapshot(shot, "absent", panel)


def verify_restricted(guest, reader, url, guest_shot, reader_shot):
    """A direct link cannot provide the guest with findings or the reader with edit controls."""
    guest.goto(url)
    error = guest.locator("[data-scan-error]")
    expect(error).to_be_visible()
    expect(guest.locator("[data-scan-id], [data-scan-scope], [data-scan-detail]")).to_have_count(0)
    expect(guest.locator("main")).not_to_contain_text("tests/test_flow.py")
    expect(guest.locator("main")).not_to_contain_text("POST /api/reopen")
    guest_shot("audit-guest")
    show_all(reader, url)
    detail = select(reader, "marker", "unauthorized")
    expect(detail).to_contain_text("tests/test_flow.py")
    for name in ("accept", "reject", "reopen", "confirm"):
        expect(action(reader, name)).to_have_count(0)
    decision_snapshot(reader_shot, "reader", detail, "pending")


def verify_deviation(page, url, revision, token, shot):
    """Compare two transitions, explicit absence, a bare prefix and another version."""
    from test_deviation import different_route

    report = different_route(revision)
    row, = report["results"]
    target = url + "?" + urlencode(DESK) + "&revision=" + revision + "#/test/regular"
    panel = page.locator("[data-observations]")
    delta = panel.locator("[data-deviation]")
    strip = page.locator(".path-strip")

    def publish():
        # Post as the CI client, without inheriting the interactive session.
        client = page.context.browser.new_context()
        try:
            response = client.request.post(url + "api/run?" + urlencode(DESK), data=report,
                                           headers={"Authorization": token})
            assert response.ok and response.json() == {"revision": revision}, response.status
        finally:
            client.close()
        if page.url == target:
            page.reload()
        else:
            page.goto(target)

    publish()
    expect(delta).to_have_attribute("data-deviation", "transition")
    expect(delta).to_contain_text("Совпали шаги 1–2")
    expect(delta).to_contain_text("Первое расхождение · Шаг 3")
    expect(delta).to_contain_text("job.assign")
    expect(delta).to_contain_text("job.expedite")
    expect(strip.locator("[data-route-result=matched]")).to_have_count(2)
    expect(strip.locator("[data-route-result=different]")).to_have_count(1)
    expect(strip.locator("[data-via=assigned]")).to_have_accessible_name(re.compile("Первое расхождение"))
    expect(strip.locator("[data-via=assigned] .tile use")).to_have_attribute("href", re.compile("#circle-alert$"))
    expect(strip.locator("[data-via=closed] .tile use")).to_have_attribute("href", re.compile("#workflow$"))
    expect(strip.locator("[data-via=closed][data-route-result]")).to_have_count(0)
    snapshot(shot, "deviation", panel)
    delta.get_by_role("button", name="К шагу 3").click()
    focus = page.locator("details[data-step=assigned][open] > summary")
    expect(focus).to_be_focused()
    expect(focus).to_be_in_viewport()
    expect(focus.locator(".step-name use")).to_have_attribute("href", re.compile("#circle-alert$"))
    note = focus.locator(".ob-step-diff")
    expect(note).to_have_text("Расхождение job.assign → job.expedite")
    expect(note).to_be_in_viewport(ratio=1)
    shot("audit-deviation-step")

    row["deviation"] = {"kind": "via", "step": "assigned", "observed": "received"}
    publish()
    expect(delta).to_have_attribute("data-deviation", "via")
    expect(delta).to_contain_text("Событие из шага ranked")
    expect(delta).to_contain_text("Событие из шага received")
    snapshot(shot, "deviation-via", panel)
    row.update(status="incomplete", steps=[], deviation={"kind": "missing", "step": "received"})
    publish()
    expect(delta).to_have_attribute("data-deviation", "missing")
    expect(delta).to_contain_text("Расхождение с первого шага")
    expect(delta).to_contain_text("Шаг не наблюдался")
    expect(strip.locator("[data-route-result=matched]")).to_have_count(0)
    snapshot(shot, "deviation-missing", panel)

    row.update(steps=["received", "ranked"])
    del row["deviation"]
    publish()
    expect(delta).to_have_attribute("data-deviation", "unknown")
    expect(delta).to_contain_text("Записаны шаги 1–2")
    expect(delta).to_contain_text("недостаточно")
    expect(strip.locator("[data-route-result=different]")).to_have_count(0)
    snapshot(shot, "deviation-partial", panel)
    page.goto(url + "?project=helpdesk&branch=main#/test/regular")
    expect(panel).to_have_attribute("data-obs-report", "unknown")
    expect(panel).to_contain_text("Для этой версии нет данных о запуске")
    expect(delta).to_have_count(0)
    expect(strip.locator("[data-route-result]")).to_have_count(0)


def run(browser, work, widths, output, cases):
    state = Store(work)
    scan = register_helpdesk(state)
    versions = atlas_versions(state)
    passwords = {role: secrets.token_urlsafe(20) for role in ("owner", "guest", "viewer")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        for project in ("helpdesk", "atlas"):
            state.grant(role, project, role)
    with serve(state) as url:
        setup = browser.new_context()
        try:
            for endpoint, target, payload in (("scan", DESK, scan), ("run", ATLAS, demo_report(versions[0]))):
                response = setup.request.post(
                    url + "api/" + endpoint + "?" + urlencode(target), data=payload,
                    headers={"Authorization": bearer(state, target["project"])},
                )
                assert response.ok and response.json() == {"revision": payload["revision"]}, (
                    endpoint, response.status, response.text()[:300]
                )
        finally:
            setup.close()
        desk = url + "?" + urlencode(DESK) + "#/reconcile"
        atlas = url + "?" + urlencode(ATLAS)
        for width in widths:
            with session(browser, width, output, "audit") as (page, shot):
                external = []

                def limit_requests(route):
                    if urlsplit(route.request.url).netloc == urlsplit(url).netloc:
                        route.continue_()
                    else:
                        external.append(route.request.url)
                        route.abort()

                page.route("**/*", limit_requests)
                sign_in(page, url, "owner", passwords["owner"])
                for case in cases:
                    if case == "scan":
                        verify_scan(page, desk, scan["revision"], shot)
                    elif case == "decisions":
                        verify_decisions(page, desk, scan["revision"], shot)
                    elif case == "observations":
                        verify_observations(page, atlas, versions, shot)
                    elif case == "deviation":
                        verify_deviation(page, url, scan["revision"], bearer(state, "helpdesk"), shot)
                    elif case == "restricted":
                        with session(browser, width, output, "guest") as (guest, guest_shot), \
                                session(browser, width, output, "viewer") as (reader, reader_shot):
                            sign_in(guest, url, "guest", passwords["guest"])
                            sign_in(reader, url, "viewer", passwords["viewer"])
                            verify_restricted(guest, reader, desk, guest_shot, reader_shot)
                    assert not external, external
                    print("OK", width, case, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280, 1024, 390])
    parser.add_argument("--case", choices=CASES, nargs="+", default=CASES)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots, args.case)
        finally:
            browser.close()
