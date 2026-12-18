"""Exercise the product map with the full Atlas, shop and help desk demo repositories."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import secrets
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import read
from browser_company import Store, api, sample, serve
from browser_explore import session, sign_in


STEPS = ["login", "protected", "create", "open", "denied", "save", "retry"]


def params(page):
    return parse_qs(urlsplit(page.url).fragment.partition("?")[2])


def search(page):
    page.keyboard.press("/")
    query = page.locator("#query")
    expect(query).to_be_focused()
    return query


def level(page, number):
    page.locator(f'.am-zoom button[data-level="{number}"]').click()
    expect(page.locator(".am-board")).to_have_attribute("data-level", str(number))


def verify_navigate(page, shot):
    """Select a scenario from scoped results, then keep it across panel and locale changes."""
    find = page.locator
    expect(find('.am-board[data-level="1"]')).to_be_visible()
    expect(find(".studio-heading h1")).to_have_text("Сам Atlas")
    expect(find(".am-inspector")).to_be_hidden()
    shot("start")
    query = search(page)
    for group in ("requirements", "scenarios", "tests", "handlers", "components"):
        expect(find(f"nav [data-group={group}]")).to_be_visible()
    group = find("nav [data-group=scenarios]")
    expect(group).to_have_attribute("aria-expanded", "false")
    group.click()
    item = find("nav [data-map-entry=scenario][data-id=save_tests]")
    expect(item).to_contain_text("Коммит тестировщика")
    expect(item).to_be_visible()
    group.click()
    expect(item).to_be_hidden()
    query.fill("коммит")
    groups = find("nav [data-group]")
    all_types = groups.evaluate_all("els => els.map(el => el.dataset.group)")
    assert len(all_types) > 1 and "scenarios" in all_types
    find("[data-search-scope=scenarios]").click()
    expect(find("[data-search-scope=scenarios]")).to_have_attribute("aria-pressed", "true")
    expect(groups).to_have_count(1)
    expect(groups).to_have_attribute("data-group", "scenarios")
    expect(item).to_be_visible()
    shot("search")
    find("[data-search-scope=all]").click()
    assert groups.evaluate_all("els => els.map(el => el.dataset.group)") == all_types
    item.click()
    inspector = find(".am-inspector")
    compact = 931 <= page.viewport_size["width"] <= 1300
    for index, opened in enumerate((True, False, True)):
        if index:
            find("[data-panel]").click()
        expect(inspector).to_be_visible(visible=opened)
        assert find("body").evaluate("el => el.classList.contains('collapsed')") == (opened and compact)
        expect(inspector.locator("[data-scenario]")).to_have_value("save_tests")
    for language, label in (("en", "Services"), ("ru", "Сервисы")):
        find("[data-action=account]").click()
        with page.expect_navigation():
            find("select[data-language]").select_option(language)
        expect(find("html")).to_have_attribute("lang", language)
        expect(find('.am-zoom button[data-level="1"]')).to_have_text(label)
        expect(find(".studio-heading h1")).to_have_text("Коммит тестировщика")
        expect(inspector.locator("[data-scenario]")).to_have_value("save_tests")
        assert params(page)["scenario"] == ["save_tests"]
        shot(language)


def verify_trace(page, atlas, shot):
    """Keep the whole test route while inspecting one occurrence of a repeated call."""
    find = page.locator
    meta = find(".studio-meta")
    route = find(".sr-route")
    steps = route.locator("[data-sr-step]")
    current = route.locator("[data-sr-step=save][aria-pressed=true]")
    source = read(page, "workspace")["source"]
    assert source["report"] is None
    search(page).fill("qa_commit")
    find("nav [data-map-entry=test][data-id=qa_commit]").click()
    expect(find(".am-page.am-tracing")).to_be_visible()
    expect(steps).to_have_count(len(STEPS))
    assert steps.evaluate_all("els => els.map(el => el.dataset.srStep)") == STEPS
    expect(meta).to_contain_text("С тестами · 5 из 5")
    expect(meta).to_contain_text("Этот тест · 4 из 5")
    expect(meta).to_contain_text("Нет отчёта")
    expect(meta).not_to_contain_text("Подтверждено")
    expect(find(".am-checks .am-hit")).to_have_count(4)
    expect(find('.am-checks a[href$="/audit"]')).to_contain_text("Другой тест")
    shot("test")
    find("[data-panel]").click()
    route.locator("[data-sr-step=save]").click()
    for number, node in enumerate(("Server", "Api", "Sessions", "Origin")):
        level(page, number)
        expect(find(f".am-board [data-node={node}]")).to_be_visible()
        expect(current).to_be_visible()
        assert params(page)["step"] == ["save"] and params(page)["test"] == ["qa_commit"]
        shot(f"zoom-{number}")
    find("[data-sr-toggle]").click()
    listing = find(".sr-list")
    expect(listing).to_be_visible()
    expect(listing.locator("[data-sr-row]")).to_have_count(7)
    for number, key in ((5, "denied"), (6, "save"), (7, "retry")):
        row = listing.locator(f"[data-sr-row={key}]")
        expect(row.locator(f'[data-sr-call="{number}.1"]')).to_contain_text("POST /api/commit")
    row = listing.locator("[data-sr-row=save][aria-current=step]")
    expect(row.locator('[data-sr-call="6.2"]')).to_contain_text("git push")
    assert row.inner_text().index("POST /api/commit") < row.inner_text().index("git push")
    handler = row.locator('[data-open-source="code:Branch.save"]')
    expect(handler).to_contain_text("Repo.commit")
    shot("list")
    with page.expect_response(api("file")) as opened:
        handler.click()
    assert opened.value.ok
    query = parse_qs(urlsplit(opened.value.url).query)
    assert query["revision"] == [source["revision"]] and query["ref"] == ["code:Branch.save"]
    expect(find("dialog[open]")).to_contain_text("tools/repo.py")
    expect(find(".source-code .highlight")).to_contain_text("def commit(")
    shot("source")
    page.keyboard.press("Escape")
    find("[data-sr-toggle]").click()
    expect(listing).to_be_hidden()
    expect(current).to_be_visible()
    assert params(page)["test"] == ["qa_commit"]
    route.locator("[data-sr-whole]").click()
    assert "step" not in params(page) and params(page)["test"] == ["qa_commit"]
    expect(steps).to_have_count(7)
    expect(route.locator("[data-sr-step][aria-pressed=true]")).to_have_count(0)
    shot("whole")
    route.locator("[data-sr-tests]").click()
    find(".am-tests [data-test=qa_commit_audit]").click()
    expect(meta).to_contain_text("Этот тест · 1 из 5")
    expect(meta).to_contain_text("С тестами · 5 из 5")
    expect(find(".am-checks .am-hit")).to_have_count(1)
    expect(find('.am-checks a[href$="/audit"] .am-hit')).to_be_visible()
    assert steps.evaluate_all("els => els.map(el => el.dataset.srStep)") == STEPS
    shot("audit")
    cases = {"qa_commit": ["scope", "denied", "published", "conflict"], "qa_commit_audit": ["audit"]}
    revisions = {source["revision"]}
    for tag, test, linked in (("before", "qa_commit", 4), ("after", "qa_commit_audit", 5)):
        page.goto(atlas + f"&tag=demo-audit-{tag}#/architecture?test={test}&zoom=1")
        expect(meta).to_contain_text(f"С тестами · {linked} из 5")
        expect(meta).to_contain_text("Тест пройден")
        expect(meta).to_contain_text(f"Подтверждено · {len(cases[test])} из 5")
        tagged = read(page, "workspace")["source"]
        report = tagged["report"]
        assert tagged["revision"] == report["revision"] not in revisions
        revisions.add(tagged["revision"])
        results = {row["test"]: row for row in report["results"]}
        assert set(results) == ({"qa_commit"} if tag == "before" else set(cases))
        assert results[test]["status"] == "passed"
        assert results[test]["outcomes"] == {key: "passed" for key in cases[test]}
        shot("report-" + tag)


def verify_layers(page, shop, shot):
    """Switch outcomes, exercise all eight combinations and retain the refused purchase."""
    page.goto(shop)
    find = page.locator
    expect(find('.am-board[data-level="0"]')).to_be_visible()
    expect(find(".studio-heading h1")).to_have_text("Добавление товара")
    level(page, 3)
    find("[data-sr-step=put]").click()
    active = find(".am-wire-label.am-on")
    expect(active.filter(has_text="INSERT")).to_be_visible()
    expect(find("[data-node=Basket].used")).to_be_visible()
    expect(find(".studio-meta")).to_contain_text("С тестами · 2 из 2")
    shot("shop")
    search(page)
    find("nav [data-map-entry=scenario][data-id=sold_out]").click()
    find("[data-sr-step=refuse]").click()
    expect(find(".studio-heading h1")).to_have_text("Последний экземпляр продан")
    expect(find(".studio-meta")).to_contain_text("С тестами · 0 из 2")
    expect(find(".am-checks .am-warning")).to_have_count(2)
    for key in ("unchanged", "warning"):
        expect(find(f'.am-checks a[href$="/{key}"]')).to_contain_text("Без теста")
    shot("sold-out")
    controls = {key: find(f"[data-overlay={key}]") for key in ("scenarios", "code", "tests")}
    enabled = set(controls)
    visited = set()
    for key in ("code", "tests", "code", "scenarios", "code", "tests", "code", "scenarios"):
        controls[key].locator("..").click()
        enabled ^= {key}
        assert {name for name, control in controls.items() if control.is_checked()} == enabled
        assert set(params(page).get("hide", [])) == set(controls) - enabled
        assert find(".sr-route [data-sr-step=refuse]").is_visible() == ("scenarios" in enabled)
        assert find(".am-details .am-tests").is_visible() == ("tests" in enabled)
        assert find(".am-board .am-method").first.is_visible() == ("code" in enabled)
        assert params(page)["scenario"] == ["sold_out"] and params(page)["step"] == ["refuse"]
        visited.add(frozenset(enabled))
        if not enabled:
            shot("layers-off")
    assert len(visited) == 8
    expect(find("[data-sr-step=refuse]")).to_have_attribute("aria-pressed", "true")
    expect(active.filter(has_text="SELECT")).to_be_visible()
    expect(active.filter(has_text="INSERT")).to_have_count(0)
    expect(find("[data-node=Goods].used")).to_be_visible()
    expect(find("[data-node=Basket].used")).to_have_count(0)
    expect(find(".am-checks .am-warning")).to_have_count(2)
    shot("restored")


def verify_guest(page, pinned, shot):
    """A shared deep link must not resurrect the owner's private data or controls."""
    find = page.locator
    with page.expect_response(api("workspace")) as opened:
        page.goto(pinned + "#/architecture?scenario=save_tests&test=qa_commit&step=save&zoom=3")
    assert opened.value.ok
    data = opened.value.json()
    assert not any(data["model"][key] for key in ("tests", "implements", "artifacts"))
    assert not data["source"].get("sources") and not data["source"].get("report")
    expect(find(".studio-heading h1")).to_have_text("Коммит тестировщика")
    expect(find(".am-inspector [data-scenario]")).to_have_value("save_tests")
    expect(find("[data-sr-step=save]")).to_have_attribute("aria-pressed", "true")
    expect(find("[data-overlay=scenarios]")).to_be_checked()
    assert "test" not in params(page)
    expect(find("[data-sr-tests], .am-tests, [data-open-source], .coverage, [data-quick=test]")).to_have_count(0)
    expect(find(".studio-meta")).not_to_contain_text("С тестами")
    for layer in ("code", "tests"):
        expect(find(f"[data-overlay={layer}], [data-view={layer}], [data-enable-layer={layer}]")).to_have_count(0)
    for private in ("qa_commit", "Repo.commit", "tools/repo.py", "test_company.py"):
        expect(find(".am-page")).not_to_contain_text(private)
    find("[data-sr-toggle]").click()
    expect(find(".sr-list [data-sr-row]")).to_have_count(7)
    expect(find(".sr-list [data-sr-call], .sr-list .sr-handler")).to_have_count(0)
    shot("guest")
    query = search(page)
    private_groups = find("[data-group=handlers], [data-group=tests], [data-search-scope=handlers], [data-search-scope=tests]")
    expect(private_groups).to_have_count(0)
    query.fill("коммит")
    expect(find("nav [data-id=save_tests]")).to_be_visible()
    expect(private_groups).to_have_count(0)
    shot("guest-search")
    for term in ("tests/test_company.py", "web/studio-route.js", "test_qa_commit_writes_audit_once"):
        query.fill(term)
        expect(find("[data-search-total]")).to_have_text("0")
        expect(find("nav [data-map-entry]")).to_have_count(0)


def check_layout(page, name):
    """A compact service card must not obscure its neighbour at the current zoom."""
    if name == "start":
        expect(page.locator(".am-roots > :nth-child(4)")).to_be_visible()
    cards = page.locator(".am-board .am-component:visible").evaluate_all(
        """els => els.map(el => {
            const {left, right, top, bottom} = el.getBoundingClientRect()
            return [el.querySelector('[data-node]').dataset.node, left, right, top, bottom]
        })"""
    )
    for index, (first, left, right, top, bottom) in enumerate(cards):
        for second, x1, x2, y1, y2 in cards[index + 1:]:
            overlap = min(right, x2) - max(left, x1), min(bottom, y2) - max(top, y1)
            assert min(overlap) <= 1, (name, first, second, overlap)
    numbers = page.locator(".sr-list .sr-num:visible")
    assert numbers.evaluate_all("""els => els.every(el => {
        const style = getComputedStyle(el)
        return style.color !== style.backgroundColor
    })"""), name


@contextmanager
def studio_session(browser, width, output, role):
    with session(browser, width, None, role) as (page, check):
        def shot(name):
            check(name)
            if output:
                page.mouse.move(0, 0)
                page.screenshot(path=output / f"studio-{width}-{name}.png", animations="disabled")
            check_layout(page, name)

        try:
            yield page, shot
        except Exception:
            if output:
                page.screenshot(path=output / f"studio-{width}-{role}-failure.png")
            raise


def run(browser, work, widths, output):
    state = Store(work)
    projects = {"atlas": "Сам Atlas", "storefront": "Интернет-магазин", "helpdesk": "Поддержка"}
    for project, title in projects.items():
        sample(state, project, title)
    passwords = {role: secrets.token_urlsafe(24) for role in ("owner", "guest")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        for project in projects:
            state.grant(role, project, role)
    with serve(state) as url:
        for width in widths:
            with studio_session(browser, width, output, "owner") as (page, shot):
                pinned = sign_in(page, url, "owner", passwords["owner"])
                verify_navigate(page, shot)
                verify_trace(page, url + "?project=atlas&branch=main", shot)
                verify_layers(page, url + "?project=storefront&branch=main", shot)
                page.goto(url + "?project=helpdesk&branch=main#/")
                expect(page.locator("main.map-view .graph-container")).to_be_visible()
                expect(page.locator(".am-page")).to_have_count(0)
                shot("modules")
            with studio_session(browser, width, output, "guest") as (page, shot):
                sign_in(page, url, "guest", passwords["guest"])
                verify_guest(page, pinned, shot)
            print("OK", width, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280, 390])
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots)
        finally:
            browser.close()
