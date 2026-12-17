"""User journeys exercised by browser_features.py and linked from the Atlas model."""

from playwright.sync_api import expect


def filter_code(page, navigate, shot, model):
    """Check unique paths, the source opened from the map and the language summary."""
    find = page.locator
    files = {path for item in model["artifacts"].values() for path in item["files"]}
    files.update(item["source"] for item in model["implements"].values() if item["source"])
    css = sorted(path for path in files if path.endswith(".css"))
    python = sorted(path for path in files if path.endswith((".py", ".pyi", ".pyw")))
    results = find(".cf-results li > div:first-child > code")
    find("[data-code-filter]").click()
    find('input[name=ext][value=".css"]').check()
    expect(results).to_have_count(len(css))
    assert sorted(results.all_text_contents()) == css
    expect(find(".cf-results")).not_to_contain_text(".js")
    shot("filter")
    find(".cf-results li").filter(has_text="web/editor.css").locator('[data-code-node="Editor"]').click()
    expect(find(".am-info")).to_contain_text("web/editor.css")
    expect(find(".am-info [data-open-source]")).to_have_count(len(model["artifacts"]["Editor"]["files"]))
    expect(find('[data-code-path="web/editor.js"]')).to_have_attribute("data-code-match", "no")
    find("[data-code-filter]").click()
    find(".cf-results li").filter(has_text="web/editor.css").locator("[data-open-source]").click()
    expect(find(".source-code")).to_contain_text(".editor {")
    expect(find("dialog")).to_contain_text("web/editor.css")
    page.keyboard.press("Escape")
    find("[data-code-filter]").click()
    find("[data-cf-reset]").click()
    find("[name=language][value=Python]").check()
    expect(results).to_have_count(len(python))
    assert sorted(results.all_text_contents()) == python
    find("[data-cf-reset]").click()
    page.keyboard.press("Escape")
    navigate("#/summary")
    expect(find(".cf-summary")).to_contain_text(f"Уникальных файлов в модели · {len(files)}")
    percent = page.evaluate(
        "ratio => new Intl.NumberFormat('ru-RU', {style:'percent', maximumFractionDigits:1}).format(ratio)",
        len(python) / len(files),
    )
    row = find(".cf-summary li").filter(has_text="Python")
    expect(row).to_have_text(f"Python {percent} ({len(python)})")
    shot("summary")
    if page.viewport_size["width"] >= 1280:
        navigate("#/", branch="atlas/feature")
        find("[data-code-filter]").click()
        for category, name, path in (
            ("language", "C++", "web/lib.cpp"),
            ("language", "C#", "web/api.cs"),
            ("ext", ".scss", "web/theme.scss"),
        ):
            find(f'input[name={category}][value="{name}"]').check()
            expect(results).to_have_text([path])
            find("[data-cf-reset]").click()


def read_annotation(page, navigate, shot, model):
    """Inspect an annotation on a test, then read literal markup from a branch."""
    find = page.locator
    navigate("#/architecture?test=qa_commit&zoom=3")
    expect(find(".am-tracing")).to_be_visible()
    expect(find(".am-details")).to_contain_text("Права тестировщика")
    if page.viewport_size["width"] >= 1024:
        for number in ("1.1", "1.2", "2.1", "3.1", "3.2", "4.1", "5.1", "6.1", "6.2", "7.1"):
            expect(find(".am-wires")).to_contain_text(number)
    shot("trace")
    test = model["tests"]["qa_commit"]
    note = find('.am-tests [data-test="qa_commit"] + [data-annotation]')
    panel = find(".annotation-popover")
    expect(panel).to_have_count(0)
    note.click()
    expect(panel.locator("p")).to_have_text(test["annotation"])
    expect(panel.locator("a")).to_have_attribute("href", test["link"])
    assert test["link"].endswith("{path}#L{start}-L{end}".format(**test["marker"]))
    shot("note")
    note.click()
    expect(panel).to_have_count(0)
    navigate("#/architecture?test=qa_commit&zoom=3", branch="atlas/feature")
    note.click()
    expect(panel.locator("p")).to_contain_text("<b>текст</b>")
    expect(panel.locator("p *")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)


def switch_language(page, navigate, switch, shot, url, model):
    """Compare project data in both locales, including the displayed handler source."""
    find = page.locator
    rule = model["requirements"]["qa_branch"]

    def requirement_snapshot():
        navigate("#/requirement/qa_branch")
        expect(find("main h1")).to_have_text(rule["title"])
        find(".crumb [data-annotation]").click()
        expect(find(".annotation-popover p")).to_have_text(rule["annotation"])
        page.keyboard.press("Escape")
        find('[data-open-source="code:Branch.save"]').click()
        expect(find("dialog")).to_contain_text("tools/repo.py")
        expect(find(".source-code")).to_contain_text("def commit(")
        text = find(".source-code").text_content()
        page.keyboard.press("Escape")
        return text

    russian_source = requirement_snapshot()
    navigate("#/architecture?test=qa_commit&zoom=3")
    find("[data-action=account]").click()
    shot("account")
    switch("en")
    expect(find(".am-tracing")).to_be_visible()
    expect(find(".am-heading")).to_contain_text("Product map")
    expect(find(".am-board")).to_have_attribute("data-level", "3")
    expect(find(".am-roots")).to_contain_text("Участник")
    shot("english")
    page.reload()
    expect(find(".am-heading")).to_contain_text("Product map")
    expect(find('.am-tests [data-test="qa_commit"]')).to_have_attribute("aria-pressed", "true")
    expect(find(".am-board")).to_have_attribute("data-level", "3")
    assert requirement_snapshot() == russian_source
    page.goto(url + "?manage=projects")
    expect(find("main h1")).to_have_text("Manage projects")
    shot("settings")
    switch("ru")
    expect(find("main h1")).to_have_text("Управление проектами")


def compare_versions(page, navigate, shot, baseline, current):
    """Compare release tags, swap sides and open each revision of a changed file."""
    find = page.locator
    before, after = len(baseline["tests"]), len(current["tests"])
    assert current["tests"].keys() - baseline["tests"].keys() == {"report_by_sha"}
    additions = current["components"].keys() - baseline["components"].keys()
    navigate("#/compare")
    totals = find(".cm-test-totals strong")
    expect(totals).to_have_text(f"{before} → {after}")
    expect(find(".cm-gaps b")).to_have_text(f"{_critical_gaps(baseline)} → {_critical_gaps(current)}")
    expect(find(".cm-plot .g-card[data-op=added]")).to_have_count(len(additions))
    shot("diff")
    find("[data-only]").check()
    expect(find(".cm-plot .g-tag[data-op=added]").first).to_be_visible()
    shot("changes")
    find(".cm-group button").filter(has_text="report_by_sha").click()
    expect(find(".cm-object")).to_contain_text("Добавлено")
    find(".cm-values [data-file-ref]").click()
    expect(find(".source-code .highlight").first).to_be_visible()
    page.keyboard.press("Escape")
    find("[data-back]").click()
    find("[data-swap]").click()
    expect(totals).to_have_text(f"{after} → {before}")
    expect(find(".g-card[data-op=removed]")).to_have_count(len(additions))
    shot("removed")
    find('[data-pick="rightBranch"]').select_option("atlas/demo/baseline")
    expect(totals).to_have_text(f"{after} → {before}")
    find('[data-pick="rightBranch"]').select_option("main")
    expect(totals).to_have_text(f"{after} → {after}")
    for side, tag in (("left", "demo-v1.0"), ("right", "demo-v2.0")):
        select = find(f'[data-pick="{side}Revision"]')
        value = select.locator("option").filter(has_text=tag).first.get_attribute("value")
        select.select_option(value)
        expect(totals).to_have_text(f"{before} → {after}")
    page.reload()
    expect(totals).to_have_text(f"{before} → {after}")
    find("[data-map-kind=modules]").click()
    expect(find(".g-card[data-op=added]")).to_contain_text("Результаты тестов")
    if page.viewport_size["width"] >= 1280:
        find('[data-pick="rightBranch"]').select_option("atlas/feature")
        find(".cm-group button").filter(has_text="web/workspace.css").click()
        expect(find(".cm-values [data-file-ref]")).to_have_count(2)
        for index in (0, 1):
            find(".cm-values [data-file-ref]").nth(index).click()
            expect(find(".source-code")).to_be_visible()
            expect(find("dialog")).to_contain_text("web/workspace.css")
            assert ("modified in branch" in find(".source-code").inner_text()) == bool(index)
            page.keyboard.press("Escape")


def _critical_gaps(model):
    remaining = {
        (name, check)
        for name, scenario in model["scenarios"].items()
        if scenario["priority"] == "critical"
        for check in scenario["expects"]
    }
    for test in model["tests"].values():
        remaining.difference_update((test["scenario"], check) for check in test["covers"])
    assert ("save_tests", "audit") in remaining
    return len(remaining)


def inspect_test_path(page, navigate, shot):
    """The full test path stays legible when the rest of the model grows."""
    find = page.locator
    navigate("#/architecture?test=qa_commit&zoom=3")
    expect(find(".am-tracing")).to_be_visible()
    expect(find(".am-details [data-step]:not([data-step=''])")).to_have_count(7)
    expect(find(".am-checks .am-hit")).to_have_count(4)
    expect(find(".am-checks .am-warning")).to_have_count(1)
    expect(find(".am-checks .am-warning").locator("..")).to_contain_text("журнале")
    expect(find(".am-roots")).to_contain_text("Repo.commit")
    expect(find(".am-roots [data-code-path='tools/repo.py']")).to_be_visible()
    unrelated = find(".am-roots [data-code-path='tools/check_self.py']")
    expect(unrelated).to_have_count(0)
    if page.viewport_size["width"] >= 1024:
        numbers = find(".am-wire-label b").all_text_contents()
        assert sorted(n.strip() for label in numbers for n in label.split(",")) == [
            "1.1", "1.2", "2.1", "3.1", "3.2", "4.1", "5.1", "6.1", "6.2", "7.1"
        ], numbers
        assert find(".am-map").evaluate("""view => {
            const bottom = view.querySelector('.am-zoom').getBoundingClientRect().top
            return [...view.querySelectorAll('.am-component,.am-wire-label')].every(node =>
                node.getBoundingClientRect().bottom <= bottom)
        }""")
    shot("route")
    find('[data-node="Validator"]').click()
    expect(find(".am-info")).to_contain_text("tools/check_self.py")
    expect(find(".am-tracing")).to_be_visible()
    find("[data-close]").click()
    find('.am-tests [data-test="qa_commit"]').click()
    expect(unrelated).to_be_visible()


def compare_assertions(page, navigate):
    """Two tests exercise different expectations of the same scenario."""
    find = page.locator
    navigate("#/architecture?test=script_handlers&zoom=3")
    expect(find(".am-checks .am-hit")).to_have_count(1)
    expect(find(".am-checks .am-warning")).to_have_count(0)
    named = find('.am-checks a[href$="/named"] b')
    traced = find('.am-checks a[href$="/traced"] b')
    expect(named).to_have_text("Этот тест")
    expect(traced).to_have_text("Другой тест")
    find('.am-tests [data-test="changed_rule"]').click()
    expect(traced).to_have_text("Этот тест")
    expect(named).to_have_text("Другой тест")
    expect(find(".am-checks .am-warning")).to_have_count(0)
