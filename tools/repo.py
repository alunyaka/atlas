"""Git для сервера Atlas. Администратор задаёт remote, каталог кэша, root и base.

Сервер сериализует операции с кэшем, проверяет права пользователя, доступность
снимка в выбранной ветке, манифест и корректность DSL до публикации.
"""

import hashlib
import os
import re
import signal
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile


MAX_FILE = 1024 * 1024
MAX_PROJECT = 4 * MAX_FILE
MAX_FILES = 128
MANIFEST = "atlas.project.json"
TRACKING = "refs/remotes/atlas/"
TAG_TRACKING = "refs/atlas-tags/"


class RepoError(Exception):
    """Сообщение для клиента без URL, секретов и диагностики внешнего процесса."""


class Conflict(RepoError):
    """Ветка изменилась или уже существует при создании."""


def _check_path(path):
    if (not isinstance(path, str) or len(path) > 1024 or not path.isprintable()
            or "\\" in path or ":" in path
            or any(part.lower() in {"", ".", "..", ".git"} for part in path.split("/"))):
        raise RepoError("Нужен относительный путь без специальных компонентов.")


def _check_sha(sha):
    if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise RepoError("Ожидается полный SHA коммита.")


def _protocol(remote):
    # URL приходит только из конфигурации сервера. Не пропускаем remote helpers,
    # пароли, параметры запроса, аргументы команд или произвольные схемы Git.
    if isinstance(remote, str) and remote.isprintable():
        if remote.startswith("/"):
            try:
                if (Path(remote) / "HEAD").is_file():
                    return "file"
            except OSError:
                raise RepoError("Проверьте путь к локальному репозиторию.") from None
        host = r"[A-Za-z0-9][A-Za-z0-9.-]*"
        user = r"(?:\w[\w.-]*@)?"
        path = r"[\w.~][\w./~-]*"
        if re.fullmatch(rf"https://{host}(?::[0-9]+)?/{path}", remote):
            return "https"
        if (re.fullmatch(rf"ssh://{user}{host}(?::[0-9]+)?/{path}", remote)
                or re.fullmatch(rf"{user}{host}:/?{path}", remote)):
            return "ssh"
    raise RepoError("Укажите URL HTTPS или SSH без секретов либо путь к локальному bare-репозиторию.")


def _validate_text(data):
    if len(data) > MAX_FILE:
        raise RepoError("Размер файла превышает 1 МиБ.")
    if re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", data):
        raise RepoError("Двоичные файлы не поддерживаются.")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise RepoError("Требуется текст в UTF-8.") from None


class Repo:
    def __init__(self, cache: Path, remote: str, root: str, base: str):
        self.cache = Path(cache).absolute()
        self.remote = remote
        self.protocol = _protocol(remote)
        self.root = "" if root in ("", ".") else root
        self.base = base
        if self.root != "":
            _check_path(self.root)
        if not isinstance(base, str) or not base.isprintable() or not base:
            raise RepoError("Не задана основная ветка.")
        # Не переиспользуем объекты старого подключения после смены remote.
        fingerprint = hashlib.sha256(remote.encode()).hexdigest()
        marker = self.cache / "atlas-remote"
        try:
            self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.cache.is_symlink():
                raise RepoError("Кэш не может быть символьной ссылкой.")
            if not any(self.cache.iterdir()):
                self._git("init", "--bare", "--template=", "--object-format=sha1", "-q")
                marker.write_text(fingerprint, encoding="ascii")
            elif (marker.read_bytes() != fingerprint.encode()
                  or self._git("rev-parse", "--is-bare-repository") != b"true\n"):
                raise RepoError("Для этого репозитория нужен отдельный кэш.")
        except OSError:
            raise RepoError("Не удалось открыть кэш Git.") from None
        self._git("check-ref-format", f"refs/heads/{base}")

    def _run(self, *args, data=b"", env=None, limit=16 * MAX_FILE):
        # Не наследуем GIT_DIR, GIT_CONFIG_*, GIT_TRACE, переменные авторства и др.
        child = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "XDG_CONFIG_HOME",
                                           "SSH_AUTH_SOCK") if k in os.environ}
        child.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL=self.protocol,
                     GIT_ASKPASS="/bin/false",
                     GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes",
                     GIT_NO_REPLACE_OBJECTS="1")
        child.update(env or {})
        cmd = ["git", "--literal-pathspecs", "-c", "core.hooksPath=/dev/null",
               "-c", "core.fsmonitor=false", "-c", "fetch.fsckObjects=true",
               "-c", "http.followRedirects=false", "-c", "http.sslVerify=true", *args]
        try:
            # В памяти держим не более limit байт вывода. stderr может содержать URL.
            with TemporaryFile() as output, subprocess.Popen(
                cmd, cwd=self.cache, env=child, start_new_session=True, stdin=subprocess.PIPE,
                stdout=output, stderr=subprocess.DEVNULL,
            ) as process:
                try:
                    process.communicate(data, timeout=60)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    raise RepoError("Истекло время операции Git. Обновите состояние ветки.") from None
                if output.tell() > limit:
                    raise RepoError("Слишком большой объём данных Git.")
                output.seek(0)
                return process.returncode, output.read(limit)
        except (OSError, ValueError):
            raise RepoError("Не удалось выполнить Git.") from None

    def _git(self, *args, **kwargs):
        status, output = self._run(*args, **kwargs)
        if status:
            raise RepoError(f"Git {args[0]} завершился ошибкой. Проверьте репозиторий и доступ.")
        return output

    def refresh(self):
        # Для локального транспорта Git запускает отдельный сервер без клиентского -c.
        local = ["--upload-pack=git -c core.hooksPath=/dev/null upload-pack"]
        self._git("fetch", "--atomic", "--prune", "--no-tags", "--no-write-fetch-head",
                  "--no-auto-gc", "--no-recurse-submodules",
                  *(local if self.protocol == "file" else []), "--", self.remote,
                  f"+refs/heads/*:{TRACKING}*", f"+refs/tags/*:{TAG_TRACKING}*")

    def branches(self) -> dict[str, str]:
        output = self._git("for-each-ref", "--format=%(refname:strip=3) %(objectname)", TRACKING)
        result = {}
        for line in output.splitlines():
            name, sha = line.split(b" ")
            try:
                result[name.decode()] = sha.decode("ascii")
            except UnicodeDecodeError:
                continue
        return result

    def _head(self, branch):
        if not isinstance(branch, str) or not (sha := self.branches().get(branch)):
            raise RepoError("Ветка не найдена.")
        return sha

    def tags(self, branch):
        """Only names and commit IDs reachable from the selected branch, never arbitrary refs."""
        output = self._git("for-each-ref", "--merged=" + self._head(branch),
                           "--sort=-creatordate", "--count=100",
                           "--format=%(refname:strip=2) %(objectname) %(objecttype) %(*objectname) %(*objecttype)",
                           TAG_TRACKING)
        tags = []
        for line in output.splitlines():
            name, sha, kind, peeled, target = line.split(b" ")
            if kind == b"tag":
                sha, kind = peeled, target
            if kind == b"commit":
                tags.append({"name": name.decode("utf-8", "replace"), "sha": sha.decode("ascii")})
        return tags

    def history(self, branch: str, limit=30) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise RepoError("Допустимо от 1 до 100 коммитов.")
        output = self._git("log", "-z", "--no-show-signature", f"--max-count={limit}",
                           "--format=%H%x00%an%x00%s%x00%at", self._head(branch), "--")
        fields = output.decode("utf-8", "replace").split("\x00")[:-1]
        entries = []
        try:
            for i in range(0, len(fields), 4):
                sha, author, subject, timestamp = fields[i:i + 4]
                date = datetime.fromtimestamp(int(timestamp), timezone.utc).isoformat()
                entries.append(dict(sha=sha, author=author[:256], subject=subject[:1024], date=date))
        except (OSError, ValueError, OverflowError):
            raise RepoError("Неверные данные коммита.") from None
        return entries

    def is_ancestor(self, sha: str, branch: str) -> bool:
        _check_sha(sha)
        head = self._head(branch)
        code, kind = self._run("cat-file", "-t", sha)
        if code or kind != b"commit\n":
            return False
        code, _ = self._run("merge-base", "--is-ancestor", sha, head)
        if code not in (0, 1):
            raise RepoError("Не удалось проверить историю ветки.")
        return code == 0

    def _check_commit(self, sha):
        _check_sha(sha)
        if self._git("cat-file", "-t", sha) != b"commit\n":
            raise RepoError("Ожидается SHA коммита.")

    def _tree(self, sha, path, *, recursive):
        self._check_commit(sha)
        output = self._git("ls-tree", "-rzl" if recursive else "-zl", "--full-tree",
                           sha, "--", *([path] if path else []))
        for entry in output.split(b"\0")[:-1]:
            header, raw_name = entry.split(b"\t", 1)
            mode, kind, oid, size = header.split()
            if mode not in (b"100644", b"100755") or kind != b"blob":
                raise RepoError("Допустимы только обычные файлы без ссылок и подмодулей.")
            try:
                name = raw_name.decode()
            except UnicodeDecodeError:
                raise RepoError("Пути файлов должны быть в UTF-8.") from None
            yield name, (mode, oid, int(size))

    def selected(self, sha, names):
        """Read a fixed set of model paths without scanning unrelated directories."""
        result = {}
        for path in names:
            _check_path(path)
            if not path.endswith(".atlas"):
                raise RepoError("Разрешены только файлы .atlas")
            row = next(self._tree(sha, path, recursive=False), None)
            if not row or row[0] != path:
                raise RepoError(f"Файл {path} не найден")
            result[path] = row[1]
        return result

    def _model(self, sha):
        prefix = self.root + "/" if self.root else ""
        files = {}
        total = 0
        for path, entry in self._tree(sha, self.root, recursive=True):
            if not path.startswith(prefix):
                raise RepoError("Неверный корень проекта.")
            name = path[len(prefix):]
            if name == MANIFEST or name.endswith(".atlas"):
                _check_path(name)
                size = entry[2]
                total += size
                if size > MAX_FILE or total > MAX_PROJECT or len(files) >= MAX_FILES + 1:
                    raise RepoError("Проект превышает ограничения размера Atlas.")
                files[name] = entry
        if MANIFEST not in files or len(files) < 2:
            raise RepoError("Нужны atlas.project.json и файлы *.atlas.")
        return files

    def _read(self, entry):
        _, oid, size = entry
        if size > MAX_FILE:
            raise RepoError("Размер файла превышает 1 МиБ.")
        return _validate_text(self._git("cat-file", "blob", oid.decode(), limit=MAX_FILE))

    def files(self, sha: str) -> dict[str, str]:
        return {name: self._read(entry) for name, entry in self._model(sha).items()}

    def source(self, sha: str, path: str) -> str:
        _check_path(path)
        if any(part.startswith(".") for part in path.split("/")):
            raise RepoError("Скрытые файлы не поддерживаются.")
        for name, entry in self._tree(sha, path, recursive=False):
            if name == path:
                return self._read(entry)
        raise RepoError("Исходный файл не найден.")

    def regular_sources(self, sha, paths):
        """Check model declarations against the pinned tree without reading file contents."""
        _check_sha(sha)
        names = sorted(set(paths))
        found = {}
        for offset in range(0, len(names), 64):
            batch = names[offset:offset+64]
            for name in batch:
                _check_path(name)
            output = self._git("ls-tree", "-zl", "--full-tree", sha, "--", *batch)
            for entry in output.split(b"\0")[:-1]:
                header, raw = entry.split(b"\t", 1)
                mode, kind, oid, size = header.split()
                if mode in (b"100644", b"100755") and kind == b"blob" and int(size) <= MAX_FILE:
                    found[raw.decode("utf-8")] = oid
        return found

    def _writable(self, branch):
        if (not isinstance(branch, str) or branch == self.base or len(branch) > 200
                or not re.fullmatch(r"atlas/[\w./-]+", branch)):
            raise RepoError("Изменения разрешены только в рабочих ветках atlas/*.")
        self._git("check-ref-format", f"refs/heads/{branch}")

    def _push(self, branch, expected, sha):
        # Пустое expected требует отсутствия ветки. Для обновления sha всегда
        # прямой потомок expected. Lease также защищает от удаления и отката.
        ref = f"refs/heads/{branch}"
        local = ["--receive-pack=git -c core.hooksPath=/dev/null receive-pack"]
        status, output = self._run("push", "--porcelain", "--no-verify", "--no-follow-tags",
                                   "--no-recurse-submodules", f"--force-with-lease={ref}:{expected}",
                                   *(local if self.protocol == "file" else []), "--",
                                   self.remote, f"{sha}:{ref}")
        # При создании уже существующей ветки на том же SHA Git возвращает 0 и «=».
        flags = [line[:1] for line in output.splitlines() if line[1:2] == b"\t"]
        if flags in ([b"!"], [b"="]):
            raise Conflict("Ветка уже существует, изменилась или отклонила запись. Обновите её.")
        if status or flags != [b" " if expected else b"*"]:
            raise RepoError("Не удалось подтвердить публикацию. Обновите состояние ветки.")
        self._git("update-ref", TRACKING + branch, sha)

    def create(self, branch: str, sha: str):
        self._writable(branch)
        self._check_commit(sha)
        self._push(branch, "", sha)

    def commit(self, branch: str, expected: str, changes: dict[str, str], message: str,
               author: str, email: str, *, selected=None, create=False) -> str:
        self._writable(branch)
        _check_sha(expected)
        heads = self.branches()
        current = heads.get(self.base if create else branch)
        if current != expected or (create and branch in heads):
            raise Conflict("Вершина ветки изменилась. Обновите её.")
        if (not isinstance(message, str) or not message.strip() or len(message) > 4096
                or "\0" in message or any(not isinstance(s, str) or not s.strip()
                or len(s) > 256 or not s.isprintable() or "<" in s or ">" in s
                for s in (author, email))):
            raise RepoError("Проверьте автора и сообщение коммита.")
        if not isinstance(changes, dict) or not changes or len(changes) > MAX_FILES:
            raise RepoError("Укажите изменённые файлы модели.")
        files = self._model(expected) if selected is None else self.selected(expected, selected)
        total = sum(entry[2] for name, entry in files.items() if name not in changes)
        encoded = {}
        try:
            body = message.strip().encode() + b"\n"
            for name, text in changes.items():
                _check_path(name)
                if name not in files or not name.endswith(".atlas") or not isinstance(text, str):
                    raise RepoError("Можно менять только существующие файлы *.atlas.")
                data = text.encode()
                _validate_text(data)
                total += len(data)
                if total > MAX_PROJECT:
                    raise RepoError("Проект превышает ограничения размера Atlas.")
                encoded[name] = data
        except UnicodeEncodeError:
            raise RepoError("Требуется текст в UTF-8.") from None
        updates = []
        for name, data in encoded.items():
            mode, previous, _ = files[name]
            oid = self._git("hash-object", "-w", "--no-filters", "--stdin", data=data).strip()
            if previous != oid:
                path = f"{self.root}/{name}" if self.root else name
                updates.append(mode + b" " + oid + b"\t" + path.encode() + b"\0")
        if not updates:
            raise RepoError("Нет изменений для коммита.")
        try:
            with TemporaryDirectory(dir=self.cache) as directory:
                env = {"GIT_INDEX_FILE": str(Path(directory) / "index")}
                self._git("read-tree", expected, env=env)
                self._git("update-index", "-z", "--index-info", data=b"".join(updates), env=env)
                tree = self._git("write-tree", env=env).strip().decode()
        except OSError:
            raise RepoError("Не удалось создать временный индекс Git.") from None
        identity = {"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": email,
                    "GIT_COMMITTER_NAME": "Atlas", "GIT_COMMITTER_EMAIL": "atlas@localhost"}
        sha = self._git("commit-tree", tree, "-p", expected, data=body, env=identity).strip().decode()
        self._push(branch, "" if create else expected, sha)
        return sha
