"""Create two isolated local Git repositories from the bundled examples."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .admin import Store, home


def sample_link(repo, sha, location):
    from .links import permalink
    from .repo import RepoError

    try:
        path = location["path"]
        blob = next(repo._tree(sha, path, recursive=False), None)
    except RepoError:
        return None
    if not blob or blob[1][1] != b"39fa4fc8c6899cdd53b5fdfbf3074c675ffe7536":
        return None
    origin = "0f96d0b7e777bf365a5b80d77e881c32c904fd71"
    url = permalink(
        "https://github.com/alunyaka/atlas",
        "github",
        origin,
        {**location, "path": "examples/helpdesk/" + path},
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
    source = Path(__file__).resolve().parents[1] / "examples" / name
    with TemporaryDirectory() as work:
        shutil.copytree(
            source,
            work,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "artifacts"),
        )
        git("init", "-b", "main", "--template=")
        git("add", "--all")
        git(
            "-c",
            "user.name=Atlas",
            "-c",
            "user.email=atlas@localhost",
            "commit",
            "-m",
            "Исходная модель " + title,
        )
        git("clone", "--quiet", "--bare", "--no-local", work, str(origin))
    state.register(
        name,
        str(origin),
        "atlas" if name == "helpdesk" else ".",
        "main",
        title,
        "helpdesk" if name == "helpdesk" else "",
        "tests" if name == "helpdesk" else "",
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


if __name__ == "__main__":
    main()
