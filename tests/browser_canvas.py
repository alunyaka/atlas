"""Visual editing against real temporary Git branches. Run python tests/browser_canvas.py."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import secrets
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_company import Store, api, sample, serve
from browser_explore import select_view, settled
from tools import catalog, pipeline
from tools.service import Project


OLD = "Правка аналитики отклонена (403)"
NEW = "Аналитика доступна QA только для чтения (403)"
DOMAIN = "examples/atlas/domain.atlas"
DIALOG = ".editor dialog[open]"
SUBMIT = DIALOG + " footer button.primary"
AUDIT = "Попытка добавления записана в журнал"


def git(repo, *args):
    """Only called for the temporary repositories created by this script."""
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Atlas Demo",
         "-c", "user.email=demo@example.invalid", *args],
        cwd=repo, timeout=20,
    ).decode("utf-8")


def empty_shop(state):
    """No components, transitions or bindings. Only the product and the team's own sources exist."""
    project = state.home / "shop"
    project.mkdir()
    manifest = {"format": "atlas-project/1", "product": "Shop", "layers": {
        "analysis": ["domain.atlas"], "code": ["implementation.atlas"], "tests": ["tests.atlas"]
    }}
    files = {
        "atlas.project.json": json.dumps(manifest),
        "domain.atlas": 'atlas "0.1"\nproduct Shop "Покупки"\n',
        "implementation.atlas": 'atlas "0.1"\n',
        "tests.atlas": 'atlas "0.1"\n',
        "src/cart.py": '''def add_item(cart, available):
    if available:
        cart.append("sku")
    return available
''',
        "tests/test_cart.py": '''from src.cart import add_item


def test_retry():
    cart = []
    assert not add_item(cart, False) and not cart
    assert add_item(cart, True) and cart == ["sku"]
''',
    }
    for name, contents in files.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    origin = state.home / "shop.git"
    git(project, "init", "-q", "-b", "main", "--template=")
    git(project, "add", "--all")
    git(project, "commit", "-qm", "Покупки")
    git(project, "clone", "--bare", "--no-local", "-q", ".", str(origin))
    state.register("shop", str(origin), ".", "main", "Покупки", "src", "tests")
    return origin


def mixed_project(state, repo):
    """Publish analysis from a fixed commit. The other layers stay writable through Git."""
    prefix = "examples/atlas/"
    sha = git(repo, "rev-parse", "main").strip()
    manifest = json.loads(git(repo, "show", sha + ":" + prefix + "atlas.project.json"))
    layers = {key: {"repository": "atlas", "paths": [prefix + p for p in files]}
              for key, files in manifest["layers"].items()}
    layers["analysis"].update(source="api", repository="docs")
    catalog.prepare(state, {"id": "mixed", "title": "Сам Atlas · API", "layers": layers}, "owner", True)
    with state.db() as db:
        config = db.execute("SELECT * FROM projects WHERE id='mixed'").fetchone()
    service = Project(state, config)
    auth = pipeline.issue(state, {"project": "mixed", "version": service.version,
                                  "action": "issue", "layer": "analysis"}, "owner")
    payload = {"repository": "docs", "branch": "main", "sequence": 1, "commit": sha,
               "files": {p: git(repo, "show", sha + ":" + p) for p in layers["analysis"]["paths"]}}
    result = pipeline.publish(service, "analysis", "Bearer " + auth["token"], payload)
    assert result["revision"]


def agent_change(repo, branch, path, old, new):
    """A second author updates the same temporary remote through a separate checkout."""
    with TemporaryDirectory() as folder:
        work = Path(folder)
        git(work, "clone", "--quiet", "--no-local", "--branch", branch, str(repo), ".")
        file = work / path
        before = file.read_text(encoding="utf-8")
        assert before.count(old) == 1
        file.write_text(before.replace(old, new), encoding="utf-8")
        git(work, "commit", "-qm", "Уточнение от агента", "--", path)
        git(work, "push", "-q", "origin", "HEAD:refs/heads/" + branch)
        return git(work, "rev-parse", "HEAD").strip()


@contextmanager
def session(browser, width, output, role):
    page = browser.new_page(viewport={"width": width, "height": 900 if width >= 1440 else 800},
                            reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def shot(name):
        settled(page)
        assert not errors, errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), name
        if output:
            page.screenshot(path=output / f"canvas-{width}-{name}.png")

    try:
        yield page, shot
        assert not errors, errors
    except Exception:
        print(width, role, page.url, errors, flush=True)
        if output and not page.locator("input[type=password]").count():
            page.screenshot(path=output / f"canvas-{width}-{role}-failure.png")
        raise
    finally:
        page.close()


def login(page, url, project, name, passwords, branch="main"):
    page.goto(url + f"?project={project}&branch={branch}")
    page.fill("input[name=name]", name)
    page.fill("input[name=password]", passwords[name])
    with page.expect_response(api("workspace")) as response:
        page.press("input[name=password]", "Enter")
    assert response.value.ok
    source = response.value.json()["source"]
    assert (source["project"], source["user"], source["branch"]) == (project, name, branch)
    expect(page.locator("[data-action=edit]")).to_be_visible()
    return source


def request_url(page, action):
    address = urlsplit(page.url)
    return f"{address.scheme}://{address.netloc}/api/{action}?{address.query}"


def read(page, action):
    return page.request.get(request_url(page, action), fail_on_status_code=True).json()


def panel(page, key):
    if page.viewport_size["width"] <= 760:
        page.click(f"[data-ec-panel={key}]")
    expect(page.locator(".ec-" + key)).to_be_visible()


def canvas(page, tab):
    if not page.locator(".ed-canvas").is_visible():
        page.click("[data-ed=canvas]")
    page.click(f"[data-canvas-tab={tab}]")
    panel(page, "field")


def edit(page, tab, create=False):
    page.click("[data-action=edit]")
    if create:
        page.click("[data-action=create]")
    expect(page.locator(".ed-branch")).to_be_visible(timeout=15000)
    canvas(page, tab)
    source = read(page, "workspace")["source"]
    assert source["writable"] and source["branch"].startswith("atlas/")
    return source["branch"]


def fill(page, **values):
    form = page.locator(DIALOG)
    for key, value in values.items():
        field = form.locator(f'[name="{key}"]')
        if isinstance(value, bool):
            field.set_checked(value)
        elif field.evaluate("el => el.tagName") == "SELECT":
            field.select_option(value)
        else:
            field.fill(value)
    return form


def submit(page):
    page.click(SUBMIT)
    expect(page.locator(DIALOG)).to_have_count(0)
    expect(page.locator(".ed-commit")).to_be_enabled()


def preview(page, message):
    page.click(".ed-commit")
    dialog = fill(page, message=message)
    expect(dialog.locator(".ed-diff")).to_be_visible()
    expect(dialog.locator("[data-model-changes]")).to_be_visible()
    return dialog


def commit(page):
    with page.expect_response(api("workspace")) as opened, page.expect_response(api("commit")) as saved:
        page.click(SUBMIT)
    assert saved.value.ok and opened.value.ok
    result = opened.value.json()
    expect(page.locator("[data-action=edit]")).to_be_visible()
    assert not read(page, "files")["draft"]
    return result


def step(page, scenario, key):
    panel(page, "palette")
    page.click(f"[data-cfw-scenario={scenario}]")
    panel(page, "field")
    page.click(f"[data-cfw-step={key}]")
    panel(page, "inspector")


def verify_architecture(page, shot):
    """Create three connected objects from the palette, then try deleting a referenced service."""
    find = page.locator
    assert not read(page, "workspace")["model"]["components"]
    shot("empty")
    desktop = page.viewport_size["width"] >= 1024
    nodes = [("actor", "Buyer", "Покупатель"), ("service", "Basket", "Сервис корзины"),
             ("database", "Stock", "Остатки")]
    for kind, key, title in nodes:
        panel(page, "palette")
        add = find(f"[data-ca-add={kind}]")
        if desktop and key == "Buyer":
            add.drag_to(find(".ec-field"), target_position={"x": 120, "y": 240})
        else:
            add.click()
        fill(page, title=title, id=key)
        submit(page)
        panel(page, "field")
        expect(find(f"[data-ca-node={key}]")).to_contain_text(title)
        panel(page, "palette")
        expect(find(f"[data-ca-catalog={key}]")).to_contain_text(title)
    links = [("request", "Добавить товар", "Buyer", "Basket", "HTTPS"),
             ("stock", "Проверить остаток", "Basket", "Stock", "SQL")]
    for key, title, start, end, protocol in links:
        panel(page, "field")
        page.click("[data-ca-connect]")
        if desktop:
            page.click(f"[data-ca-node={start}]")
            page.click(f"[data-ca-node={end}]")
        else:
            page.click("[data-ca-ends]")
            fill(page, **{"from": start, "to": end})
        form = fill(page, title=title, id=key, protocol=protocol)
        expect(form.locator("[name=from]")).to_have_value(start)
        expect(form.locator("[name=to]")).to_have_value(end)
        submit(page)
    panel(page, "field")
    shot("cart")
    panel(page, "palette")
    page.click("[data-ca-catalog=Basket]")
    panel(page, "inspector")
    page.click("[data-ca-delete]")
    warning = find(DIALOG + " [data-ca-blocked]")
    expect(warning).to_be_visible()
    expect(warning).to_contain_text("request")
    expect(warning).to_contain_text("stock")
    expect(find(SUBMIT)).to_be_disabled()
    shot("dependencies")
    page.click(DIALOG + " footer [data-ed=dismiss]")
    panel(page, "field")
    expect(find("[data-ca-node=Basket]")).to_be_visible()
    preview(page, "Добавить архитектуру корзины")
    result = commit(page)
    model = result["model"]
    assert set(model["placements"]) == set(model["components"]) == {"Buyer", "Basket", "Stock"}
    for key, title, start, end, protocol in links:
        link = model["connections"][key]
        assert (link["title"], link["from"], link["to"], link["protocol"]) == (title, start, end, protocol)


def verify_scenarios(page, shot):
    """The alternative is a separate scenario. The retry remains the second step of the same one."""
    edit(page, "flow")
    page.click("[data-cfw-new]")
    form = fill(page, title="Повтор после отказа", id="retry_cart", given="Покупатель открыл карточку товара",
                moduleTitle="Корзина", module="Cart", initial="Товар выбран", action="Добавить в корзину",
                when="Товара нет в наличии", retryable=True, expect="После первой попытки корзина не изменилась")
    for key in ("request", "stock"):
        form.locator("[data-cfw-add-path]").click()
        form.locator("[name=path]").last.select_option(key)
    shot("new-flow")
    submit(page)
    step(page, "retry_cart", "first")
    page.click("[data-cfw-alternative]")
    fill(page, title="Добавление без повтора", id="direct_cart", retryable=False, when="Товар в наличии",
         outcome="Товар в корзине", expect="Товар добавлен с первой попытки")
    submit(page)
    step(page, "retry_cart", "first")
    page.click("[data-cfw-next]")
    fill(page, id="retry", action="", retryable=False, when="Остаток пополнен",
         outcome="Товар в корзине", expect="Товар добавлен со второй попытки")
    submit(page)
    step(page, "retry_cart", "retry")
    page.click("[data-cfw-expect]")
    fill(page, title=AUDIT, id="audit")
    submit(page)
    panel(page, "field")
    expect(page.locator(".cfw-option[data-cfw-open]")).to_have_count(1)
    expect(page.locator("li:has([data-cfw-step=first]) [data-cfw-open=direct_cart]")).to_contain_text("Товар в наличии")
    shot("flow")
    preview(page, "Различить отказ, повтор и успех с первой попытки")
    model = commit(page)["model"]
    module = model["modules"]["Cart"]
    assert module["states"][module["initial"]]["title"] == "Товар выбран"
    steps = model["scenarios"]["retry_cart"]["steps"]
    assert [(s["id"], s["transition"]) for s in steps] == [("first", "start"), ("retry", "retry")]
    first, retry = (module["transitions"][s["transition"]] for s in steps)
    assert first["source"] == first["target"] == retry["source"] == module["initial"]
    assert model["triggers"][first["on"]]["title"] == "Добавить в корзину"
    assert first["when"] == "Товара нет в наличии" and retry["when"] == "Остаток пополнен"
    assert first["on"] == retry["on"] and first["path"] == retry["path"] == ["request", "stock"]
    assert module["states"][retry["target"]]["title"] == "Товар в корзине"
    direct = model["scenarios"]["direct_cart"]["steps"]
    assert len(direct) == 1
    outcome = module["transitions"][direct[0]["transition"]]
    assert outcome["source"] == first["source"] and outcome["on"] == first["on"]
    assert outcome["when"] == "Товар в наличии" and outcome["target"] != first["target"]
    assert model["scenarios"]["retry_cart"]["expects"]["audit"] == AUDIT
    assert "audit" not in model["scenarios"]["direct_cart"]["expects"]


def forbidden(page, files, path):
    """Use the signed-in session's valid nonce to check server-side file authorization."""
    source = read(page, "workspace")["source"]
    headers = {"X-Atlas": "1", "X-Atlas-CSRF": read(page, "session")["csrf"]}
    body = {"revision": source["revision"], "layout": source["layout"],
            "changes": {path: 'atlas "0.1"\n'}}
    assert path not in files["layers"]
    response = page.request.post(request_url(page, "validate"), headers=headers, data=body)
    assert response.status == 403 and "изменение файла" in response.json()["error"]


def verify_permissions(page, shot):
    """QA can save a test binding without obtaining write access to the other two layers."""
    edit(page, "architecture")
    files = read(page, "files")
    assert set(files["layers"].values()) == {"tests"}
    forbidden(page, files, "domain.atlas")
    forbidden(page, files, "implementation.atlas")
    expect(page.locator("[data-ca-add], [data-ca-connect], [data-ca-apply], [data-ca-delete]")).to_have_count(0)
    canvas(page, "flow")
    step(page, "retry_cart", "retry")
    expect(page.locator("[data-cfw-apply]:enabled, [data-ec-bind-code]:enabled")).to_have_count(0)
    expect(page.locator(".ec-inspector [name=when]:enabled:not([readonly])")).to_have_count(0)
    expect(page.locator("[data-ec-bind-test]")).to_be_enabled()
    shot("qa")
    page.click("[data-ec-bind-test]")
    form = fill(page, id="retry_success", path="tests/test_cart.py", symbol="test_retry", start="4", end="7")
    covers = form.locator("[name=covers]")
    expect(covers).to_have_count(3)
    for option in covers.all():
        option.set_checked(option.get_attribute("value") != "audit")
    shot("checks")
    submit(page)
    assert set(read(page, "files")["draft"]["changes"]) == {"tests.atlas"}
    preview(page, "Связать отказ и повтор с автотестом")
    result = commit(page)
    assert result["model"]["tests"]["retry_success"]["scenario"] == "retry_cart"
    return result


def verify_bindings(dev, qa, shot, repo):
    """A developer records a call chain. QA follows the same branch and selects two expectations."""
    edit(dev, "flow")
    step(dev, "retry_cart", "retry")
    expect(dev.locator("[data-ec-bind-test]:enabled")).to_have_count(0)
    dev.click("[data-ec-bind-code]")
    calls = {"request": "POST /cart/items", "stock": "SELECT available FROM stock"}
    fill(dev, status="done", at="Basket", handler="add_item", source="src/cart.py",
         **{"call:" + link: value for link, value in calls.items()})
    submit(dev)
    preview(dev, "Привязать обработчик повторного добавления")
    code = commit(dev)
    binding = code["model"]["implements"]["Cart.retry"]
    assert binding["handler"] == "add_item" and binding["source"] == "src/cart.py"
    assert binding["at"] == "Basket" and binding["calls"] == calls
    assert code["source"]["sources"]["code:Cart.retry"] == "src/cart.py"
    qa.reload()
    expect(qa.locator("[data-action=edit]")).to_be_visible()
    result = verify_permissions(qa, shot)
    assert result["model"]["implements"] == code["model"]["implements"]
    assert result["source"]["branch"] == code["source"]["branch"]
    assert git(repo, "diff", "--name-only", code["source"]["revision"],
               result["source"]["revision"]).splitlines() == ["tests.atlas"]
    test = result["model"]["tests"]["retry_success"]
    assert test["target"] == "tests/test_cart.py::test_retry - 4:7"
    assert test["marker"] == {"path": "tests/test_cart.py", "symbol": "test_retry", "start": 4, "end": 7}
    checks = result["model"]["scenarios"]["retry_cart"]["expects"]
    assert set(test["covers"]) == {"result", "retryResult"}
    assert set(checks) - set(test["covers"]) == {"audit"}
    qa.goto(qa.url.partition("#")[0] + "#/architecture?view=tests&test=retry_success&step=retry")
    view = qa.locator(".am-projection")
    expect(view.locator("[data-p-status=hit]")).to_have_count(2)
    expect(view.locator("[data-p-status=missing][data-p-check=audit]")).to_contain_text(AUDIT)
    expect(view.locator(".ap-no-run")).to_contain_text("Нет данных о запуске")
    shot("gap")
    view.locator('[data-open-source="tests:retry_success"]').click()
    expect(qa.locator(".source-code .highlight")).to_have_count(4)
    expect(qa.locator(".source-code .highlight").first).to_contain_text("def test_retry(")
    qa.keyboard.press("Escape")


def verify_api(page, shot):
    """The project owner can edit Git layers, while the published diagram stays read-only."""
    edit(page, "architecture", create=True)
    source = read(page, "workspace")["source"]
    assert source["layers"]["analysis"]["source"] == "api" and source["access"]["analysis"] == "read"
    expect(page.locator(".ec-toolbar [data-ec-api=analysis]")).to_contain_text("API")
    expect(page.locator("[data-ca-node=Api]")).to_be_visible()
    expect(page.locator("[data-ca-add], [data-ca-connect], [data-ca-apply], [data-ca-delete]")).to_have_count(0)
    shot("api")
    canvas(page, "flow")
    step(page, "save_tests", "denied")
    expect(page.locator("[data-cfw-apply]:enabled, [data-cfw-new]:enabled")).to_have_count(0)
    expect(page.locator("[data-ec-bind-code]")).to_be_enabled()
    files = read(page, "files")
    assert set(files["layers"].values()) == {"code", "tests"}
    forbidden(page, files, "api.analysis/examples/atlas/domain.atlas")


def change_condition(page, value):
    step(page, "save_tests", "denied")
    condition = page.locator(".ec-inspector [name=when]")
    expect(condition).to_have_value(OLD)
    condition.fill(value)
    page.click("[data-cfw-apply]")
    expect(page.locator(".ed-commit")).to_be_enabled()
    expect(condition).to_have_value(value)


def verify_condition(page, shot, repo):
    """Undo and redo the single selected condition and compare every byte against the Git baseline."""
    find = page.locator
    source = read(page, "workspace")
    branch = edit(page, "flow", create=True)
    base = source["source"]["revision"]
    original = git(repo, "show", base + ":" + DOMAIN)
    assert original.count(OLD) == 1
    changed = original.replace(OLD, NEW)
    change_condition(page, NEW)
    shot("condition")
    page.click("[data-ed=undo]")
    expect(find(".ed-commit")).to_be_disabled()
    page.click("[data-ed=dsl]")
    expect(find(".ed-source textarea")).to_have_value(original)
    page.click("[data-ed=redo]")
    expect(find(".ed-source textarea")).to_have_value(changed)
    page.click("[data-ed=form]")
    expect(find("[data-picker]")).to_have_value("module Branch")
    expect(find('[data-edge=forbidden]').get_by_label("Условие", exact=True)).to_have_value(NEW)
    canvas(page, "flow")
    step(page, "save_tests", "denied")
    expect(find(".ec-inspector [name=when]")).to_have_value(NEW)
    dialog = preview(page, "Уточнить отказ QA при изменении аналитики")
    expect(dialog.locator("[data-model-changes]")).to_contain_text("Branch.forbidden")
    expect(dialog.locator(".ed-diff")).to_contain_text(OLD)
    expect(dialog.locator(".ed-diff")).to_contain_text(NEW)
    shot("review")
    result = commit(page)
    head = result["source"]["revision"]
    assert git(repo, "rev-parse", branch).strip() == head
    assert git(repo, "diff", "--name-only", base, head).splitlines() == [DOMAIN]
    assert git(repo, "show", head + ":" + DOMAIN) == changed
    assert git(repo, "rev-parse", "main").strip() == base
    page.reload()
    expect(find("[data-action=edit]")).to_be_visible()
    model = read(page, "workspace")["model"]
    assert model["modules"]["Branch"]["transitions"]["forbidden"]["when"] == NEW
    for key in ("save", "repeat"):
        assert model["modules"]["Branch"]["transitions"][key] == source["model"]["modules"]["Branch"]["transitions"][key]
        assert model["implements"]["Branch." + key] == source["model"]["implements"]["Branch." + key]
    assert model["scenarios"]["save_tests"] == source["model"]["scenarios"]["save_tests"]
    assert model["tests"]["qa_commit"] == source["model"]["tests"]["qa_commit"]
    assert "audit" in model["scenarios"]["save_tests"]["expects"]
    assert not any("audit" in t["covers"] for t in model["tests"].values() if t["scenario"] == "save_tests")


def verify_layout(page, shot, repo):
    """Move Api in a fresh branch, compare to main and reopen after an external title change."""
    find = page.locator
    before = read(page, "workspace")["model"]
    branch = edit(page, "architecture", create=True)
    panel(page, "palette")
    page.click("[data-ca-catalog=Api]")
    panel(page, "field")
    node = find("[data-ca-node=Api]")
    expect(node).to_contain_text("API проекта")
    node.scroll_into_view_if_needed()
    settled(page)
    if page.viewport_size["width"] >= 1024:
        box = node.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 32, y + 24, steps=8)
        page.mouse.up()
    else:
        node.press("ArrowRight")
    expect(find(".ed-commit")).to_be_enabled()
    panel(page, "field")
    shot("moved")
    preview(page, "Переместить API проекта")
    result = commit(page)
    new = result["model"]
    placement = new["placements"]["Api"]
    assert set(new["placements"]) == {"Api"}
    assert {k: v for k, v in new.items() if k != "placements"} == {
        k: v for k, v in before.items() if k != "placements"}
    changes = read(page, "diff")["changes"]
    assert [(c["kind"], c["id"]) for c in changes] == [("placements", "Api")]
    files = git(repo, "diff", "--name-only", "main", branch).splitlines()
    assert len(files) == 1
    original = git(repo, "show", "main:" + files[0])
    edited = git(repo, "show", branch + ":" + files[0])
    assert re.sub(r"placement\s+Api\s*\{[^}]+\}", "", edited).rstrip() == original.rstrip()
    page.goto(page.url.partition("#")[0] + "#/compare?only=1&map=components")
    expect(find(".cm-plot [data-cm-node][data-op=changed] code")).to_have_text("Api")
    find('.cm-group:has(summary:has-text("Расположение компонентов")) [data-row]').filter(has_text="Api").click()
    for field in ("Координата X", "Координата Y", "Ширина", "Высота"):
        expect(find(".cm-values")).to_contain_text(field)
    shot("compare")
    title = "API рабочей области"
    agent = agent_change(repo, branch, "examples/atlas/architecture.atlas", '"API проекта"', f'"{title}"')
    page.goto(page.url.partition("#")[0] + "#/")
    for _ in range(32):  # The service refreshes its Git cache every five seconds.
        if read(page, "head")["revision"] == agent:
            break
        page.wait_for_timeout(500)
    page.reload()
    expect(find("[data-action=edit]")).to_be_visible()
    refreshed = read(page, "workspace")
    assert refreshed["source"]["revision"] == agent, (refreshed["source"]["revision"], agent)
    assert refreshed["model"]["placements"]["Api"] == placement
    assert refreshed["model"]["components"]["Api"]["title"] == title
    edit(page, "architecture")
    panel(page, "palette")
    page.click("[data-ca-catalog=Api]")
    panel(page, "field")
    expect(node).to_contain_text(title)
    panel(page, "inspector")
    for key in ("x", "y", "width", "height"):
        expect(find(f".ec-inspector [name={key}]")).to_have_value(str(placement[key]))
    shot("renamed")


def verify_conflict(page, shot, repo):
    """Concurrent edits of different transitions in the same file require an explicit merge."""
    find = page.locator
    branch = edit(page, "flow", create=True)
    change_condition(page, NEW)
    original = git(repo, "show", branch + ":" + DOMAIN)
    local = original.replace(OLD, NEW)
    dialog = preview(page, "Уточнить доступ тестировщика")
    old, new = "Повтор со старой версией отклонён (409)", "Ожидалась свежая версия (409)"
    agent = agent_change(repo, branch, DOMAIN, old, new)
    with page.expect_response(api("commit")) as attempt:
        page.click(SUBMIT)
    assert attempt.value.status == 409
    assert git(repo, "rev-parse", branch).strip() == agent
    assert git(repo, "show", branch + ":" + DOMAIN) == original.replace(old, new)
    assert read(page, "files")["draft"]["changes"] == {"domain.atlas": local}
    page.reload()
    page.click("[data-ed=merge]")
    expect(dialog.locator(".ed-pair textarea").first).to_have_value(original.replace(old, new))
    merged = dialog.locator("[name=merged0]")
    expect(merged).to_have_value(local)
    shot("conflict")
    combined = local.replace(old, new)
    merged.fill(combined)
    dialog.locator(".ed-agree input").check()
    page.click(SUBMIT)
    expect(find(".ed-commit")).to_be_enabled()
    preview(page, "Сохранить обе правки после обновления ветки")
    result = commit(page)
    head = result["source"]["revision"]
    assert git(repo, "rev-parse", head + "^").strip() == agent
    assert git(repo, "show", head + ":" + DOMAIN) == combined


def verify_published_branch(page, shot):
    """The selected test follows the retry. Only its first step has a direct-success branch."""
    select_view(page, "scenarios")
    view = page.locator(".am-projection")
    branch = view.locator("[data-p-scenario=direct_cart]")
    expect(view.locator(".ap-test")).to_have_text("retry_success")
    expect(view.locator("[data-p-step=retry]")).to_have_attribute("aria-pressed", "true")
    expect(view.locator(".ap-result")).to_have_count(1)
    expect(view.locator(".ap-result.ap-current")).to_contain_text("Остаток пополнен")
    expect(branch).to_have_count(0)
    shot("retry")
    view.locator("[data-p-step=first]").click()
    expect(view.locator("[data-p-step=first]")).to_have_attribute("aria-pressed", "true")
    expect(view.locator(".ap-test")).to_have_text("retry_success")
    expect(view.locator(".ap-result")).to_have_count(2)
    expect(view.locator(".ap-result.ap-current")).to_contain_text("Товара нет в наличии")
    expect(branch).to_have_text("Добавление без повтора")
    expect(view.locator(".ap-result:has([data-p-scenario=direct_cart])")).to_contain_text("Товар в наличии")
    shot("first")


def run(browser, work, widths, output):
    state = Store(work)
    shop = empty_shop(state)
    sample(state, "atlas", "Сам Atlas", audit_demo=False)  # Exercise the original v1/v2 pair with an uncovered audit.
    atlas = state.home / "samples/atlas.git"
    passwords = {name: secrets.token_urlsafe(20) for name in ("analyst", "developer", "qa", "owner")}
    for role, password in passwords.items():
        state.account(role, password, role + "@example.invalid")
        state.grant(role, "shop", role)
    state.grant("analyst", "atlas", "analyst")
    mixed_project(state, atlas)
    with serve(state) as url:
        for width in widths:
            with session(browser, width, output, "analyst") as (page, shot):
                origin = login(page, url, "shop", "analyst", passwords)
                branch = edit(page, "architecture", create=True)
                verify_architecture(page, shot)
                verify_scenarios(page, shot)
                assert git(shop, "rev-parse", "main").strip() == origin["revision"]
            with (session(browser, width, output, "developer") as (dev, _),
                  session(browser, width, output, "qa") as (qa, shot)):
                login(dev, url, "shop", "developer", passwords, branch)
                login(qa, url, "shop", "qa", passwords, branch)
                verify_bindings(dev, qa, shot, shop)
                verify_published_branch(qa, shot)
            with session(browser, width, output, "owner") as (page, shot):
                login(page, url, "mixed", "owner", passwords)
                verify_api(page, shot)
            with session(browser, width, output, "atlas") as (page, shot):
                login(page, url, "atlas", "analyst", passwords)
                verify_condition(page, shot, atlas)
                page.goto(url + "?project=atlas&branch=main")
                verify_layout(page, shot, atlas)
                page.goto(url + "?project=atlas&branch=main")
                verify_conflict(page, shot, atlas)
            print("OK", width, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--width", type=int, nargs="+", default=[1440, 1280])
    args = parser.parse_args()
    with TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            run(browser, Path(work), args.width, args.screenshots)
        finally:
            browser.close()
