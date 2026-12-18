"""Focus the current playback step without moving the architecture or revealing hidden layers."""

import argparse
from pathlib import Path
import re
import secrets
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_company import Store, sample, serve
from browser_explore import session, settled, sign_in
from browser_playback import command, selected_call, status


def layout(page):
    settled(page)
    return page.locator(".am-field").evaluate("""field => {
      const board = field.querySelector('.am-board'), box = board.getBoundingClientRect()
      return {
        level: board.dataset.level, scroll: [field.scrollLeft, field.scrollTop],
        nodes: Array.from(board.querySelectorAll('[data-node]'), node => {
          const r = node.getBoundingClientRect()
          return [node.dataset.node, r.x - box.x, r.y - box.y, r.width, r.height]
        }),
        paths: Array.from(board.querySelectorAll('.am-wire'), line => line.getAttribute('d')).sort()
      }
    }""")


def card(board, node, active):
    state = "pb-part" if active else "pb-muted"
    expect(board.locator(f".{state} > [data-node={node}]")).to_be_visible()


def whole_path(page):
    expect(command(page, "whole")).to_have_attribute("aria-pressed", "true")
    expect(command(page, "focus")).to_have_attribute("aria-pressed", "false")
    expect(page.locator(".am-board .pb-muted, .pb-part, .pb-step-wire, .pb-anchor")).to_have_count(0)


def verify_focus_commit(page, url, shot):
    """Repeated commit calls keep individual numbers and shared edges on the complete map."""
    page.goto(url + "#/architecture?test=qa_commit&step=denied&zoom=3&play=1&call=1")
    status(page, "paused")
    whole_path(page)
    board = page.locator(".am-board")
    field = page.locator(".am-field")
    settled(page)
    field.evaluate("el => el.scrollTo(el.scrollWidth, el.scrollHeight)")
    initial = layout(page)
    command(page, "focus").press("Enter")
    expect(command(page, "focus")).to_have_attribute("aria-pressed", "true")
    selected_call(page, "5.1", "POST /api/commit")
    card(board, "Editor", True)
    card(board, "Api", True)
    card(board, "Origin", False)
    active = board.locator(".am-wire.pb-step-wire")
    expect(active).to_have_count(1)
    expect(board.locator(".am-wire.am-on:not(.pb-step-wire)").first).to_have_css("opacity", "0.2")
    assert layout(page) == initial
    shortcut = page.locator(".pb-controls [data-pb=show-map]")
    if page.viewport_size["width"] <= 760:
        expect(shortcut).to_have_text("К шагу")
        expect(shortcut).to_be_in_viewport(ratio=1)
        shot("focus-panned")
        shortcut.click()
        selected_call(page, "5.1", "POST /api/commit")
        target = board.locator(".pb-now")
        expect(target if target.count() else board.locator(".pb-anchor")).to_be_in_viewport()
        centered = layout(page)
        assert centered["scroll"] != initial["scroll"]
        assert centered == {**initial, "scroll": centered["scroll"]}
        initial = centered
    else:
        expect(shortcut).to_be_hidden()
    shot("focus-denied")

    command(page, "next").click()
    selected_call(page, "6.1", "POST /api/commit")
    card(board, "Origin", True)
    expect(active).to_have_count(3)
    assert layout(page) == initial
    shot("focus-save")
    page.locator('.pb-body [data-pb-call="1"]').click()
    selected_call(page, "6.2", "git push")
    expect(active).to_have_count(3)
    assert layout(page) == initial
    shot("focus-push")

    command(page, "next").click()
    selected_call(page, "7.1", "POST /api/commit")
    card(board, "Origin", False)
    expect(active).to_have_count(1)
    assert layout(page) == initial
    page.locator(".pb-body [data-pb=show-map]").click()
    target = board.locator(".pb-now")
    expect(target if target.count() else board.locator(".pb-anchor")).to_be_in_viewport()
    located = layout(page)
    shot("focus-retry")
    command(page, "whole").click()
    whole_path(page)
    assert layout(page) == located
    selected_call(page, "7.1", "POST /api/commit")
    expect(page.locator(".pb-route h3")).to_have_text("Коммит тестировщика")
    params = parse_qs(urlsplit(page.url).fragment.partition("?")[2])
    assert params["test"] == ["qa_commit"] and params["step"] == ["retry"]
    shot("focus-whole")


def verify_focus_overview(page, url, shot):
    """Collapsed systems participate at the guest's level of access."""
    page.goto(url + "#/architecture?scenario=save_tests&step=denied&zoom=0&play=1")
    status(page, "paused")
    board = page.locator(".am-board")
    expect(board).to_have_attribute("data-level", "0")
    command(page, "focus").click()
    card(board, "Clients", True)
    card(board, "Server", True)
    card(board, "Git", False)
    shot("focus-overview")
    command(page, "next").click()
    card(board, "Git", True)
    expect(page.locator("[data-pb-coverage], [data-pb-number], [data-pb-call]")).to_have_count(0)
    expect(page.locator(".am-page")).not_to_contain_text(re.compile(r"qa_commit|Repo\.commit|POST /api/commit|git push|5\.1"))
    shot("focus-overview-save")
    command(page, "whole").click()
    whole_path(page)
    expect(board).to_have_attribute("data-level", "0")
    expect(page.locator(".am-page")).to_have_attribute("data-playing-step", "save")


def run(browser, work, widths, output):
    state = Store(work)
    sample(state, "atlas", "Сам Atlas")
    for role, check in (("developer", verify_focus_commit), ("guest", verify_focus_overview)):
        password = secrets.token_urlsafe(20)
        state.account(role, password, role + "@example.invalid")
        state.grant(role, "atlas", role)
        with serve(state) as url:
            for width in widths:
                with session(browser, width, output, "focus-" + role) as (page, shot):
                    check(page, sign_in(page, url, role, password), shot)
                print("OK", width, role, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280, 1024, 390])
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        run(browser, Path(work), args.width, args.screenshots)
        browser.close()
