"""Prepare and atomically install local demo commits without checking out project files."""

import os
from pathlib import Path
import re
import subprocess


MAIN = "refs/heads/main"
BASELINE = "refs/heads/atlas/demo/baseline"
INSTALLED = "refs/atlas-demo/installed"
V1 = "refs/tags/demo-v1.0"
V2 = "refs/tags/demo-v2.0"
COURSE = {
    V1: "Демо 1.0 · Сеансы, права, редактор и работа с ветками",
    V2: "Демо 2.0 · Отчёт CI для конкретной версии модели",
    "refs/tags/demo-audit-before": "До изменения · Четыре проверки из пяти",
    "refs/tags/demo-audit-after": "После изменения · Проверка записи в журнале",
    MAIN: "Сам Atlas · Рабочая версия без учебного отчёта",
}
MANAGED = {BASELINE, INSTALLED, *COURSE}
SHA = re.compile("[0-9a-f]{40}")
ZERO = "0" * 40
AUTHOR = "Atlas <atlas@localhost>"


class Conflict(ValueError):
    """The repository cannot safely be updated or recovered."""


def _run(origin, *args, data=b""):
    # No network transports, user config, hooks or inherited Git overrides.
    env = {
        "PATH": os.environ["PATH"], "LC_ALL": "C", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    try:
        result = subprocess.run(
            ["git", "--git-dir=.", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
             "-c", "user.name=Atlas", "-c", "user.email=atlas@localhost", *args],
            cwd=origin, env=env, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        raise Conflict("Не удалось выполнить Git для локального примера.") from None
    if result.returncode:
        raise Conflict("Не удалось проверить или изменить локальный репозиторий Git.")
    return result.stdout


def read_text(origin, *args):
    """Preserve the exact contents of Git blobs, including trailing newlines."""
    try:
        return _run(origin, *args).decode("utf-8")
    except UnicodeError:
        raise Conflict("Не удалось прочитать данные примера в UTF-8.") from None


def git(origin, *args):
    return read_text(origin, *args).strip()


def _refs(origin):
    repo = Path(origin)
    # A nested symlink (e.g. refs/heads or a loose-object directory) can
    # redirect an otherwise valid update outside the sample's bare repository.
    foreign = ("commondir", "shallow", "objects/info/alternates", "info/grafts")
    if (repo.is_symlink() or not repo.is_dir() or any(p.is_symlink() for p in repo.rglob("*"))
            or any((repo / path).exists() for path in foreign)
            or git(repo, "rev-parse", "--is-bare-repository") != "true" or git(repo, "symbolic-ref", "HEAD") != MAIN):
        raise Conflict("Нужен штатный локальный репозиторий примера.")
    refs = {}
    listing = read_text(repo, "for-each-ref", "--format=%(refname) %(objectname) %(objecttype) %(symref)")
    for line in listing.rstrip("\n").split("\n") if listing else ():
        ref, sha, kind, symbolic = line.split(" ", 3)
        if ref in MANAGED and (symbolic or kind != "commit" or not SHA.fullmatch(sha)):
            raise Conflict("Изменены служебные ссылки Git.")
        refs[ref] = sha
    if any((repo / ref).exists() for ref in MANAGED - refs.keys()):
        raise Conflict("Не удалось прочитать служебные ссылки Git.")
    return refs


def _release(origin, refs, name, title):
    """Recognize the single-commit examples and both generations of the Atlas lesson."""
    head = refs.get(MAIN)
    if not head or refs.get(INSTALLED, head) != head:
        raise Conflict("Изменена основная ветка примера.")
    messages = {MAIN: "Исходная модель " + title}
    if name == "atlas":
        # The initial self-demo ended at demo-v2.0, before both audit lessons.
        messages = {V1: COURSE[V1], V2: COURSE[V2]} if refs.get(V2) == head else COURSE
        if refs.get(BASELINE) != refs.get(V1) or any(k in refs and k not in messages for k in COURSE if k != MAIN):
            raise Conflict("Изменены учебные метки или ветка atlas/demo/baseline.")
    trees = {}
    for ref, subject in reversed(messages.items()):
        if not head or refs.get(ref) != head:
            raise Conflict("Изменены учебные метки или история примера.")
        row = git(origin, "show", "-s", "--no-show-signature", "--format=%T%n%P%n%an <%ae>%n%cn <%ce>%n%B", head)
        fields = row.split("\n", 4)
        if (len(fields) != 5 or fields[2:] != [AUTHOR, AUTHOR, subject] or
                (fields[1] and not SHA.fullmatch(fields[1]))):
            raise Conflict("Изменена основная ветка или история примера.")
        trees[ref], head = fields[:2]
    # A legacy volume has no installed ref. Its original release must start
    # at the root commit. Updated volumes keep prior releases as ancestors.
    if head and INSTALLED not in refs:
        raise Conflict("Основная ветка не соответствует истории поставки.")
    return messages, trees


def verify_release(origin, name, title):
    """Verify the installation history without staging or writing anything."""
    _release(origin, _refs(origin), name, title)


def prepare(origin, fresh, name, title, *, drafts=()):
    """Stage immutable Git objects. Leave every ref untouched until the journal is durable."""
    old, new = _refs(origin), _refs(fresh)
    previous, trees = _release(origin, old, name, title)
    messages, target = _release(fresh, new, name, title)
    if trees == target:
        return {}, {new[k]: old[k] for k in messages}
    if previous.keys() - messages.keys():
        raise Conflict("Нельзя удалить учебные метки при обновлении.")

    branches = {key for key in old if key.startswith("refs/heads/") and key != MAIN}
    if name == "atlas":
        branches.discard(BASELINE)
        if BASELINE.removeprefix("refs/heads/") in drafts:
            raise Conflict("В ветке atlas/demo/baseline есть черновик.")
    if branches or drafts:
        # The editor requires byte-identical manifests on main and working branches.
        root = {"atlas": "examples/atlas/", "helpdesk": "atlas/"}.get(name, "")
        path = MAIN + ":" + root + "atlas.project.json"
        if git(origin, "rev-parse", "--verify", path) != git(fresh, "rev-parse", "--verify", path):
            raise Conflict("Меняется манифест. Сохранены текущие ветки и черновики.")

    # Copy only the bundled release. No fetch, checkout, index, remote or worktree.
    pack = _run(fresh, "pack-objects", "--stdout", "--revs", data=(new[MAIN] + "\n").encode())
    _run(origin, "unpack-objects", "-q", "--strict", data=pack)
    parent, mapping = old[MAIN], {}
    for ref, subject in messages.items():
        parent = git(origin, "commit-tree", target[ref], "-p", parent, "-m", subject)
        mapping[new[ref]] = parent
    updates = {k: [old.get(k), mapping[new[k]]] for k in messages}
    if name == "atlas":
        updates[BASELINE] = [old[BASELINE], mapping[new[V1]]]
    updates[INSTALLED] = [old.get(INSTALLED), parent]
    return updates, mapping


def apply_refs(origin, updates, *, undo=False):
    """Install or recover a journal entry, comparing all affected refs in one transaction."""
    if not updates:
        return
    refs = _refs(origin)
    commands = []
    for ref, pair in updates.items():
        if ref not in MANAGED or not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise Conflict("Неизвестная запись в журнале обновления Git.")
        old, new = pair
        if any(not isinstance(sha, str) or not SHA.fullmatch(sha) or sha == ZERO
               for sha in ([new] if old is None else [old, new])):
            raise Conflict("Некорректная версия в журнале обновления Git.")
        expected, target = (new, old) if undo else (old, new)
        actual = refs.get(ref)
        if undo and actual == target:
            # A crash may have occurred before the transaction or during recovery.
            commands.append(f"verify {ref} {actual or ZERO}")
        elif actual != expected:
            raise Conflict("Изменились ссылки Git. Посторонние изменения сохранены.")
        elif target is None:
            commands.append(f"delete {ref} {expected}")
        else:
            commands.append(f"update {ref} {target} {expected or ZERO}")
    _run(origin, "update-ref", "--no-deref", "--stdin", data=("\n".join(commands) + "\n").encode())
