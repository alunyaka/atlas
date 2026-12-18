"""Receive complete, immutable Atlas layers from CI without checking out their repositories."""

import hmac
import json
import re
import secrets
import time

from .admin import digest
from .atlas import valid_layer
from .repo import MANIFEST, MAX_FILE, MAX_PROJECT, RepoError
from .service import Problem, parse_files, require


def is_api(part):
    return part.get("source") == "api"


def status(db, part):
    channel = part["channel"]
    row = db.execute(
        "SELECT sha,created,sequence FROM publications WHERE channel=? ORDER BY sequence DESC LIMIT 1",
        (channel,),
    ).fetchone()
    key = db.execute("SELECT 1 FROM layer_keys WHERE channel=?", (channel,)).fetchone()
    return {"hasKey": bool(key), **(dict(row) if row else {})}


def issue(state, body, actor):
    """Only administrators can change keys. Never return an existing key."""
    project, layer = body.get("project"), body.get("layer")
    require(isinstance(project, str) and valid_layer(layer), "Проверьте проект и слой", 422)
    action = body.get("action")
    require(action in ("issue", "rotate", "revoke"), "Выберите действие с ключом", 422)
    with state.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT spec,version FROM layouts WHERE project=?", (project,)).fetchone()
        require(row and row["version"] == body.get("version"), "Обновите настройки проекта", 409)
        part = json.loads(row["spec"])["layers"].get(layer)
        require(part, "Слой не найден", 422)
        require(is_api(part), "Слой подключён через Git", 422)
        exists = status(db, part)["hasKey"]
        require(exists == (action != "issue"), "Статус ключа изменился. Обновите страницу.", 409)
        if action == "revoke":
            db.execute("DELETE FROM layer_keys WHERE project=? AND layer=?", (project, layer))
            result = {"revoked": True}
        else:
            token = secrets.token_urlsafe(36)
            db.execute(
                "INSERT OR REPLACE INTO layer_keys VALUES(?,?,?,?)",
                (project, layer, part["channel"], digest(token)),
            )
            result = {"token": token}
    state.audit(actor, f"key:{layer}:{action}", project)
    return result


def authorize(db, project, layer, header):
    row = db.execute(
        "SELECT channel, token FROM layer_keys WHERE project=? AND layer=?", (project, layer)
    ).fetchone()
    require(
        row
        and header.startswith("Bearer ")
        and len(header) < 256
        and hmac.compare_digest(row["token"], digest(header[7:])),
        "Нет доступа к публикации слоя",
        401,
    )
    return row["channel"]


def inspect(stack, heads, incoming=None):
    """Validate visible declarations even while waiting for the first upload."""
    try:
        files = stack.read_layers(heads, incoming)
    except RepoError as exc:
        raise Problem(422, str(exc)) from None
    if not files:
        return None
    assignments = {p: stack.locations[p][2] for p in files}
    model, _ = parse_files(files, unassigned=True, assignments=assignments)
    if not stack.missing(heads):
        product = stack.spec.get("product") or model["product"]["id"]
        files[MANIFEST] = stack.manifest(product)
        # Match the exact checks including the size limit used when reading a snapshot.
        parse_files(files)
    return model


def check_payload(part, body):
    require(
        set(body) == {"repository", "branch", "commit", "sequence", "files"},
        "Нужны repository, branch, commit, sequence и files",
        422,
    )
    require(
        body["branch"] == part["base"] and body["repository"] == part["repository"],
        "Ветка или репозиторий не совпадают с настройками слоя",
        422,
    )
    sha, seq, files = body["commit"], body["sequence"], body["files"]
    require(
        isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha),
        "Нужен полный SHA коммита",
        422,
    )
    require(type(seq) is int and 0 < seq < 2**63, "Нужен положительный целый номер публикации", 422)
    require(
        isinstance(files, dict) and set(files) == set(part["paths"]),
        "Отправьте все и только те файлы .atlas, которые перечислены в настройках слоя",
        422,
    )
    total = 0
    for value in files.values():
        require(isinstance(value, str) and "\0" not in value, "Ожидается текст UTF-8", 422)
        size = len(value.encode())
        total += size
        require(size <= MAX_FILE and total <= MAX_PROJECT, "Превышен размер файла или модели", 413)
    return sha, seq, files


def publish(service, layer, header, body):
    """Serialize with edits and key rotation. Reject an invalid candidate before moving the head."""
    stack = service.repo
    with service.lock:
        require(not service.invalid, "Настройки изменились. Повторите публикацию.", 409)
        with service.state.db() as db:
            channel = authorize(db, service.id, layer, header)
            part = service.spec["layers"][layer]
            require(channel == part.get("channel"), "Настройки слоя изменились", 409)
            sha, seq, files = check_payload(part, body)
            current = status(db, part)
            existing = db.execute(
                "SELECT files FROM publications WHERE channel=? AND sha=?", (channel, sha)
            ).fetchone()
            if existing:
                require(
                    json.loads(existing["files"]) == files,
                    "Для этого коммита уже принят другой набор файлов",
                    409,
                )
                require(current["sha"] == sha, "Эта версия уже заменена более новой", 409)
                if seq > current["sequence"]:
                    db.execute(
                        "UPDATE publications SET sequence=? WHERE channel=? AND sha=?", (seq, channel, sha)
                    )
                return {"status": "unchanged", "commit": sha, "layer": layer}
            require(seq > current.get("sequence", 0), "Устаревший номер публикации", 409)

        stack.refresh()
        heads = stack.main_heads() | {stack.keys[layer]: sha}
        try:
            model = inspect(stack, heads, {stack.keys[layer]: files})
        except Problem as exc:
            # One pipeline must not receive source paths or diagnostics from other layers.
            for path in part["paths"]:
                prefix = f"api.{layer}/" + path + ":"
                if str(exc).startswith(prefix):
                    raise Problem(422, path + ":" + str(exc)[len(prefix) :]) from None
            raise Problem(
                422, "Не удалось собрать модель. Проверьте согласованность слоёв в Atlas."
            ) from None
        pending = stack.missing(heads)
        product = model["product"]["id"] if model["product"] else None
        if product and service.spec.get("product") and product != service.spec["product"]:
            raise Problem(
                422,
                "Изменился идентификатор продукта",
            )
        with service.state.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO publications VALUES(?,?,?,?,?)",
                (channel, sha, seq, int(time.time()), json.dumps(files, ensure_ascii=False)),
            )
            if product and not service.spec.get("product"):
                db.execute(
                    "UPDATE layouts SET spec=? WHERE project=?",
                    (json.dumps(service.spec | {"product": product}, ensure_ascii=False), service.id),
                )
            stack.record(db, stack.base, heads)
            db.execute(
                "INSERT INTO audit VALUES(NULL,?,?,?,?,?,?)",
                (int(time.time()), "CI", "publish:" + layer, service.id, part["base"], sha),
            )
        if product:
            service.spec["product"] = product
        stack.published[stack.keys[layer]] = sha
        service.updated = time.monotonic()
        return {
            "status": "waiting" if pending else "published",
            "layer": layer,
            "commit": sha,
            "revision": None if pending else stack.ref(heads),
        }
