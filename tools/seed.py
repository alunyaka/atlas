"""Create isolated local Git repositories from the bundled examples."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .admin import Store, home


SAMPLE_LINKS = {
    # Local samples have no remote web UI. Pin public files by blob ID and commit.
    "helpdesk": (
        "tests/test_flow.py",
        "39fa4fc8c6899cdd53b5fdfbf3074c675ffe7536",
        "0f96d0b7e777bf365a5b80d77e881c32c904fd71",
    ),
    "storefront": (
        "tests/test_add_to_korzina.py",
        "04a62cbef048820e9eed708c12f30c8314d8c705",
        "e9f4f8bf1b59480f2f14735cff8037491e5beaf0",
    ),
    "atlas": {
        "tests/browser_architecture.py": "8c04a751fc9e3d28067c91ec8e4845683409c3e1",
        "tests/browser_canvas.py": "417782302b2abd0b393e51e9b47aa89a5bc8d257",
        "tests/browser_explore.py": "cb776c8724386d5a7f26c83aefc2195d8f77b7af",
        "tests/browser_journeys.py": "9d5029831c1cb23e4ec67ee78beb6a5079efd509",
        "tests/test_annotations.py": "0506e302783e9fc834f17cbd598b54214a772096",
        "tests/test_company.py": "0aaf425ad3ceb59a87a4ceeca5c6562f648debed",
        "tests/test_comparison.py": "eae09e83e58218894cc141df238f30180ac30483",
        "tests/test_inventory.py": "feb0b67f593330c51cdfb8fbbeb897067eeeb378",
        "tests/test_javascript_links.py": "9dbbc1bc2b2a3089ae4d0647ba379c12d07129d5",
        "tests/test_placements.py": "65c68d4260aef1ca7cca8635dbda4647101b7265",
        "tests/test_service.py": "b24602be8ceaf3fc137cb3b0a21b05dd0ffad31d",
    },
}


def sample_link(repo, sha, location, name):
    from .links import permalink
    from .repo import RepoError

    path = location["path"]
    if name == "atlas":
        expected = SAMPLE_LINKS[name].get(path)
        if not expected:
            return None
        origin = "db72df7234d8a53234bc78266ef22ca0ffc3e10c"
        remote_path = path
    else:
        filename, expected, origin = SAMPLE_LINKS[name]
        if path != filename:
            return None
        remote_path = f"examples/{name}/" + path
    try:
        blob = next(repo._tree(sha, path, recursive=False), None)
    except RepoError:
        return None
    if not blob or blob[1][1] != expected.encode("ascii"):
        return None
    url = permalink(
        "https://github.com/alunyaka/atlas",
        "github",
        origin,
        {**location, "path": remote_path},
    )
    return {"url": url, "sha": origin, "provider": "github", "sample": True}


def sample(state, name, title):
    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=work, text=True
        ).strip()

    origin = state.home / "samples" / (name + ".git")
    origin.parent.mkdir(parents=True, exist_ok=True)
    if origin.exists():
        raise ValueError(f"{origin} уже существует. Пример не изменён.")
    repo = Path(__file__).resolve().parents[1]
    source = repo / "examples" / name
    root = {"atlas": "examples/atlas", "helpdesk": "atlas"}.get(name, ".")
    code = {"atlas": "tools,web", "helpdesk": "helpdesk"}.get(name, "")

    def commit(message):
        git("add", "--all")
        git("-c", "user.name=Atlas", "-c", "user.email=atlas@localhost", "commit", "-m", message)

    with TemporaryDirectory() as work:
        git("init", "-b", "main", "--template=")
        if name == "atlas":
            # Only include the public files used by the self-demo, never a user's
            # repository, build credentials, data directory or Git configuration.
            for path in (
                "tools/admin.py",
                "tools/atlas.py",
                "tools/check_self.py",
                "tools/company.py",
                "tools/comparison.py",
                "tools/links.py",
                "tools/repo.py",
                "tools/service.py",
                "web/annotations.js",
                "web/architecture-details.js",
                "web/architecture-model.js",
                "web/architecture-navigation.js",
                "web/architecture.js",
                "web/canvas-architecture.css",
                "web/canvas-architecture.js",
                "web/canvas-bindings.js",
                "web/canvas-flow.css",
                "web/canvas-flow.js",
                "web/canvas-source.js",
                "web/code-filter.js",
                "web/comparison-model.js",
                "web/comparison.js",
                "web/editor-canvas.css",
                "web/editor-canvas.js",
                "web/editor.css",
                "web/editor.js",
                "web/i18n.js",
                "web/local-map.css",
                "web/local-map.js",
                "web/projection-shell.css",
                "web/projection-shell.js",
                "web/projections.css",
                "web/projections.js",
                "web/scenario-paths.js",
                "web/workspace.css",
                "web/workspace.js",
                *SAMPLE_LINKS["atlas"],
            ):
                target = Path(work) / path
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(repo / path, target)
        destination = Path(work) / root if name == "atlas" else Path(work)
        shutil.copytree(
            source,
            destination,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "artifacts"),
        )
        if name == "atlas":
            release = list(destination.glob("release-*.atlas"))
            for path in release:
                path.write_text('atlas "0.1"\n', encoding="utf-8")
            commit("Демо 1.0 · Сеансы, права, редактор и работа с ветками")
            git("tag", "demo-v1.0")
            git("branch", "atlas/demo/baseline")
            for path in release:
                shutil.copyfile(source / path.name, path)
            commit("Демо 2.0 · Отчёт CI для конкретной версии модели")
            git("tag", "demo-v2.0")
        else:
            commit("Исходная модель " + title)
        git("clone", "--quiet", "--bare", "--no-local", work, str(origin))
    state.register(
        name,
        str(origin),
        root,
        "main",
        title,
        code,
        "tests" if name in SAMPLE_LINKS else "",
    )
    print(name, origin)


def main():
    os.umask(0o077)
    state = Store(home())
    with state.db() as db:
        if db.execute("SELECT id FROM projects LIMIT 1").fetchone():
            raise SystemExit("Используйте пустой каталог данных для демонстрационных проектов.")
    sample(state, "helpdesk", "Внутренняя поддержка")
    sample(state, "marketplace", "Маркетплейс")
    sample(state, "storefront", "Интернет-магазин")
    sample(state, "atlas", "Сам Atlas")


if __name__ == "__main__":
    main()
