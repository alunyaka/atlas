"""Risk overlays, release comparison and regression exports on disposable local projects."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_canvas import git, read, request_url
from browser_company import ROOT, Store, sample, serve
from browser_explore import session, sign_in


GAP = '[data-risk-gap="save_tests.audit"]'
CHECK = "#/scenario/save_tests/check/audit"
NO_REPORT = "Нет отчёта для этой версии"
METRICS = {"coverage", "done", "inventory", "runs", "defects", "churn", "freshness"}


def publish_evidence(home, source):
    """Use the operator's import protocol after the storefront workspace has populated Git."""
    def cli(*args, data=None):
        return subprocess.check_output(
            [sys.executable, "-m", "tools.evidence", "storefront", *args],
            input=json.dumps(data) if data else None, cwd=ROOT, text=True, timeout=30,
            env=dict(os.environ, ATLAS_HOME=str(home)),
        )

    identity = json.loads(cli("--identity"))
    assert identity == {key: source[key] for key in ("project", "revision", "layout")}
    measurements = {
        "defects": {"source": "Demo Tracker", "items": [
            {"id": "SHOP-7", "severity": "critical", "transition": "Cart.unavailable"},
            {"id": "SHOP-9", "severity": "high", "transition": "Cart.add"},
        ]},
        "churn": {"source": "История кода", "periods": [
            {"from": "2026-03-01", "to": "2026-03-31", "partial": True,
             "files": [{"path": "backend/goods.java", "changes": 3}]},
            {"from": "2026-02-01", "to": "2026-02-28", "partial": False,
             "files": [{"path": "backend/goods.java", "changes": 0}]},
        ]},
        "freshness": {"source": "Сверка владельцем", "files": [
            {"path": "backend/goods.java", "reviewed": "2026-02-27", "changed": True},
            {"path": "frontend/goods.ts", "reviewed": "2026-03-14", "changed": False},
        ]},
    }
    cli(data=identity | measurements)
    return measurements


def review(page, kind):
    expect(page.locator(".am-page")).to_be_visible()
    menu = page.locator("[data-review-menu]")
    if menu.is_visible():
        menu.click()
    page.locator(f'[data-review="{kind}"]:visible').click()
    panel = page.locator(".am-inspector .review-panel")
    expect(panel).to_be_visible()
    return panel


def metric(panel, kind):
    select = panel.locator("[data-metric]")
    select.select_option(kind)
    expect(select).to_have_value(kind)
    return panel.locator("[data-risk-value]")


def totals(panel, count, total):
    value = panel.locator("[data-risk-value]")
    expect(value).to_have_attribute("data-n", str(count))
    expect(value).to_have_attribute("data-total", str(total))
    expect(value).to_be_visible()


def comparison(page, url, versions):
    left, right = versions
    query = {"leftBranch": "main", "leftRevision": left, "rightBranch": "main", "rightRevision": right}
    page.goto(url + "#/compare?" + urlencode(query))
    for side, sha in (("left", left), ("right", right)):
        expect(page.locator(f'[data-pick="{side}Revision"]')).to_have_value(sha)
    return page.locator(".cm-aside")


def open_method(page, name):
    panel = review(page, "impact")
    panel.locator("[data-impact-search]").fill(name)
    panel.locator(f'[data-impact-pick="method:{name}"]').click()
    expect(panel.locator("[data-impact-tab=regression]")).to_be_visible()
    return panel


def selection(panel):
    checks = panel.locator("[data-impact-test]:checked")
    return checks.evaluate_all("nodes => nodes.map(n => n.dataset.impactTest)")


def download_plan(page, panel, selected):
    workspace = read(page, "workspace")
    source = workspace["source"]
    with page.expect_download() as downloaded:
        panel.locator("[data-impact-export]").click()
    plan = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
    assert plan["version"] == 1 and plan["project"] == source["project"]
    assert plan["revision"] == source["revision"]
    assert plan["testsRevision"] == source.get("layers", {}).get("tests", {}).get("sha", source["revision"])
    assert sorted(t["id"] for t in plan["tests"]) == sorted(selected)
    assert len(set(selected)) == len(selected)
    for item in plan["tests"]:
        actual = workspace["model"]["tests"][item["id"]]
        assert item["marker"] == actual.get("marker") and item["target"] == actual["target"]
    current = read(page, "workspace")["source"]
    assert (source["revision"], source["run"]) == (current["revision"], current["run"])
    return plan


def verify_summary(page, atlas, shot):
    """Derive both denominators from raw declarations, independently of the UI's index."""
    find = page.locator
    page.goto(atlas + "#/summary")
    workspace = read(page, "workspace")
    data = workspace["model"]
    refs = {f"{m}.{t}" for m, module in data["modules"].items() for t in module["transitions"]}
    done = {ref for ref, binding in data["implements"].items() if binding["status"] == "done"}
    checks = {(s, key) for s, case in data["scenarios"].items() for key in case["expects"]}
    covered = {(t["scenario"], key) for t in data["tests"].values() for key in t["covers"]}
    assert refs - done == {"BuildFiles.inspect"}
    assert checks - covered == {("save_tests", "audit")}
    metrics = find(".metrics .metric strong")
    expect(metrics.nth(0)).to_have_text(f"{len(done)} из {len(refs)}")
    expect(metrics.nth(1)).to_have_text(f"{len(covered)} из {len(checks)}")
    assert workspace["source"]["report"] is None
    expect(find(".metrics")).to_contain_text(NO_REPORT)
    shot("review-summary")
    find("[data-risk-map]").click()
    expect(find(".review-panel [data-metric]")).to_have_value("coverage")
    totals(find(".review-panel"), len(covered), len(checks))
    page.goto(atlas + "#/summary")
    gap = find(f'.summary-list a[href="{CHECK}"]')
    expected = data["scenarios"]["save_tests"]["expects"]["audit"]
    expect(gap).to_contain_text(expected)
    gap.click()
    expect(find("main")).to_have_attribute("data-route", CHECK)
    expect(find("main")).to_contain_text(expected)


def verify_risks(page, atlas, storefront, home, shot):
    """Switch all seven overlays, scope the totals to a table and follow a critical gap."""
    find = page.locator
    shop = storefront + "#/architecture?zoom=2&test=add_to_korzina&step=put"
    page.goto(shop)
    expect(find(".am-tracing")).to_be_visible()
    source = read(page, "workspace")["source"]
    measurements = publish_evidence(home, source)
    page.reload()
    expect(find(".am-tracing")).to_be_visible()
    assert read(page, "workspace")["source"]["evidence"] == measurements
    panel = review(page, "risk")
    expect(panel.locator("[data-metric]")).to_have_value("coverage")
    assert set(panel.locator("[data-metric] option").evaluate_all(
        "options => options.map(o => o.value).filter(Boolean)")) == METRICS
    totals(panel, 2, 4)
    expect(panel.locator("[data-risk-revision]")).to_have_attribute("title", source["revision"])
    expect(panel.locator(".rs-legend")).to_be_visible()
    shot("risk-coverage")
    return_to_map(page, panel)
    basket = find("[data-node=Basket]")
    expect(basket.locator("[data-risk-badge]")).to_contain_text("2/2")
    basket.click()
    totals(panel, 2, 2)
    expect(panel.locator(".rs-area")).to_contain_text("korzina")
    shot("risk-table")
    panel.locator("[data-risk-all]").click()
    totals(panel, 2, 4)
    metric(panel, "done")
    totals(panel, 2, 3)
    expect(panel.locator(".rs-rows")).to_contain_text("Cart.unavailable")
    shot("risk-done")
    missing = metric(panel, "runs")
    expect(missing).to_contain_text(NO_REPORT)
    assert missing.get_attribute("data-n") is None
    shot("risk-runs")
    metric(panel, "defects")
    totals(panel, 2, 2)
    expect(panel).to_contain_text("Demo Tracker")
    for issue, severity in (("SHOP-7", "Критический"), ("SHOP-9", "Высокий")):
        expect(panel.locator(".rs-rows a").filter(has_text=issue)).to_contain_text(severity)
    shot("risk-defects")
    metric(panel, "churn")
    period = panel.locator("[data-risk-period]")
    totals(panel, 3, 1)
    expect(panel).to_contain_text("История кода")
    expect(period.locator("option:checked")).to_contain_text("2026-03-01")
    expect(panel).to_contain_text("Неполная история")
    expect(panel.locator(".rs-rows")).to_contain_text("backend/goods.java")
    shot("risk-churn")
    period.select_option("1")
    totals(panel, 0, 1)
    expect(period.locator("option:checked")).to_contain_text("2026-02-01")
    expect(panel).not_to_contain_text("Неполная история")
    shot("risk-zero")
    metric(panel, "freshness")
    totals(panel, 1, 2)
    expect(panel).to_contain_text("Сверка владельцем")
    rows = panel.locator(".rs-rows > div")
    expect(rows.filter(has_text="backend/goods.java")).to_contain_text("Требует сверки · 2026-02-27")
    expect(rows.filter(has_text="frontend/goods.ts")).to_contain_text("Без изменений · 2026-03-14")
    shot("risk-freshness")
    panel.locator("[data-review-close]").click()
    expect(panel).not_to_be_visible()
    expect(find("[data-risk-badge]")).to_have_count(0)
    expect(find(".am-board")).to_have_attribute("data-level", "2")
    expect(find(".am-details [data-test=add_to_korzina]")).to_have_attribute("aria-pressed", "true")
    expect(find(".am-details [data-step=put]")).to_have_attribute("aria-pressed", "true")
    expect(find(".am-tracing")).to_be_visible()
    shot("risk-reset")
    page.goto(atlas + "#/architecture?zoom=0&test=qa_commit")
    panel = review(page, "risk")
    inventory = json.loads((ROOT / "docs/atlas-inventory.json").read_text(encoding="utf-8"))
    features = inventory["features"]
    metric(panel, "inventory")
    totals(panel, sum(bool(f.get("requirements")) for f in features), len(features))
    expect(panel).to_contain_text("docs/atlas-inventory.json")
    expect(panel.locator(".rs-source summary")).to_contain_text(inventory["revision"][:8])
    shot("risk-inventory")
    metric(panel, "coverage")
    return_to_map(page, panel)
    server = find("[data-node=Server]")
    expect(server.locator("[data-risk-badge=bad] b")).to_have_text("!")
    server.click()
    expect(panel.locator("[data-risk-all]")).to_be_visible()
    value = panel.locator("[data-risk-value]")
    assert int(value.get_attribute("data-n")) + 1 == int(value.get_attribute("data-total"))
    expect(panel.locator(GAP)).to_be_visible()
    shot("risk-server")
    panel.locator(GAP).click()
    expect(find("main")).to_have_attribute("data-route", CHECK)


def verify_comparison(page, atlas, versions, shot):
    """Open the remaining gap on the exact right-hand tag of the release comparison."""
    aside = comparison(page, atlas, versions)
    delta = aside.locator("[data-risk-delta]")
    expect(delta.locator("[data-risk-added]")).to_have_text("report_by_sha")
    expect(delta.locator("[data-risk-count]")).to_have_attribute("data-delta", "4")
    expect(delta).to_contain_text(NO_REPORT)
    expect(delta).to_contain_text(versions[1][:8])
    risk = delta.locator(GAP)
    expect(risk).to_contain_text("Критическая проверка без теста")
    show_release(aside, delta)
    shot("risk-release")
    risk.click()
    expect(page.locator("main")).to_have_attribute("data-route", CHECK)
    assert parse_qs(urlsplit(page.url).query) == {
        "project": ["atlas"], "branch": ["main"], "revision": [versions[1]],
    }
    assert read(page, "workspace")["source"]["revision"] == versions[1]
    shot("risk-audit")


def verify_permissions(owner, guest, atlas, storefront, owner_shot, guest_shot):
    """A disabled overlay can be enabled. An inaccessible one has no counts or controls."""
    owner.goto(storefront + "#/architecture?zoom=2&hide=code&hide=tests")
    panel = review(owner, "risk")
    for kind, layer, n, total in (("coverage", "tests", 2, 4), ("done", "code", 2, 3)):
        value = metric(panel, kind)
        expect(value).to_have_attribute("data-reason", "disabled")
        assert value.get_attribute("data-n") is None
        owner_shot("review-off-" + layer)
        panel.locator(f"[data-risk-enable={layer}]").click()
        totals(panel, n, total)
        expect(owner.locator(f"[data-overlay={layer}]")).to_be_checked()
    guest.goto(storefront + "#/summary")
    expect(guest.locator(".health-view")).to_be_visible()
    expect(guest.locator(".metrics .metric, [data-tc-summary], .cf-summary, #runs")).to_have_count(0)
    workspace = read(guest, "workspace")
    assert not workspace["model"]["tests"] and not workspace["model"]["implements"]
    assert not workspace["source"]["report"] and not workspace["source"]["references"]
    assert not ({"defects", "churn", "freshness"} & workspace["source"]["evidence"].keys())
    guest_shot("review-guest-summary")
    guest.goto(atlas + "#/architecture?zoom=0&test=qa_commit")
    panel = review(guest, "risk")
    for kind in ("coverage", "done"):
        value = metric(panel, kind)
        expect(value).to_have_attribute("data-reason", "hidden")
        expect(value).to_contain_text("Нет доступа к слою")
        assert value.get_attribute("data-n") is value.get_attribute("data-total") is None
        expect(panel.locator("[data-risk-enable], [data-risk-gap]")).to_have_count(0)
        assert not any(re.search(r"\d", t) for t in guest.locator("[data-risk-badge]").all_text_contents())
    guest_shot("review-guest-risks")
    panel.locator("[data-review-close]").click()
    panel = review(guest, "impact")
    for term in ("Project.report", "report_by_sha"):
        panel.locator("[data-impact-search]").fill(term)
        expect(panel.locator("[data-impact-pick]")).to_have_count(0)
    panel.locator("[data-impact-search]").fill("Report.show")
    panel.locator('[data-impact-pick="transition:Report.show"]').click()
    expect(panel.locator("[data-impact-tab=regression], [data-impact-export], [data-impact-test]")).to_have_count(0)
    expect(panel).not_to_contain_text(re.compile(r"tests/test_service\.py|Project\.report|report_by_sha"))
    guest_shot("review-guest-impact")


def verify_impact(page, atlas, shot):
    """Distinguish the three method bindings from other handlers on the same scenario."""
    page.goto(atlas + "#/architecture?zoom=1&test=report_by_sha&step=current")
    details = page.locator(".am-details")
    expect(details.locator("[data-test=report_by_sha]")).to_have_attribute("aria-pressed", "true")
    panel = review(page, "impact")
    search_file(panel, shot)
    panel.locator("[data-impact-search]").fill("Project.report")
    found = panel.locator('[data-impact-pick="method:Project.report"]')
    expect(found).to_be_visible()
    shot("impact-search")
    found.click()
    direct = panel.locator("[data-impact-kind=transition][data-impact-degree=direct]")
    expect(direct).to_have_count(3)
    assert set(direct.evaluate_all("rows => rows.map(row => row.dataset.impactId)")) == {
        "Report.show", "Report.absent", "Report.history",
    }
    for key, handler in (("Report.reject", "check_run"), ("Report.store", "Project._action")):
        edge = panel.locator(f'[data-impact-kind=transition][data-impact-id="{key}"]')
        expect(edge).to_have_attribute("data-impact-degree", "indirect")
        expect(edge.locator("[data-impact-reason]")).to_contain_text(handler)
    for kind, key in (("scenario", "report_revision"), ("test", "report_by_sha")):
        expect(panel.locator(f'[data-impact-kind={kind}][data-impact-id="{key}"]')).to_have_count(1)
    shot("impact-links")
    for kind, key, name, text in (
        ("transition", "Report.show", "impact-transition", "tools/service.py"),
        ("requirement", "revision_scope", "impact-rule", "Report.show"),
        ("table", "Runs", "impact-reason", "SELECT"),
    ):
        show_reason(panel.locator(f'[data-impact-kind={kind}][data-impact-id="{key}"]'), text, shot, name)
    panel.locator("[data-review-close]").click()
    expect(panel).not_to_be_visible()
    expect(details.locator("[data-step=current]")).to_have_attribute("aria-pressed", "true")
    expect(details.locator("[data-test=report_by_sha]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".am-board")).to_have_attribute("data-level", "1")


def verify_changes(page, atlas, versions, shot):
    """Use both sides for an explanation, but only current bindings for regression."""
    aside = comparison(page, atlas, versions)
    aside.locator("[data-review=impact]").click()
    expect(aside.locator("[data-impact-kind=scenario][data-impact-id=report_revision]")).to_have_count(1)
    shot("impact-added")
    aside.locator("[data-impact-tab=regression]").click()
    expect(aside.locator("[data-impact-test=report_by_sha]")).to_have_count(1)
    shot("impact-added-plan")
    aside.locator("[data-review-close]").click()
    page.locator("[data-swap]").click()
    for side, sha in (("left", versions[1]), ("right", versions[0])):
        expect(page.locator(f'[data-pick="{side}Revision"]')).to_have_value(sha)
    aside.locator("[data-review=impact]").click()
    old = aside.locator("[data-impact-kind=test][data-impact-id=report_by_sha]")
    expect(old).to_have_attribute("data-impact-origin", "left")
    expect(old).to_contain_text("По предыдущей версии")
    old.scroll_into_view_if_needed()
    shot("impact-removed")
    aside.locator("[data-impact-tab=regression]").click()
    expect(aside.locator("[data-impact-test=report_by_sha]")).to_have_count(0)
    shot("impact-removed-plan")


def verify_regression(page, atlas, storefront, marketplace, shot):
    """Read three actual downloads. A recommendation never starts a test run."""
    page.goto(atlas + "#/architecture?zoom=0")
    panel = open_method(page, "Project.report")
    panel.locator("[data-impact-tab=regression]").click()
    assert selection(panel) == ["report_by_sha"]
    shot("regression-versions")
    explain_plan(panel, shot)
    report = download_plan(page, panel, ["report_by_sha"])
    assert report["tests"][0]["marker"]["symbol"] == "ServiceTests::test_run_requires_complete_trace_and_exact_revision"
    page.goto(storefront + "#/architecture?zoom=1")
    panel = open_method(page, "add_to_korzina()")
    for key in ("Cart.add", "Cart.unavailable"):
        expect(panel.locator(f'[data-impact-id="{key}"][data-impact-degree=direct]')).to_have_count(1)
    panel.locator("[data-impact-tab=regression]").click()
    assert selection(panel) == ["add_to_korzina"]
    for key in ("unchanged", "warning"):
        expect(panel.locator(f'[data-impact-manual="sold_out.{key}"]')).to_have_count(1)
    shot("regression-cart")
    plan = download_plan(page, panel, ["add_to_korzina"])
    assert plan["tests"][0]["marker"] == {
        "path": "tests/test_add_to_korzina.py", "symbol": "test_add_to_korzina", "start": 35, "end": 74,
    }
    assert sorted((c["scenario"], c["check"]) for c in plan["manual"]) == [
        ("sold_out", "unchanged"), ("sold_out", "warning"),
    ]
    page.goto(marketplace + "#/")
    page.locator("[data-review-entry]").click()
    expect(page.locator(".am-page")).to_have_attribute("data-projection", "functions")
    panel = open_method(page, "refunds.start")
    shot("impact-refunds")
    panel.locator("[data-impact-tab=regression]").click()
    expect(panel.locator('[data-impact-manual="retry_refund.same_key"]')).to_have_count(1)
    selected = selection(panel)
    assert {"late_money", "returned_amount", "retained_balance"} <= set(selected)
    assert len(selected) == len(set(selected))
    panel.locator("[data-impact-test=returned_amount]").uncheck()
    selected.remove("returned_amount")
    shot("regression-subset")
    refund = download_plan(page, panel, selected)
    assert all(t["marker"] is None and t["target"] for t in refund["tests"])


def verify_failed_run(page, storefront, token, shot):
    """Submit a failing CI fixture to the server for this exact storefront revision."""
    page.goto(storefront + "#/architecture?zoom=2")
    source = read(page, "workspace")["source"]
    report = {
        "revision": source["revision"], "created": "2026-03-31T12:00:00Z", "environment": "storefront-ci",
        "results": [{"test": "add_to_korzina", "status": "failed", "steps": ["view", "put"], "checks": ["item"]}],
    }
    response = page.request.post(request_url(page, "run"), data=report, headers={"Authorization": "Bearer " + token})
    assert response.ok and response.json()["revision"] == source["revision"]
    page.reload()
    loaded = read(page, "workspace")["source"]
    assert loaded["report"] == report and loaded["run"] > source["run"]
    panel = review(page, "risk")
    totals(panel, 2, 4)
    metric(panel, "runs")
    totals(panel, 0, 1)
    expect(panel.locator(".rs-source")).to_contain_text(report["environment"])
    expect(panel.locator(".rs-source")).to_contain_text(report["created"])
    expect(panel.locator('.rs-rows a[href="#/test/add_to_korzina"]')).to_contain_text("Ошибка")
    expect(page.locator("[data-node=Basket] [data-risk-badge=bad]")).to_contain_text("0/1")
    shot("risk-failed")


def return_to_map(page, panel):
    if page.viewport_size["width"] <= 760:
        back = panel.locator("[data-risk-back]")
        expect(back).to_contain_text("К карте")
        back.click()
        expect(page.locator(".am-board")).to_be_in_viewport()
        expect(panel.locator("[data-metric]")).to_have_value("coverage")


def show_release(aside, delta):
    """Fit the comparison heading and the report status in the same mobile viewport."""
    if aside.page.viewport_size["width"] <= 760:
        aside.locator(".cm-summary").evaluate("el => el.scrollIntoView({block:'start'})")
    delta.scroll_into_view_if_needed()
    expect(delta).to_be_in_viewport(ratio=0.98)


def search_file(panel, shot):
    query = panel.locator("[data-impact-search]")
    query.fill("tools/service.py")
    query.press("ArrowDown")
    match = panel.locator('[data-impact-pick="file:tools/service.py"]')
    expect(match).to_be_focused()
    shot("impact-file-search")
    match.press("Enter")
    expect(panel.locator("[data-impact-tab=links]")).to_be_focused()
    expect(panel.locator(".im-subject")).to_contain_text("tools/service.py")
    edge = panel.locator('[data-impact-kind=transition][data-impact-id="Report.show"]')
    expect(edge).to_have_attribute("data-impact-degree", "possible")
    expect(edge.locator("[data-impact-reason]")).to_contain_text("tools/service.py")
    shot("impact-file")


def show_reason(row, text, shot, name):
    row.locator("summary").click()
    reason = row.locator("[data-impact-reason]")
    expect(reason).to_be_visible()
    expect(reason).to_contain_text("Project.report")
    expect(reason).to_contain_text(text)
    row.scroll_into_view_if_needed()
    shot(name)
    row.locator("summary").click()


def explain_plan(panel, shot):
    test = panel.locator("[data-impact-test=report_by_sha]")
    expect(test).to_have_count(1)
    option = panel.locator(".im-option:has([data-impact-test=report_by_sha])")
    option.locator("summary").click()
    reason = option.locator("[data-impact-reason]")
    expect(reason).to_be_visible()
    for step in ("Project.report", "Report.show", "report_revision", "report_by_sha"):
        expect(reason).to_contain_text(step)
    expect(option.locator("details > code")).to_contain_text("tests/test_service.py::ServiceTests::")
    option.scroll_into_view_if_needed()
    shot("impact-plan")


CASES = ("summary", "risks", "comparison", "permissions", "impact", "changes", "regression", "failure")


def run(browser, work, widths, output, cases):
    state = Store(work)
    projects = {"atlas": "Сам Atlas", "storefront": "Интернет-магазин", "marketplace": "Маркетплейс"}
    for name, title in projects.items():
        sample(state, name, title, audit_demo=False)  # Exercise the original v1/v2 pair with an uncovered audit.
    repo = work / "samples/atlas.git"
    versions = tuple(git(repo, "rev-parse", tag).strip() for tag in ("demo-v1.0", "demo-v2.0"))
    passwords = {role: secrets.token_urlsafe(20) for role in ("owner", "guest")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        for project in projects:
            state.grant(role, project, role)
    with serve(state) as url:
        shop = url + "?project=storefront&branch=main"
        market = url + "?project=marketplace&branch=main"
        regular = [case for case in cases if case != "failure"]
        for width in widths if regular else []:
            with session(browser, width, output, "review") as (page, shot):
                atlas = sign_in(page, url, "owner", passwords["owner"])
                assert parse_qs(urlsplit(atlas).query)["revision"] == [versions[1]]
                for case in regular:
                    if case == "summary":
                        verify_summary(page, atlas, shot)
                    elif case == "risks":
                        verify_risks(page, atlas, shop, work, shot)
                    elif case == "comparison":
                        verify_comparison(page, atlas, versions, shot)
                    elif case == "permissions":
                        with session(browser, width, output, "review-guest") as (guest, guest_shot):
                            sign_in(guest, url, "guest", passwords["guest"])
                            verify_permissions(page, guest, atlas, shop, shot, guest_shot)
                    elif case == "impact":
                        verify_impact(page, atlas, shot)
                    elif case == "changes":
                        verify_changes(page, atlas, versions, shot)
                    elif case == "regression":
                        verify_regression(page, atlas, shop, market, shot)
                    print("OK", width, case, flush=True)
        # Upload only after every width has exercised the no-report state in this store.
        if "failure" in cases:
            token = subprocess.check_output(
                [sys.executable, "-m", "tools.admin", "ci-token", "storefront"],
                cwd=ROOT, env=dict(os.environ, ATLAS_HOME=str(work)), text=True, timeout=10,
            ).strip()
            for width in widths:
                with session(browser, width, output, "failure") as (page, shot):
                    sign_in(page, url, "owner", passwords["owner"])
                    verify_failed_run(page, shop, token, shot)
                    print("OK", width, "failure", flush=True)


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
