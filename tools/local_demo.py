"""Prepare or check the examples in the dedicated local Compose service."""

import argparse
import getpass
import http.client
import json
import os
import sqlite3
import subprocess

from . import seed
from .admin import Store, home
from .repo import MANIFEST

PROJECT = "market-ci"
SAMPLES = {
    "atlas": ("Сам Atlas", "owner"),
    "storefront": ("Интернет-магазин", "owner"),
    "helpdesk": ("Внутренняя поддержка", "owner"),
    "marketplace": ("Маркетплейс", "viewer"),
}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


class LocalAtlas:
    """Only talk to the server in this container. Never redirect a password or key."""

    def __init__(self, port=3000):
        self.port = port
        self.headers = {"X-Atlas": "1"}

    def call(self, path, body=None, *, token=None):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=90)
        try:
            raw = json.dumps(body).encode() if body is not None else None
            headers = {"Authorization": "Bearer " + token} if token else self.headers
            client.request(
                "POST" if raw else "GET", path, raw, {"Content-Type": "application/json", **headers}
            )
            response = client.getresponse()
            data = json.loads(response.read())
            require(response.status == 200, f"{path} HTTP {response.status} · {data.get('error', '')}")
            if path == "/api/login":
                self.headers["Cookie"] = response.getheader("Set-Cookie").split(";", 1)[0]
            return data
        finally:
            client.close()

    def login(self, password):
        self.call("/api/login", {"name": "demo", "password": password})
        self.headers["X-Atlas-CSRF"] = self.call("/api/session")["csrf"]


def mixed_project(api, origin):
    # Simulate a CI checkout at the exact commit created by tools.seed.
    def git(*args):
        return subprocess.check_output(["git", "-C", str(origin), *args], timeout=30).decode()

    sha = git("rev-parse", "refs/heads/main").strip()
    paths = json.loads(git("show", f"{sha}:{MANIFEST}"))["layers"]
    layers = {
        name: {
            "source": "git" if name == "analysis" else "api",
            "repository": "marketplace",
            "base": "main",
            "paths": files,
        }
        for name, files in paths.items()
    }

    def project():
        return next((p for p in api.call("/api/catalog")["projects"] if p["id"] == PROJECT), None)

    current = project()
    if not current:
        api.call("/api/save-project", {"id": PROJECT, "title": "Маркетплейс · Git + API", "layers": layers})
        current = project()
    for layer in ("code", "tests"):
        # A killed process may have left a key behind before or after publication.
        publication = current["publications"].get(layer)
        require(publication is not None, "Изменены настройки демо. Проверьте проект market-ci.")
        key = {"project": PROJECT, "version": current["version"], "layer": layer}
        if publication["hasKey"]:
            api.call("/api/layer-key", {**key, "action": "revoke"})
        if publication.get("sha"):
            continue
        files = {path: git("show", f"{sha}:{path}") for path in paths[layer]}
        payload = dict(repository="marketplace", branch="main", commit=sha, sequence=1, files=files)
        url = f"/api/publish?project={PROJECT}&layer={layer}"
        token = api.call("/api/layer-key", {**key, "action": "issue"})["token"]
        try:
            status = api.call(url, payload, token=token)["status"]
            print(f"POST /api/publish · {layer} · {status}")
            require(
                api.call(url, payload, token=token)["status"] == "unchanged",
                "Версия изменилась при повторе.",
            )
        finally:
            api.call("/api/layer-key", {**key, "action": "revoke"})


def verify(api):
    projects = {p["id"] for p in api.call("/api/session")["projects"]}
    for name in (*SAMPLES, PROJECT):
        if name in ("storefront", "atlas") and name not in projects:
            print(f"Для добавления проекта {name} запустите помощник с --add-{name}.")
            continue
        ws = api.call("/api/workspace?project=" + name)
        require(not ws.get("pending"), f"{name} · ожидается публикация слоёв.")
        model = ws["model"]
        print(f"{name} · модулей {len(model['modules'])} · автотестов {len(model['tests'])}")
        if name == PROJECT:
            sources = {k: v["source"] for k, v in ws["source"]["layers"].items()}
            require(
                sources == {"analysis": "git", "code": "api", "tests": "api"},
                "Состав источников изменился. Проверьте настройки market-ci.",
            )
            require("late_money" in model["tests"], "На карте не найден тест late_money.")


def run(state, api, check_only, *, add_storefront=False, add_atlas=False):
    require(api.call("/healthz").get("ok"), "Сервер ещё не запущен.")
    pending = state.home / ".demo-pending"
    with state.db() as db:
        populated = any(
            db.execute("SELECT 1 FROM " + table + " LIMIT 1").fetchone()
            for table in ("users", "repositories", "projects")
        )
    create = not populated and not check_only
    if create:
        password = getpass.getpass("Задайте пароль для demo (12–256 символов): ")
        require(12 <= len(password) <= 256, "Длина пароля от 12 до 256 символов. Повторите команду.")
        require(password == getpass.getpass("Повторите пароль: "), "Пароли не совпадают. Повторите команду.")
        pending.touch()
        state.account("demo", password, "demo@example.org")
    else:
        require(populated, "Сначала запустите без --check для создания примеров.")
        password = getpass.getpass("Пароль demo: ")

    # Only a fresh installation or a retry of this helper's own setup may seed data.
    installing = pending.exists() and not check_only
    if installing:
        with state.db() as db:
            existing = {row["id"] for row in db.execute("SELECT id FROM projects")}
        if not create:
            api.login(password)
            api.call("/api/logout", {})
        state.admin("demo")
        for name, (title, role) in SAMPLES.items():
            if name not in existing:
                seed.sample(state, name, title)
            state.grant("demo", name, role)

    if (add_storefront or add_atlas) and not installing:
        api.login(password)
        try:
            require(api.call("/api/session")["administrator"], "Нужны права администратора demo.")
        finally:
            api.call("/api/logout", {})
        for name, requested in (("atlas", add_atlas), ("storefront", add_storefront)):
            if not requested:
                continue
            with state.db() as db:
                exists = db.execute("SELECT id FROM projects WHERE id=?", (name,)).fetchone()
                registered = db.execute("SELECT id FROM repositories WHERE id=?", (name,)).fetchone()
            if not exists:
                require(not registered, f"Имя репозитория {name} уже занято. Данные не изменены.")
                title, role = SAMPLES[name]
                seed.sample(state, name, title)
                state.grant("demo", name, role)
    api.login(password)
    try:
        if installing:
            mixed_project(api, state.home / "samples/marketplace.git")
        verify(api)
        if installing:
            pending.unlink()
    finally:
        api.call("/api/logout", {})
    print("OK · Atlas · demo")


def main():
    parser = argparse.ArgumentParser(description="Подготовить локальные примеры Atlas")
    parser.add_argument("--update", action="store_true", help="Обновить существующий том при остановленном сервере")
    parser.add_argument("--check", action="store_true", help="Только проверить доступ к примерам")
    parser.add_argument(
        "--add-storefront", action="store_true", help="Добавить пример магазина к старому демо"
    )
    parser.add_argument(
        "--add-atlas", action="store_true", help="Добавить модель самого Atlas к старому демо"
    )
    args = parser.parse_args()
    if args.update and (args.add_storefront or args.add_atlas or args.check):
        parser.error("--update выполняется отдельно от --check и --add-*")
    if args.check and (args.add_storefront or args.add_atlas):
        parser.error("--check нельзя совмещать с добавлением проектов")
    require(
        os.getenv("ATLAS_LOCAL_DEMO") == os.getenv("ATLAS_HTTP_LOCAL") == "1",
        "Для локальной пробы используйте docker compose -f compose.demo.yaml.",
    )
    os.umask(0o077)
    folder = home()
    if args.update:
        require((folder / "atlas.sqlite").is_file(), "Том демо не подготовлен. Сначала установите примеры.")
    else:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The container is Linux on every supported host. Lock across compose exec sessions.
    import fcntl

    with (folder / ".demo-lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Настройка демо уже выполняется в другом терминале.")
        if args.update:
            from .demo_update import service_lock, update

            with service_lock(folder, exclusive=True):
                update(Store(folder), getpass.getpass("Пароль администратора demo: "))
        else:
            run(Store(folder), LocalAtlas(), args.check, add_storefront=args.add_storefront, add_atlas=args.add_atlas)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Настройка прервана. Чтобы продолжить, повторите команду в терминале.")
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, http.client.HTTPException) as error:
        raise SystemExit(
            f"Не удалось проверить Atlas. Выполните docker compose -f compose.demo.yaml logs atlas. {error}"
        )
