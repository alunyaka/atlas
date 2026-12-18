"""Upgrade Atlas headers without reformatting declarations or running project code."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import tempfile

if __package__:
    from .atlas import AtlasError, equal_value, load
else:  # python AtlasKit/tools/agent.py
    from atlas import AtlasError, equal_value, load


# Locate only the version token, including when a comment separates it from "atlas".
# The parser validates the complete source before this expression is used.
_SPACE = r"(?:\s|#[^\r\n]*)*"
_HEADER = re.compile(_SPACE + "atlas" + _SPACE + r'("(?:[^"\\]|\\.)*")')


@dataclass(frozen=True)
class _File:
    data: bytes
    mode: int
    identity: tuple


def _read(path):
    if any(p.is_symlink() for p in path.parents):
        raise ValueError(f"{path}: символьные ссылки на каталоги проекта запрещены")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{path}: нужен обычный файл без символьных ссылок")
    return _File(path.read_bytes(), stat.S_IMODE(info.st_mode),
                 (info.st_dev, info.st_ino, info.st_mtime_ns))


def _snapshot(path):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f"{path}: символьные ссылки на проект запрещены")
    if not path.is_dir():
        return {path: _read(path)}
    pending = [path]
    files = {}
    while pending:
        for item in pending.pop().iterdir():
            if item.is_symlink():
                raise ValueError(f"{item}: символьные ссылки в проекте запрещены")
            if item.is_dir():
                pending.append(item)
            elif item.name.endswith(".atlas") or item == path / "atlas.project.json":
                files[item] = _read(item)
    return dict(sorted(files.items()))


def _plan(path, root, files):
    # Parse the exact same snapshot twice. No links to the working tree, no
    # partially migrated model and no writes in the project during a preview.
    changes = {}
    with tempfile.TemporaryDirectory(prefix="atlas-migrate-") as folder:
        scratch = Path(folder)
        model = scratch if path == root else scratch / path.name
        for file, old in files.items():
            copy = scratch / file.relative_to(root)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(old.data)
        try:
            before = load(model)
            for file, old in files.items():
                if file == root / "atlas.project.json" and path == root:
                    continue
                text = old.data.decode("utf-8")
                header = _HEADER.match(text)
                version = json.loads(header[1]) if header else None
                if version not in ("0.1", "1.0"):
                    raise ValueError(f"{file}: неизвестная версия Atlas")
                if version == "0.1":
                    start, end = header.span(1)
                    data = (text[:start] + '"1.0"' + text[end:]).encode("utf-8")
                    (scratch / file.relative_to(root)).write_bytes(data)
                    changes[file] = data
            if changes and not equal_value(load(model), before):
                raise ValueError("Переход на Atlas 1.0 меняет модель. Файлы оставлены без изменений.")
        except AtlasError as error:
            raise AtlasError(str(error).replace(str(scratch), str(root))) from None
    return changes


def _stage(file, data, mode, temporary):
    with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".atlas-migrate-", delete=False) as stream:
        path = Path(stream.name)
        temporary.add(path)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(mode)
    return path


def _apply(path, files, changes):
    # Prepare both sides on the same filesystem before the first atomic rename.
    temporary = set()
    backup, staged = {}, {}
    installed = []
    expected = files.copy()
    try:
        for file, data in changes.items():
            old = files[file]
            if _read(file) != old:
                raise ValueError(f"{file}: файл изменился во время подготовки миграции")
            if not old.mode & 0o222 or not os.access(file, os.W_OK):
                raise PermissionError(f"{file}: нет прав на изменение")
            backup[file] = _stage(file, old.data, old.mode, temporary)
            staged[file] = _stage(file, data, old.mode, temporary)
            expected[file] = _read(staged[file])
        if _snapshot(path) != files:
            raise ValueError("Во время подготовки миграции проект изменился. Повторите проверку.")
        for file, replacement in staged.items():
            if _read(file) != files[file]:
                raise ValueError(f"{file}: файл изменился во время миграции")
            os.replace(replacement, file)
            installed.append(file)
        if _snapshot(path) != expected:
            raise ValueError("Во время миграции проект изменился. Повторите проверку.")
    except BaseException as error:
        # Never overwrite a concurrent edit while recovering. Keep a readable
        # backup for manual recovery if the filesystem refuses a rollback.
        manual = []
        for file in reversed(installed):
            try:
                if _read(file) != expected[file]:
                    raise ValueError("Файл изменён другим процессом")
                os.replace(backup[file], file)
            except (OSError, ValueError):
                temporary.discard(backup[file])
                manual.append(f"{file} ← {backup[file]}")
        if manual:
            raise OSError("Проверьте сохранённые резервные копии: " + ", ".join(manual)) from error
        raise
    finally:
        for item in temporary:
            item.unlink(missing_ok=True)


def migrate(path, target=None, *, check=False, dry_run=False, render=None):
    """Validate and preview by flag, write only for an explicit --to 1.0."""
    if check and dry_run:
        raise ValueError("Выберите только один режим: --check или --dry-run")
    if target not in (None, "1.0") or (target is None and not (check or dry_run)):
        raise ValueError("Укажите --check, --dry-run или --to 1.0")
    path = Path(path)
    root = path if path.is_dir() else path.parent
    files = _snapshot(path)
    changes = _plan(path, root, files)
    rows = [{"kind": "migration", "id": file.relative_to(root).as_posix(),
             "before": "0.1", "after": "1.0"} for file in changes]
    # Reject an impossible output budget before writing any project files.
    result = render(rows) if render else rows
    if changes and not (check or dry_run):
        _apply(path, files, changes)
    return result
