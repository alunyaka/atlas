"""Play scenarios from the loaded workspace. Only test setup submits CI fixtures."""

import argparse
import os
from pathlib import Path
import re
import secrets
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import read, request_url
from browser_company import ROOT, Store, api, sample, serve
from browser_explore import camera, select_view, session, settled, sign_in
from browser_review import review


CONTROLS = ".pb-controls"
BODY = ".pb-body"
SLIDER = "input[type=range][data-pb-position]"
POSITION = "#/architecture?test=qa_commit&step=save&zoom=3&play=1&call=2"
CASES = ("commit", "link", "outcome", "delivery", "guest", "report")


def command(page, action):
    return page.locator(f'[data-pb="{action}"]')


def status(page, value, source="model"):
    controls = page.locator(CONTROLS)
    expect(controls).to_have_attribute("data-pb-status", value)
    expect(controls).to_have_attribute("data-pb-source", source)


def frame(page, step, before, after):
    expect(page.locator(".am-page.is-playing")).to_have_attribute("data-playing-step", step)
    current = page.locator(f'{BODY} [data-pb-frame="{step}"]')
    expect(current).to_be_visible()
    expect(current.locator("[data-pb-before]")).to_have_attribute("data-pb-before", before)
    expect(current.locator("[data-pb-after]")).to_have_attribute("data-pb-after", after)
    return current


def selected_call(page, number, label):
    expect(page.locator(".am-page")).to_have_attribute("data-playing-call", number)
    button = page.locator(f'{BODY} [data-pb-number="{number}"]')
    expect(button).to_have_attribute("aria-pressed", "true")
    expect(button).to_contain_text(label)
    expect(page.locator(f"{BODY} [data-pb-call][aria-pressed=true]")).to_have_count(1)
    board = page.locator(".am-board")
    expect(board).to_have_attribute("data-level", "3")
    # Stacked layouts may elide a wire label when no slot is free.
    wire = board.locator(f'[data-pb-number="{number}"]')
    if page.viewport_size["width"] >= 1024 or wire.count():
        expect(wire).to_have_class(re.compile(r"\bpb-now\b"))
        expect(board.locator("[data-pb-number].pb-now")).to_have_count(1)


def committed_path(page):
    expect(page.locator("[data-pb-coverage]")).to_contain_text("4 из 5")
    expect(page.locator("[data-pb-gap=audit]")).to_be_visible()
    assert parse_qs(urlsplit(page.url).fragment.partition("?")[2])["test"] == ["qa_commit"]


def expand(page, selector):
    section = page.locator(selector)
    if not section.evaluate("el => el.open"):
        section.locator(":scope > summary").click()
    expect(section).to_have_js_property("open", True)
    return section


def checks(page):
    return expand(page, "details[data-pb-checks]")


def snapshot(page, shot, name, target=BODY):
    if page.viewport_size["width"] <= 760:
        page.locator(target).evaluate("el => el.scrollIntoView({block:'start'})")
    elif target in (BODY, CONTROLS):
        page.locator(".am-inspector").evaluate("el => el.scrollTop = 0")
    else:
        page.locator(target).evaluate("el => el.scrollIntoView({block:'center'})")
    shot("play-" + name)


def start(page, panel=".am-details"):
    trigger = page.locator(f"{panel} [data-pb-start]")
    expect(trigger).to_be_visible()
    trigger.click()
    status(page, "playing")
    command(page, "toggle").click()
    status(page, "paused")


def project_state(page):
    source = read(page, "workspace")["source"]
    return source["revision"], source["run"]


def setup_report(page, home, test, result, steps, confirmed):
    source = read(page, "workspace")["source"]
    project = source["project"]
    report = {
        "revision": source["revision"], "created": "2026-03-31T12:00:00Z", "environment": "playback-ci",
        "results": [{"test": test, "status": result, "steps": steps, "checks": confirmed}],
    }
    if source["report"] != report:
        token = subprocess.check_output(
            [sys.executable, "-m", "tools.admin", "ci-token", project],
            cwd=ROOT, env=dict(os.environ, ATLAS_HOME=str(home)), text=True, timeout=10,
        ).strip()
        response = page.request.post(request_url(page, "run"), data=report, headers={"Authorization": "Bearer " + token})
        assert response.ok and response.json()["revision"] == source["revision"]
        page.reload()
    assert read(page, "workspace")["source"]["report"] == report
    return report["revision"]


def verify_commit(page, main, shot):
    """Track one occurrence at a time and exercise an entire background polling interval."""
    page.goto(main + "#/architecture?test=qa_commit&step=denied&zoom=3")
    assert "revision" not in parse_qs(urlsplit(page.url).query)
    expect(page.locator(".am-details [data-pb-start]")).to_be_visible()
    settled(page)
    original = project_state(page)
    requests = []

    def observe(request):
        requests.append((request.method, request.url))

    def check_poll(response):
        assert response.ok and response.request.method == "GET"
        # Reading the full JSON body also synchronizes with request completion.
        head = response.json()
        assert (head["revision"], head["run"]) == original

    # The live branch polls every 10 seconds. Freeze the clock across both
    # boundaries so a normal poll outside playback cannot race the listener.
    with page.expect_response(api("head")) as before:
        page.clock.pause_at(page.evaluate("Date.now() / 1000") + 12)
    check_poll(before.value)
    page.on("request", observe)
    try:
        start(page)
    finally:
        page.clock.resume()
    expect(page.locator("select[data-pb-mode]")).to_have_count(0)
    expect(page.locator(".pb-no-report")).to_contain_text("нет отчёта")
    page.clock.fast_forward(12000)
    status(page, "paused")
    denied = frame(page, "denied", "Working", "Working")
    expect(denied.locator("[data-pb-when]")).to_contain_text("403")
    selected_call(page, "5.1", "POST /api/commit")
    committed_path(page)
    snapshot(page, shot, "denied")
    snapshot(page, shot, "controls", CONTROLS)
    page.locator("[data-pb-gap=audit]").click()
    details = page.locator("details[data-pb-checks]")
    expect(details).to_have_js_property("open", True)
    expect(details.locator("[data-pb-check=audit][data-pb-kind=missing]")).to_be_visible()
    for key in ("scope", "denied", "published", "conflict"):
        expect(details.locator(f"[data-pb-check={key}]")).to_have_attribute("data-pb-kind", "selected")
    snapshot(page, shot, "checks", "details[data-pb-checks]")
    field = page.locator(".am-field")
    field.evaluate("el => el.scrollTo(24, 32)")
    settled(page)
    initial = camera(field)
    command(page, "next").click()
    saved = frame(page, "save", "Working", "Saved")
    expect(saved).to_have_attribute("data-pb-ref", "Branch.save")
    selected_call(page, "6.1", "POST /api/commit")
    committed_path(page)
    expect(details).to_have_js_property("open", True)
    snapshot(page, shot, "save")
    page.locator(f'{BODY} [data-pb-call="1"]').click()
    status(page, "paused")
    selected_call(page, "6.2", "git push")
    snapshot(page, shot, "push")
    command(page, "next").click()
    retry = frame(page, "retry", "Saved", "Unchanged")
    expect(retry.locator("[data-pb-when]")).to_contain_text("409")
    selected_call(page, "7.1", "POST /api/commit")
    committed_path(page)
    snapshot(page, shot, "retry")
    command(page, "previous").click()
    frame(page, "save", "Working", "Saved")
    slider = page.locator(SLIDER)
    handle = slider.element_handle()
    slider.press("ArrowLeft")
    expect(slider).to_have_value("5")
    slider.press("ArrowRight")
    expect(slider).to_have_value("6")
    assert handle.evaluate("el => el.isConnected && document.activeElement === el")
    status(page, "paused")
    committed_path(page)
    assert camera(field) == initial
    command(page, "toggle").click()
    panel = review(page, "risk")
    panel.locator("[data-review-close]").click()
    status(page, "paused")
    frame(page, "save", "Working", "Saved")
    speed = page.locator("select[data-pb-speed]")
    speed.select_option("2")
    expect(speed).to_have_value("2")
    page.locator(f'{BODY} [data-pb-call="1"]').click()
    selected_call(page, "6.2", "git push")
    command(page, "toggle").click()
    status(page, "playing")
    page.clock.run_for(5000)
    status(page, "ended")
    frame(page, "retry", "Saved", "Unchanged")
    committed_path(page)
    snapshot(page, shot, "end", CONTROLS)
    page.clock.pause_at(page.evaluate("Date.now() / 1000") + 12)
    try:
        command(page, "restart").click()
        expect(slider).to_have_value("1")
        command(page, "close").click()
        expect(page.locator(".am-page.is-playing")).to_have_count(0)
        page.remove_listener("request", observe)
        assert not requests, requests
        with page.expect_response(api("head")) as after:
            page.clock.fast_forward(12000)
        check_poll(after.value)
    finally:
        page.clock.resume()
    assert project_state(page) == original


def verify_link(page, atlas, shot):
    """Open and reload a pinned second call, then return to the same test and step."""
    page.goto(atlas + POSITION)
    for attempt in range(2):
        if attempt:
            page.reload()
        status(page, "paused")
        page.clock.fast_forward(5000)
        frame(page, "save", "Working", "Saved")
        selected_call(page, "6.2", "git push")
        committed_path(page)
        params = parse_qs(urlsplit(page.url).fragment.partition("?")[2])
        assert params["call"] == ["2"] and params["step"] == ["save"] and params["play"] == ["1"]
        assert urlsplit(page.url).query == urlsplit(atlas).query
    snapshot(page, shot, "link", CONTROLS)
    page.keyboard.press("Escape")
    expect(page.locator(".am-page.is-playing")).to_have_count(0)
    expect(page.locator(".am-details [data-scenario]")).to_have_value("save_tests")
    for key in ("[data-test=qa_commit]", "[data-step=save]"):
        expect(page.locator(".am-details " + key)).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".am-board")).to_have_attribute("data-level", "3")
    select_view(page, "scenarios")
    start(page, ".am-projection")
    frame(page, "save", "Working", "Saved")
    expect(page.locator(".am-projection [data-p-step=save][aria-pressed=true]").first).to_be_visible()
    snapshot(page, shot, "projection", ".am-projection")
    command(page, "close").click()


def verify_outcome(page, shop, home, shot):
    """The other outcome shares a prefix, but has its own assertions and no result."""
    page.goto(shop + "#/architecture?test=add_to_korzina&step=put&zoom=3")
    setup_report(page, home, "add_to_korzina", "passed", ["view", "put"], ["item", "quantity"])
    start(page)
    frame(page, "put", "Viewing", "Added")
    expect(page.locator("select[data-pb-mode] option[value=run]")).to_have_count(1)
    command(page, "toggle").click()
    command(page, "branches").click()
    status(page, "paused")
    outcome = page.locator("[data-pb-branch=sold_out]")
    expect(outcome).to_contain_text("Остаток стал нулевым")
    snapshot(page, shot, "branches")
    outcome.click()
    status(page, "paused")
    frame(page, "refuse", "Viewing", "SoldOut")
    expect(page.locator("select[data-pb-mode], [data-pb-report]")).to_have_count(0)
    params = parse_qs(urlsplit(page.url).fragment.partition("?")[2])
    assert params["scenario"] == ["sold_out"] and "test" not in params
    section = checks(page)
    expect(section.locator("[data-pb-check]")).to_have_count(2)
    for key in ("unchanged", "warning"):
        expect(section.locator(f"[data-pb-check={key}][data-pb-kind=missing]")).to_be_visible()
    snapshot(page, shot, "sold-out")
    command(page, "return").click()
    frame(page, "put", "Viewing", "Added")
    expect(page.locator("select[data-pb-mode] option[value=run]")).to_have_count(1)
    assert parse_qs(urlsplit(page.url).fragment.partition("?")[2])["test"] == ["add_to_korzina"]
    expect(checks(page).locator("[data-pb-kind=selected]")).to_have_count(2)
    snapshot(page, shot, "return")
    command(page, "close").click()
    expect(page.locator(".am-details [data-scenario]")).to_have_value("shopping")
    expect(page.locator(".am-details [data-test=add_to_korzina]")).to_have_attribute("aria-pressed", "true")


def verify_delivery(page, market, shot):
    """Reconstruct two sellers and two parcels from independent instances and explicit via edges."""
    page.goto(market + "#/architecture?view=scenarios&scenario=split_delivery&step=pack_a")
    start(page, ".am-projection")
    seller = frame(page, "pack_a", "Waiting", "Packed")
    expect(seller.locator("[data-pb-via]")).to_have_attribute("data-pb-via", "2")
    expect(seller).to_contain_text("Путь не задан")
    expect(page.locator(f"{BODY} [data-pb-call]")).to_have_count(0)
    states = expand(page, "details[data-pb-states]")

    def instances(a, b, parcel_a="Waiting", parcel_b="Waiting"):
        for key, value in (("seller_a", a), ("seller_b", b), ("parcel_a", parcel_a), ("parcel_b", parcel_b)):
            row = states.locator(f"[data-pb-instance={key}]")
            expect(row).to_have_attribute("data-pb-state", value)
            expect(row).to_be_visible()

    instances("Packed", "Waiting")
    snapshot(page, shot, "seller-a")
    command(page, "next").click()
    second = frame(page, "pack_b", "Waiting", "Packed")
    expect(second.locator("[data-pb-via]")).to_have_attribute("data-pb-via", "2")
    instances("Packed", "Packed")
    snapshot(page, shot, "seller-b")
    command(page, "next").click()
    first = frame(page, "send_a", "Waiting", "Transit")
    expect(first.locator("[data-pb-via]")).to_have_attribute("data-pb-via", "3")
    instances("Packed", "Packed", "Transit", "Waiting")
    snapshot(page, shot, "parcels", "details[data-pb-states]")
    command(page, "next").click()
    frame(page, "send_b", "Waiting", "Transit")
    instances("Packed", "Packed", "Transit", "Transit")
    page.locator(SLIDER).fill("3")
    frame(page, "pack_a", "Waiting", "Packed")
    instances("Packed", "Waiting")
    status(page, "paused")
    command(page, "close").click()


def verify_guest(owner, guest, atlas, owner_shot, guest_shot):
    """Neither hidden layers nor a crafted link should disclose test or call metadata."""
    route = "#/architecture?scenario=save_tests&test=qa_commit&step=denied&zoom=3&play=1&call=1"
    for page, suffix, shot in ((owner, "&hide=code&hide=tests", owner_shot), (guest, "", guest_shot)):
        page.goto(atlas + route + suffix)
        status(page, "paused")
        denied = frame(page, "denied", "Working", "Working")
        expect(denied).to_contain_text("Создать коммит")
        expect(denied.locator("[data-pb-when]")).to_contain_text("403")
        expect(denied).to_contain_text("Рабочая ветка")
        controls = page.locator(CONTROLS)
        expect(controls.locator("[data-pb-mode], [data-pb-coverage], [data-pb-gap]")).to_have_count(0)
        expect(page.locator("[data-pb-report], [data-pb-number], [data-pb-call]")).to_have_count(0)
        expect(page.locator('.am-page[data-playing-call]:not([data-playing-call=""])')).to_have_count(0)
        section = checks(page)
        expect(section.locator("[data-pb-check][data-pb-kind=hidden]")).to_have_count(5)
        for area in (controls, page.locator(BODY)):
            visible = area.evaluate("""el => [el.innerText, ...Array.from(el.querySelectorAll('[title],[aria-label]'),
                item => [item.title, item.getAttribute('aria-label')].join(' '))].join(' ')""")
            assert not re.search(r"qa_commit|Repo\.commit|POST /api/commit|git push|test_company\.py|5\.1|4 из 5", visible)
        snapshot(page, shot, "disabled" if suffix else "guest")
        command(page, "close").click()
    owner.goto(atlas + POSITION)
    selected_call(owner, "6.2", "git push")
    owner.locator("[data-overlay=code]").uncheck()
    status(owner, "paused")
    expect(owner.locator(".am-page")).to_have_attribute("data-playing-call", "")
    expect(owner.locator("[data-pb-number], [data-pb-call]")).to_have_count(0)
    expect(owner.locator(BODY)).not_to_contain_text("git push")
    expect(owner.locator("[data-pb-coverage]")).to_contain_text("qa_commit")
    owner.locator("[data-overlay=tests]").uncheck()
    expect(owner.locator("[data-pb-coverage], [data-pb-gap], [data-pb-mode]")).to_have_count(0)
    expect(owner.locator(CONTROLS)).not_to_contain_text(re.compile(r"qa_commit|4 из 5"))
    frame(owner, "save", "Working", "Saved")
    snapshot(owner, owner_shot, "layers", CONTROLS)
    owner.locator("[data-overlay=scenarios]").uncheck()
    expect(owner.locator(".am-page.is-playing, [data-pb-frame], [data-pb-position]")).to_have_count(0)


def verify_report(page, atlas, home, shot):
    """Use only the five recorded steps and the single recorded check as evidence."""
    page.goto(atlas + "#/architecture?test=qa_commit&step=open&zoom=3&play=1")
    revision = setup_report(page, home, "qa_commit", "failed",
                            ["login", "protected", "create", "open", "denied"], ["denied"])
    status(page, "paused")
    mode = page.locator("select[data-pb-mode]")
    expect(mode).to_have_value("model")
    mode.select_option("run")
    status(page, "paused", "run")
    report = page.locator("[data-pb-report=failed][data-pb-partial=true]")
    expect(report).to_have_attribute("data-pb-count", "5")
    expect(report).to_contain_text("playback-ci")
    expect(report).to_contain_text(revision[:8])
    expect(page.locator(SLIDER)).to_have_attribute("max", "5")
    snapshot(page, shot, "report")
    command(page, "toggle").click()
    page.clock.run_for(9000)
    status(page, "ended", "run")
    denied = frame(page, "denied", "Working", "Working")
    expect(denied).to_contain_text("В отчёте не подтверждены")
    expect(page.locator(f"{BODY} [data-pb-call], .am-board .pb-now")).to_have_count(0)
    section = checks(page)
    expect(section.locator("[data-pb-recorded=true]")).to_have_count(1)
    expect(section.locator("[data-pb-check=denied]")).to_have_attribute("data-pb-recorded", "true")
    for key in ("scope", "published", "conflict", "audit"):
        expect(section.locator(f"[data-pb-check={key}]")).to_have_attribute("data-pb-recorded", "false")
    expect(command(page, "continue")).to_be_visible()
    snapshot(page, shot, "boundary")
    snapshot(page, shot, "recorded", "details[data-pb-checks]")
    command(page, "continue").click()
    status(page, "paused")
    frame(page, "save", "Working", "Saved")
    expect(mode).to_have_value("model")
    expect(page.locator("[data-pb-recorded]")).to_have_count(0)
    selected_call(page, "6.1", "POST /api/commit")
    committed_path(page)
    snapshot(page, shot, "continue")
    # Re-entering the report from an unrecorded step must stop immediately.
    mode.select_option("run")
    status(page, "ended", "run")
    expect(page.locator(SLIDER)).to_have_value("5")
    frame(page, "denied", "Working", "Working")
    expect(command(page, "continue")).to_be_visible()


def run(browser, work, widths, output, cases):
    state = Store(work)
    projects = {"atlas": "Сам Atlas", "storefront": "Интернет-магазин", "marketplace": "Маркетплейс"}
    for project, title in projects.items():
        sample(state, project, title, audit_demo=False)  # Exercise the original v1/v2 pair with an uncovered audit.
    passwords = {role: secrets.token_urlsafe(20) for role in ("owner", "guest")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        for project in projects:
            state.grant(role, project, role)
    with serve(state) as url:
        main = url + "?project=atlas&branch=main"
        shop = url + "?project=storefront&branch=main"
        market = url + "?project=marketplace&branch=main"
        regular = [case for case in cases if case != "report"]
        # Every width observes Atlas without a report before any partial results arrive.
        for phase in (regular, ["report"] if "report" in cases else []):
            if not phase:
                continue
            for width in widths:
                with session(browser, width, output, "playback") as (page, shot):
                    page.clock.install()
                    atlas = sign_in(page, url, "owner", passwords["owner"])
                    for case in phase:
                        if case == "commit":
                            verify_commit(page, main, shot)
                        elif case == "link":
                            verify_link(page, atlas, shot)
                        elif case == "outcome":
                            verify_outcome(page, shop, work, shot)
                        elif case == "delivery":
                            verify_delivery(page, market, shot)
                        elif case == "guest":
                            with session(browser, width, output, "playback-guest") as (guest, guest_shot):
                                sign_in(guest, url, "guest", passwords["guest"])
                                verify_guest(page, guest, atlas, shot, guest_shot)
                        elif case == "report":
                            verify_report(page, atlas, work, shot)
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
