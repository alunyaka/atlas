"""Exercise AtlasKit DSL 1.0 using temporary Git, WSGI, the real publisher and Chromium."""

import argparse
import json
from pathlib import Path
import secrets
from shutil import copytree, which
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from browser_canvas import commit, git, preview, read, session
from browser_company import ROOT, Store, api, serve
from browser_explore import sign_in
from browser_review import comparison
from browser_studio import search
from tools.publish import publish


KIT = ROOT / "AtlasKit/examples/quantity/atlas-v1"
EXTRA = "code.security"
CARD = '[data-meta-card="Validator"]'
REVIEW = '[data-meta-key="security.review"][data-meta-layer="code.security"]'


def fixture(state):
    """Keep an earlier revision whose only difference is an extension property."""
    project = copytree(KIT, state.home / "source")
    origin = state.home / "quantity.git"
    git(project, "init", "-q", "-b", "main", "--template=")
    path = project / "security.atlas"
    current = path.read_text(encoding="utf-8")
    path.write_text(current.replace('"required"', '"pending"'), encoding="utf-8")
    git(project, "add", "--all")
    git(project, "commit", "-qm", "Подготовить проверку")
    before = git(project, "rev-parse", "HEAD").strip()
    path.write_text(current, encoding="utf-8")
    git(project, "commit", "-qam", "Сделать проверку обязательной")
    after = git(project, "rev-parse", "HEAD").strip()
    git(project, "clone", "--bare", "--no-local", "-q", ".", str(origin))
    state.register("atlas", str(origin), ".", "main", "Проверка количества")
    return before, after


def verify_metadata(page, shot):
    """Search free text, apply exact property filters and switch one extension off and back on."""
    find = page.locator
    query = search(page)
    query.fill("required")
    item = find('nav a[href*="node=Validator"]')
    expect(item.locator('[data-meta-hit="security.review"]')).to_contain_text("required")
    query.fill("")
    find("[data-meta-toggle]").click()
    for key, value in (("@subtype", "python.function"), ("owner", "catalog"), ("security.review", "required")):
        find("[data-meta-filter]").select_option(key)
        find("[data-meta-value]").fill(value[:-1])
        expect(item).to_have_count(0)
        find("[data-meta-value]").fill(value)
        expect(item.locator("[data-meta-hit]")).to_contain_text(value)
    shot("filter")
    item.click()
    card = find(CARD).filter(has=find("[data-subtype]"))
    expect(card.locator("[data-subtype] dd")).to_have_text("python.function")
    expect(card.locator("[data-meta-key=owner] dd")).to_have_text("catalog")
    expect(card.locator(REVIEW + " dd")).to_have_text("required")
    card.scroll_into_view_if_needed()
    shot("properties")
    checkbox = find(f'[data-extra-layer="{EXTRA}"]')
    for enabled in (False, True):
        if not checkbox.is_visible():
            find("[data-extra-layers]").click()
        checkbox.set_checked(enabled)
        expect(card.locator(REVIEW)).to_have_count(int(enabled))
        expect(card.locator("[data-meta-key=owner] dd")).to_have_text("catalog")
        if not enabled:
            shot("hidden")
    page.keyboard.press("Escape")


def narrow(page, shot, item, name):
    size = page.viewport_size
    page.set_viewport_size({"width": 390, "height": 800})
    item.scroll_into_view_if_needed()
    shot(name + "-mobile")
    page.set_viewport_size(size)


def verify_preservation(page, shot):
    """Commit one typed property and check the complete model and untouched file contents."""
    find = page.locator
    find("[data-action=edit]").click()
    find("[data-action=create]").click()
    expect(find('[data-file="security.atlas"]')).to_be_visible()
    before = read(page, "files")["files"]
    find('[data-file="architecture.atlas"]').click()
    find("[data-picker]").select_option("component Validator")
    expect(find("[data-ed-subtype]")).to_have_value("python.function")
    if find("[data-ed-meta]:not([open])").count():
        find("[data-ed-meta] summary").click()
    owner = find('[data-ed-meta-key="owner"]')
    with page.expect_response(api("validate")) as validation:
        owner.fill('"inventory"')
    assert validation.value.ok
    expect(find("[data-ed=commit]")).to_be_enabled()
    shot("editor")
    narrow(page, shot, owner, "editor")
    preview(page, "Передать валидатор команде inventory")
    result = commit(page)
    expected = before["architecture.atlas"].replace('owner "catalog"', 'owner "inventory"')
    assert read(page, "files")["files"] == {**before, "architecture.atlas": expected}
    node = result["model"]["components"]["Validator"]
    assert node["meta"] == {"owner": "inventory", "tags": ["quantity", "validation"]}
    assert node["subtype"] == "python.function"
    assert node["extensions"] == [{"layer": EXTRA, "namespace": "security", "meta": {"review": "required"}}]
    with page.expect_response(api("workspace")) as reopened:
        page.reload()
    assert reopened.value.json()["model"]["components"]["Validator"] == node


def verify_layer_settings(page, url, shot, revision):
    """Add and remove a layer, then save and publish the same namespace via its own API key."""
    page.goto(url + "?manage=project")
    find = page.locator
    find("[name=id]").fill("quantities")
    find("[name=title]").fill("Проверка количества · Git и API")
    layers = json.loads((KIT / "atlas.project.json").read_text(encoding="utf-8"))["layers"]
    for key in ("analysis", "code", "tests"):
        find(f'[name="{key}-paths"]').fill("\n".join(layers[key]))
    layer = find(f'[data-layer-name="{EXTRA}"]')
    for remove in (True, False):
        find("[data-layer-new]").click()
        find("[data-layer-base]").select_option("code")
        find("[data-layer-namespace]").fill("security")
        find("[data-layer-add]").click()
        expect(layer).to_be_visible()
        if remove:
            layer.locator("[data-layer-remove]").click()
            expect(layer).to_have_count(0)
    layer.locator("[value=api]").check()
    layer.locator(f'[name="{EXTRA}-id"]').fill("security")
    layer.locator(f'[name="{EXTRA}-paths"]').fill("security.atlas")
    expect(layer.locator(f'[name="{EXTRA}-base"]')).to_have_value("main")
    layer.scroll_into_view_if_needed()
    shot("settings")
    narrow(page, shot, layer, "settings")
    find("[value=save]").click()
    card = find(f'[id="{EXTRA}"]')
    card.locator(".publish-detail summary").click()
    endpoint = card.locator(".copy-field code").last.text_content()
    assert endpoint == url + "api/publish?project=quantities&layer=code.security"
    shot("publication")
    narrow(page, shot, card.locator(".publish-detail summary"), "publication")
    card.locator("[data-key=issue]").click()
    token = card.locator(".key-once code").text_content()
    card.locator("[data-key=hide]").click()
    expect(find(".key-once")).to_have_count(0)
    result = publish(endpoint, {
        "repository": "security", "branch": "main", "commit": revision, "sequence": 1,
        "files": {"security.atlas": (KIT / "security.atlas").read_text(encoding="utf-8")},
    }, token)
    assert result["layer"] == EXTRA and result["revision"]
    find(".refresh-status").click()
    expect(card.locator(".received")).to_be_visible()
    page.goto(url + "?project=quantities#/architecture?node=Validator&zoom=3")
    expect(find(CARD + " " + REVIEW + " dd")).to_have_text("required")
    shot("published")


def verify_compare(page, url, versions, shot, *, guest=False):
    """Identify a changed extension property on both revisions without highlighting stable fields."""
    if guest:
        search(page).fill("required")
        expect(page.locator('nav a[href*="node=Validator"]')).to_have_count(0)
        expect(page.locator('[data-meta-filter] option[value="security.review"]')).to_have_count(0)
        expect(page.locator("[data-extra-layers]")).to_have_count(0)
    panel = comparison(page, url + "?project=atlas&branch=main", versions)
    if guest:
        expect(panel).to_contain_text("В доступных слоях модели изменений нет.")
        expect(page.locator("[data-row]")).to_have_count(0)
        shot("guest")
        return
    panel.locator("[data-row]").click()
    values = page.locator(".cm-values")
    expect(values.locator(REVIEW + ".cm-highlight dd")).to_have_text(["pending", "required"])
    expect(values.locator("[data-meta-key=owner].cm-highlight")).to_have_count(0)
    values.first.scroll_into_view_if_needed()
    shot("comparison")
    if page.viewport_size["width"] < 760:
        values.last.scroll_into_view_if_needed()
        shot("comparison-after")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as work, sync_playwright() as pw:
        state = Store(Path(work))
        versions = fixture(state)
        password = secrets.token_urlsafe(24)
        state.account("owner", password, "owner@example.invalid")
        state.grant("owner", "atlas", "owner")
        state.admin("owner")
        guest = secrets.token_urlsafe(24)
        state.account("guest", guest, "guest@example.invalid")
        state.grant("guest", "atlas", "guest")
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            with serve(state) as url:
                with session(browser, 1440, args.screenshots, "guest") as (page, shot):
                    sign_in(page, url, "guest", guest)
                    verify_compare(page, url, versions, shot, guest=True)
                for width in (1440, 390):
                    with session(browser, width, args.screenshots, "dsl") as (page, shot):
                        sign_in(page, url, "owner", password)
                        verify_metadata(page, shot)
                        if width == 1440:
                            verify_preservation(page, shot)
                        verify_compare(page, url, versions, shot)
                        if width == 1440:
                            verify_layer_settings(page, url, shot, versions[1])
                        print("OK · DSL 1.0 ·", width, flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
