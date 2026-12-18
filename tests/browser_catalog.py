"""Browse the developer test catalog and edit test levels in isolated Git projects."""

import argparse
from collections import Counter
from pathlib import Path
import secrets
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import DIALOG, canvas, commit, git, login, preview, read, step, submit
from browser_company import Store, api, sample, serve
from browser_explore import select_view, session, settled, sign_in


def open_catalog(page):
    menu = page.locator("[data-action=menu]")
    if menu.is_visible():
        menu.click()
    button = page.locator("[data-group=tests]")
    if button.get_attribute("aria-expanded") != "true":
        button.click()
    expect(page.locator(".tc-catalog")).to_be_visible()


def verify_navigation(page, url, shot):
    """Select the very same binding by class, by group and from code, then read its source."""
    find = page.locator
    page.goto(url + "#/summary")
    summary = find("[data-tc-summary]")
    expect(summary).to_be_visible()
    bound = read(page, "workspace")["model"]["tests"]
    for key, attr in (("runner", "runner"), ("level", "total")):
        counts = Counter(t[key] for t in bound.values())
        for name, n in counts.items():
            expect(summary.locator(f'[data-tc-{attr}="{name}"]')).to_have_text(str(n))
    summary.scroll_into_view_if_needed()
    shot("catalog-summary")
    open_catalog(page)
    test = find("nav [data-tc-test=layout_comparison]")
    find("[data-tc-view=groups]").click()
    group_route = test.get_attribute("href")
    find("[data-tc-view=files]").click()
    find("[data-tc-level=unit]").click()
    expect(test).to_have_count(0)
    find("[data-tc-level=integration]").click()
    path = find('summary[data-tc-file="tests/test_placements.py"]')
    path.click()
    find("summary[data-tc-class=PlacementTests]").click()
    expect(test).to_be_visible()
    expect(test).to_have_text("test_layout_diff")
    expect(test).to_have_attribute("href", group_route)
    shot("catalog-tree")
    for term in ("PlacementTests", "tests/test_placements.py", "test_layout_diff"):
        find("#query").fill(term)
        expect(test).to_be_visible()
    expect(find("nav [data-tc-test]")).to_have_count(1)
    expect(find("[data-group=tests]")).to_contain_text(f"1 из {len(bound)}")
    shot("catalog-method")
    test.click()
    details = find(".am-details")
    expect(find("#query")).to_have_value("test_layout_diff")
    expect(details.locator("[data-scenario]")).to_have_value("move_service")
    card = details.locator("[data-tc-card=layout_comparison]")
    expect(card.locator("[data-tc-badge=integration]")).to_be_visible()
    expect(card.locator("[data-tc-symbol]")).to_have_text("PlacementTests::test_layout_diff")
    assert details.locator(".marker-link").get_attribute("href").endswith("/tests/test_placements.py#L32-L48")
    details.locator("[data-step=compare]").click()
    select_view(page, "code")
    view = find(".am-projection")
    expect(view).to_contain_text("Canvas.geometry")
    expect(view).to_contain_text("tools/service.py")
    shot("catalog-code")
    view.locator("[data-tc-scenario-tests]").click()
    expect(find(".am-page")).to_have_attribute("data-projection", "tests")
    expect(view.locator("[data-p-check=geometry]")).to_have_attribute("data-p-status", "hit")
    expect(view.locator("[data-p-check=layout]")).to_have_attribute("data-p-status", "other")
    expect(view.locator("[data-tc-scenario-total]")).to_contain_text("3 из 3")
    if page.viewport_size["width"] >= 1024:
        # Check before any click can scroll a partly obscured control into view.
        settled(page)
        pinned = find(".am-pinned").bounding_box()
        panel = find(".am-inspector").bounding_box()
        play = details.locator("[data-pb-start]")
        expect(play).to_have_accessible_name("Проиграть с шага 4")
        heading = details.locator(".am-section-title:has([data-pb-start])")
        current = details.locator('li:has([data-step=compare][aria-pressed=true])')
        for element in (heading, play, current):
            box = element.bounding_box()
            assert box["y"] >= pinned["y"] + pinned["height"], (box, pinned)
            assert box["y"] + box["height"] <= panel["y"] + panel["height"], (box, panel)
    shot("catalog-test")
    view.locator("[data-p-check=layout] [data-p-test=canvas_move]").click()
    expect(view.locator("[data-p-check=layout]")).to_have_attribute("data-p-status", "hit")
    view.locator(".ap-suite [data-p-test=layout_comparison]").click()
    view.locator('[data-open-source="tests:layout_comparison"]').first.click()
    expect(find(".source-code .highlight").first).to_contain_text("def test_layout_diff(")
    expect(find(".source-code .highlight")).to_have_count(17)
    shot("catalog-source")


def verify_guest(page, url, shot):
    """A test link or search cannot restore entries removed from the guest workspace."""
    find = page.locator
    data = read(page, "workspace")
    assert data["model"]["tests"] == {} and not data["source"]["references"]
    page.goto(url + "#/summary")
    expect(find("main")).to_have_attribute("data-route", "#/summary")
    expect(find("[data-tc-summary], [data-group=tests], .tc-catalog")).to_have_count(0)
    if find("[data-action=menu]").is_visible():
        find("[data-action=menu]").click()
    find("#query").fill("test_layout_diff")
    expect(find("#sidebar nav [data-tc-test], #sidebar nav [data-group=tests]")).to_have_count(0)
    page.goto(url + "#/architecture?test=layout_comparison&view=tests&step=compare")
    expect(find(".am-board")).to_be_visible()
    expect(find("[data-tc-card], [data-test], [data-view=tests], .marker-link")).to_have_count(0)
    expect(find("main")).not_to_contain_text("test_layout_diff")
    assert "test=" not in urlsplit(page.url).fragment
    shot("catalog-guest")


def verify_levels(page, repo, shot):
    """Classify a legacy runner target and a marker without modifying unrelated bytes."""
    find = page.locator
    initial = read(page, "workspace")
    assert initial["source"]["access"] == {"analysis": "read", "code": "read", "tests": "edit"}
    tests = initial["model"]["tests"]
    assert all("level" not in t for t in tests.values())
    open_catalog(page)
    find("[data-tc-level=unknown]").click()
    expect(find("nav [data-tc-test]")).to_have_count(2)
    if find("[data-action=menu]").is_visible():
        page.keyboard.press("Escape")
    page.click("[data-action=edit]")
    page.click("[data-action=create]")
    expect(find(".ed-branch")).to_be_visible()
    page.click("[data-ed=form]")
    find("[data-picker]").select_option("test legacy")
    level = find(".ed-body").get_by_label("Уровень теста")
    expect(level).to_have_value("")
    with page.expect_response(api("validate")) as validated:
        level.select_option("unit")
    assert validated.value.ok
    expect(find(".ed-commit")).to_be_enabled()
    shot("catalog-form")
    canvas(page, "flow")
    step(page, "shopping", "put")
    page.click("[data-ec-edit-test=legacy]")
    dialog = find(DIALOG)
    expect(dialog.locator("select[name=level]")).to_have_value("unit")
    expect(dialog.locator("[name=target]")).to_have_value(tests["legacy"]["target"])
    dialog.locator("select[name=level]").select_option("integration")
    submit(page)
    step(page, "shopping", "put")
    page.click("[data-ec-edit-test=add_to_korzina]")
    expect(dialog.locator("select[name=level]")).to_have_value("")
    dialog.locator("select[name=level]").select_option("e2e")
    shot("catalog-edit")
    submit(page)
    preview(page, "Классифицировать проверки корзины")
    saved = commit(page)
    assert saved["source"]["report"] is None
    current = saved["model"]["tests"]
    assert current["legacy"] == tests["legacy"] | {"level": "integration"}
    assert current["add_to_korzina"] == tests["add_to_korzina"] | {"level": "e2e"}
    before, after = (data["source"]["revision"] for data in (initial, saved))
    assert git(repo, "diff", "--name-only", before, after).splitlines() == ["tests.atlas"]
    source = git(repo, "show", before + ":tests.atlas")
    expected = source.replace('runner "pytest"', 'runner "pytest" level integration')
    expected = expected.replace('for shopping {\n  target', 'for shopping { level e2e\n  target')
    assert git(repo, "show", after + ":tests.atlas") == expected


def legacy_store(state):
    sample(state, "storefront", "Магазин")
    repo = state.home / "samples/storefront.git"
    folder = state.home / "tmp-store"
    git(state.home, "clone", "--quiet", str(repo), str(folder))
    (folder / "tests/test_legacy.py").write_text(
        "def test_basket():\n    basket = ['sku']\n    assert basket.count('sku') == 1\n", encoding="utf-8"
    )
    git(folder, "add", "tests/test_legacy.py")
    with (folder / "tests.atlas").open("a", encoding="utf-8") as out:
        out.write('''
test legacy for shopping {
  runner "pytest"
  # Порядок покрытых ожиданий нужно сохранить
  target "tests/test_legacy.py::test_basket"
  covers quantity, item
}
''')
    git(folder, "commit", "-am", "Прежняя форма привязки")
    git(folder, "push", "origin", "main")
    return repo


def run(browser, work, widths, output):
    state = Store(work)
    sample(state, "atlas", "Сам Atlas")
    repo = legacy_store(state)
    for role in ("developer", "guest", "qa"):
        password = secrets.token_urlsafe(20)
        state.account(role, password, role + "@example.invalid")
        state.grant(role, "storefront" if role == "qa" else "atlas", role)
        with serve(state) as url:
            for width in widths:
                with session(browser, width, output, role) as (page, shot):
                    if role == "qa":
                        login(page, url, "storefront", role, {role: password})
                        verify_levels(page, repo, shot)
                    else:
                        project = sign_in(page, url, role, password)
                        (verify_navigation if role == "developer" else verify_guest)(page, project, shot)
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
