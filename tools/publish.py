#!/usr/bin/env python3
"""Standalone Atlas CI publisher. Uses the Python standard library only."""
import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    # Never forward a pipeline credential or a model to a different endpoint.
    def redirect_request(self, *args, **kwargs):
        return None


def collect(paths):
    if not 1 <= len(paths) <= 128:
        raise ValueError("Укажите от 1 до 128 файлов Atlas")
    files = {}
    total = 0
    for name in paths:
        if (
            not name.endswith(".atlas")
            or name in files
            or not name.isprintable()
            or ":" in name
            or "\\" in name
            or any(not part or part.startswith(".") for part in name.split("/"))
        ):
            raise ValueError(f"Недопустимый или повторный путь {name!r}")
        path = Path(name)
        if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
            raise ValueError(f"Нужен обычный файл без символьных ссылок {name!r}")
        size = path.stat().st_size
        total += size
        if size > 1048576 or total > 4194304:
            raise ValueError("Превышен размер файла или модели")
        files[name] = path.read_bytes().decode("utf-8")
    return files


def publish(url, payload, token):
    parts = urlsplit(url)
    local = parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")
    if (
        not parts.hostname
        or parts.username is not None
        or parts.fragment
        or not (parts.scheme == "https" or local)
        or not parts.path.endswith("/api/publish")
    ):
        raise ValueError("Укажите HTTPS-адрес API публикации. HTTP допустим только локально.")
    req = Request(
        url,
        json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    with build_opener(NoRedirect()).open(req, timeout=180) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description="Отправить файлы одного слоя из корня репозитория в Atlas")
    parser.add_argument("--url", required=True, help="Адрес из раздела «Публикации»")
    parser.add_argument("--repository", required=True, help="ID репозитория в настройках слоя")
    parser.add_argument(
        "--branch",
        default=os.getenv("CI_COMMIT_BRANCH")
        or os.getenv("CI_COMMIT_REF_NAME")
        or os.getenv("GITHUB_REF_NAME"),
    )
    parser.add_argument("--commit", default=os.getenv("CI_COMMIT_SHA") or os.getenv("GITHUB_SHA"))
    parser.add_argument(
        "--sequence", type=int, default=os.getenv("CI_PIPELINE_ID") or os.getenv("GITHUB_RUN_NUMBER")
    )
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()
    if os.getenv("CI_COMMIT_TAG") or os.getenv("GITHUB_REF_TYPE") == "tag":
        parser.error("Публикация из тега запрещена. Запустите задание для ветки.")
    token = os.getenv("ATLAS_LAYER_TOKEN")
    if not token:
        parser.error("Передайте ключ в переменной окружения ATLAS_LAYER_TOKEN")
    if not (args.branch and args.commit and args.sequence):
        parser.error(
            "Укажите --branch, --commit и --sequence либо используйте переменные GitLab CI или GitHub Actions"
        )
    try:
        payload = {
            "repository": args.repository,
            "branch": args.branch,
            "commit": args.commit,
            "sequence": args.sequence,
            "files": collect(args.paths),
        }
        result = publish(args.url, payload, token)
        print("Atlas", result["layer"], result["status"], result["commit"])
    except HTTPError as exc:
        try:
            error = json.loads(exc.read(4096)).get("error", "")
        except (ValueError, AttributeError):
            error = "Проверьте адрес сервера и права пайплайна."
        parser.exit(1, f"Atlas HTTP {exc.code} · {error}\n")
    except (OSError, URLError, ValueError, KeyError) as exc:
        parser.exit(1, f"Atlas · {exc}\n")


if __name__ == "__main__":
    main()
