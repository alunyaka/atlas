"""Check the two documented private Compose setups without building or starting Atlas."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys


SETTINGS = ".atlas-build/build.env"
VARIABLES = {"COMPOSE_FILE", "COMPOSE_PATH_SEPARATOR", "ATLAS_PYTHON_IMAGE"}
SECRETS = {
    "apt_sources": "debian.sources",
    "apt_auth": "apt.auth.conf",
    "pip_index": "pip-index",
    "pip_netrc": "pip.netrc",
    "proxy_ca": "ca.pem",
}


class BuildError(Exception):
    """Only fixed, operator-facing diagnostics may be printed."""


def _run(root, command, error):
    # Neither Compose diagnostics nor unexpected filenames are safe to echo.
    # In particular, never inspect the index of a different checkout.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
    try:
        result = subprocess.run(
            command, cwd=root, env=env, timeout=20, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise BuildError(error) from None
    if result.returncode:
        raise BuildError(error)
    return result.stdout


def _local_files(root):
    folder = root / ".atlas-build"
    paths = [SETTINGS, *(".atlas-build/" + name for name in SECRETS.values())]
    if folder.is_symlink() or any((root / p).is_symlink() or not (root / p).is_file() for p in paths):
        raise BuildError("Проверьте наличие шести обычных файлов в .atlas-build без символьных ссылок.")
    tracked = _run(root, ["git", "ls-files", "-z", "--", ".atlas-build"],
                   "Запустите проверку из корня клона Atlas с установленным Git.")
    if tracked:
        raise BuildError("Git отслеживает файлы в .atlas-build. Исключите их из индекса до сборки.")
    error = "Проверьте, что Git игнорирует все файлы шаблона .atlas-build."
    ignored = _run(root, ["git", "check-ignore", "--", *paths], error)
    if set(ignored.splitlines()) != {p.encode() for p in paths}:
        raise BuildError(error)


def _settings(root):
    # Accept only the literal, three-variable template. Validate COMPOSE_FILE
    # before Compose can follow a different file or expand environment values.
    if VARIABLES.intersection(os.environ):
        raise BuildError("Уберите COMPOSE_FILE, COMPOSE_PATH_SEPARATOR и ATLAS_PYTHON_IMAGE из окружения.")
    error = "Проверьте три строки build.env по шаблону в deploy/internal.example."
    try:
        text = (root / SETTINGS).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise BuildError(error) from None
    values = {}
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"""([A-Z_]+)=([^\s"'#$\\]+)""", line)
        if not match or match[1] in values:
            raise BuildError(error)
        values[match[1]] = match[2]
    if values.keys() != VARIABLES or values["COMPOSE_PATH_SEPARATOR"] != ",":
        raise BuildError(error)
    base, _, overlay = values["COMPOSE_FILE"].partition(",")
    if base not in ("compose.demo.yaml", "compose.yaml") or overlay != "compose.internal.yaml":
        raise BuildError("Проверка поддерживает только штатные пары Compose для демо или сервера.")
    for name in (base, overlay):
        if (root / name).is_symlink() or not (root / name).is_file():
            raise BuildError("Проверьте наличие штатных файлов Compose в корне Atlas.")
    return base, values["ATLAS_PYTHON_IMAGE"]


def _config(root, *options):
    error = "Не удалось прочитать конфигурацию. Проверьте Docker Compose v2, файлы Compose и build.env."
    output = _run(root, ["docker", "compose", "--env-file", SETTINGS, *options, "config", "--format", "json"], error)
    try:
        data = json.loads(output)
        if set(data["services"]) != {"atlas"} or not data["volumes"]:
            raise BuildError("Проверьте состав сервисов и томов Compose.")
        if not isinstance(data["services"]["atlas"]["build"], dict):
            raise BuildError(error)
    except (KeyError, TypeError, ValueError, RecursionError):
        raise BuildError(error) from None
    return data


def _secrets(root, declarations, mounts):
    error = "Проверьте пять секретов сборки и пути к ним в compose.internal.yaml."
    if not isinstance(declarations, dict) or declarations.keys() != SECRETS.keys():
        raise BuildError(error)
    if not isinstance(mounts, list) or len(mounts) != len(SECRETS):
        raise BuildError(error)
    for name, file in SECRETS.items():
        declaration = declarations[name]
        if not isinstance(declaration, dict) or not isinstance(declaration.get("file"), str):
            raise BuildError(error)
        if root / declaration["file"] != root / ".atlas-build" / file:
            raise BuildError(error)
        # Accept both Compose representations. A redirect via 'target' could
        # mount a valid file as the wrong credential.
        if name not in mounts and {"source": name} not in mounts and {"source": name, "target": name} not in mounts:
            raise BuildError(error)


def inspect_build(root):
    """Return the selected base filename after checking Git and effective Compose settings."""
    root = Path(root).resolve()
    _local_files(root)
    base, image = _settings(root)
    public = _config(root, "-f", base)
    private = _config(root)
    service = private["services"]["atlas"]
    build = service["build"]
    if service.pop("pull_policy", None) != "never" or build.pop("args", None) != {
        "ATLAS_BUILD_MODE": "internal", "ATLAS_PYTHON_IMAGE": image,
    }:
        raise BuildError("Проверьте внутренний режим сборки, базовый образ и запрет скачивания образа Atlas.")
    _secrets(root, private.pop("secrets", None), build.pop("secrets", None))
    # After removing exactly the allowed differences, everything else must match.
    if "secrets" in service or private != public:
        raise BuildError("Внутренние настройки изменили сервис, тома или другие параметры Compose.")
    return base


def main():
    try:
        base = inspect_build(Path.cwd())
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError:
        print("Проверьте доступ к каталогу Atlas и локальным файлам сборки.", file=sys.stderr)
        return 1
    print("Проверка пройдена ·", base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
