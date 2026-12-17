# Дополнительная интеграция с pytest и CI

Для обычной привязки к существующему тесту достаточно [маркера в .atlas](markers.md). Дальнейшие шаги нужны только для импорта результатов прогона.

[Пилот поддержки](../examples/helpdesk/README.md) · [Плагин](../tools/pytest_atlas.py) · [Проверки интеграции](../tests/test_results.py)

`covers` хранит план проверок. Во время запуска плагин сопоставляет действия приложения со сценарием, регистрирует отдельные успешные проверки и учитывает результат всех фаз pytest. Импортёр Atlas проверяет отчёт по версии модели в указанном коммите. Смена коммита требует нового запуска для этой версии.

## Отчёт для пробной установки Docker Compose

После [локальной установки](deploy.md#пробная-установка-с-docker-compose) выполните блок из корня Atlas в оболочке Bash на хосте. Понадобятся Git, Python 3.11+ с venv и curl. Берём Git bundle из учебного репозитория контейнера, чтобы получить ровно тот SHA, который открыт в браузере. Тесты выполняются снаружи контейнера. Используйте этот блок только на пробной установке. Он заменяет и отзывает токен демонстрационного проекта. Отключите трассировку команд в оболочке.

```sh
(
set -eu
umask 077
export ATLAS_ROOT="$PWD"
trial="$(mktemp -d)"
docker compose -f compose.demo.yaml exec -T atlas git --git-dir=/data/samples/helpdesk.git bundle create - main > "$trial/demo.bundle"
git clone -q -b main "$trial/demo.bundle" "$trial/support"
(
  cd "$trial/support"
  python "$ATLAS_ROOT/tools/atlas.py" atlas --check-links .
  python -m venv .venv
  . .venv/bin/activate
  python -m pip install -r requirements-dev.txt
  PYTHONPATH="$ATLAS_ROOT" python -m pytest -q -p tools.pytest_atlas --atlas-report artifacts/latest.json --atlas-environment local
)
TOKEN="$(docker compose -f compose.demo.yaml exec -T atlas python -m tools.admin ci-token helpdesk)"
printf 'Authorization: Bearer %s\n' "$TOKEN" | curl -fsS --header @- --header "Content-Type: application/json" --data-binary @"$trial/support/artifacts/latest.json" "http://127.0.0.1:3001/api/run?project=helpdesk&branch=main"
unset TOKEN
docker compose -f compose.demo.yaml exec -T atlas python -m tools.admin ci-token helpdesk --revoke
)
```

Сервер вернёт поле `revision`. На карте поддержки в «Сводке и рисках» после обновления будут видны шесть успешных тестов и 14 проверок с привязками. На другой ветке с новым SHA результатов ещё нет. Обновить отчёт можно тем же способом, указав её имя вместо `main` при экспорте, клонировании и отправке. При ошибке после получения токена отзовите его последней командой вручную.

## Отдельный проект для проверки

Ниже — локальный пример для POSIX, Python 3.11+, pytest 8.4.2 и Git с поддержкой `init -b`. Начните в корне Atlas. Если уже есть отдельный репозиторий с содержимым [examples/helpdesk](../examples/helpdesk), используйте его рабочую копию и URL вместо создания временных каталогов.

```sh
export ATLAS_ROOT="$PWD"
PILOT_DIR="$(mktemp -d)"
mkdir "$PILOT_DIR/helpdesk"
cd examples/helpdesk
cp -R .gitignore AGENTS.md README.md pytest.ini requirements-dev.txt atlas helpdesk tests "$PILOT_DIR/helpdesk/"
cd "$PILOT_DIR/helpdesk"
git init -b main
git add .
git -c user.name="Helpdesk demo" -c user.email=demo@example.invalid commit -m "Внутренняя поддержка"
git clone --bare . "$PILOT_DIR/helpdesk.git"
git remote add origin "$PILOT_DIR/helpdesk.git"
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Запустите проверку модели и тесты из корня репозитория поддержки. Если pytest этой версии уже доступен, можно использовать имеющееся окружение.

```sh
python "$ATLAS_ROOT/tools/atlas.py" atlas --check-links .
PYTHONPATH="$ATLAS_ROOT" python -m pytest -p tools.pytest_atlas \
  --atlas-model atlas --atlas-report artifacts/helpdesk.json --atlas-environment local
```

Ожидаются шесть успешных тестов и файл `artifacts/helpdesk.json` с полным SHA коммита поддержки. Для локальной отладки с несохранёнными в Git правками исключите параметр `--atlas-report`. Маршруты и проверки по-прежнему сверяются.

## Как инструментировать свой тест

При использовании маркера плагин сопоставляет часть до диапазона с идентификатором pytest. В старом формате можно задать `runner "pytest"` и точный `target` без номеров строк. Укажите `covers` своего теста. Список доступных идентификаторов выводит `python -m pytest -p tools.pytest_atlas --collect-only -q`. Для параметризованного теста используйте полный идентификатор с `[вариантом]`. Один идентификатор соответствует одной привязке.

Пример ниже показывает обработку заявки без описания в пилоте. В рабочем [наборе тестов](../examples/helpdesk/tests/test_flow.py) повторяющееся чтение журнала вынесено в функцию `trace`.

```python
from helpdesk.case import Notice
from helpdesk.intake import submit


def test_missing_description(atlas):
    case = submit("Анна", "  ")
    ids = []
    for action in case.history:
        via = ids[action.cause] if action.cause is not None else None
        ids.append(atlas.step(action.name, via=via))

    atlas.check("unassigned", case.status == "returned" and case.team is None)
    atlas.check("prompt", case.outbox == [Notice("Анна", "Опишите проблему")])
```

- `atlas.step("экземпляр.переход", via=...)` отмечает очередное наблюдаемое действие и возвращает ID шага. Для внешнего ввода `via` отсутствует или равен `None`. Для внутреннего события нужен ID конкретного предыдущего шага, который его породил. Ошибка последовательности, лишнее действие или неверная причина прерывают тест. В отчёте остаётся совпавшее начало маршрута.
- `atlas.check("id_ожидания", условие)` принимает только результат `True`, фиксирует проверку один раз и допускает лишь ID из `covers` этого теста. Неверное условие прерывает тест. Ранее успешные проверки остаются в отчёте.
- Приложение или тестовый адаптер должны наблюдать действия независимо от модели. Плагин не распознаёт переходы автоматически, не исполняет текст `when` и не может проверить честность переданных ему значений. Изменения условий и смысла проверок требуют ревью.
- Если тест покрывает часть ожиданий сценария, его успех подтверждает лишь эти ожидания. Для подтверждения всей истории нужны полный маршрут и все её проверки в одной попытке.

## Как читать отчёт

Например, при запуске одного теста `tests/test_flow.py::test_missing_description` форма отчёта будет следующей. SHA и время здесь иллюстративные.

```json
{
  "revision": "1234567890123456789012345678901234567890",
  "environment": "local",
  "created": "2026-03-20T12:00:00+00:00",
  "results": [
    {
      "test": "missing_description",
      "status": "passed",
      "steps": ["declined", "prompted"],
      "checks": ["unassigned", "prompt"]
    }
  ]
}
```

| Статус | Что произошло |
|---|---|
| `passed` | Все фазы pytest успешны, совпали порядок шагов, источники событий и полный набор `covers`. |
| `failed` | Ошибка pytest, неверное действие или неуспешная проверка. Ошибка при завершении теста также учитывается. |
| `skipped` | Тест пропущен или помечен pytest как ожидаемое падение либо нестрогий неожиданный успех. |
| `incomplete` | Нет полной трассы или не отмечены все обещанные проверки. Даже при успешном pytest плагин завершает такой запуск с ненулевым кодом. |

В отчёт попадают только фактически выбранные тесты с привязкой. Пропущенный через `-k` тест в отчёт не включается. Тест без привязки и без фикстуры выполняется обычным образом. Попытка использовать фикстуру без привязки приводит к ошибке. Плагин рассчитан на один процесс и одну попытку каждого теста за запуск. Не включайте xdist и автоматические повторы.

При экспорте проверяется чистота рабочего дерева и совпадение HEAD до и после тестов. Каталог артефактов и виртуальное окружение пилота исключены из Git. Для доверенного архива без Git допускается `--atlas-revision` с 40 шестнадцатеричными символами из проверенных метаданных сборки. В этом режиме соответствие файлов указанному коммиту гарантирует система сборки. Метка `--atlas-environment` содержит от 1 до 120 печатных символов. Не включайте в неё секреты или персональные данные.

## Подключить пилот и передать результаты

Администратор выполняет эти команды для новой установки из корня Atlas с тем же `ATLAS_HOME`, что и у сервера. Для длительной работы замените временный bare-репозиторий постоянным адресом. Пользователю отдельно выдаются права на проект по [инструкции Atlas](../README.md).

```sh
cd "$ATLAS_ROOT"
python -m tools.admin project helpdesk "$PILOT_DIR/helpdesk.git" \
  --root atlas --base main --code helpdesk --tests tests
python -m tools.admin ci-token helpdesk
```

Последняя команда выводит новый ключ и заменяет предыдущий. Сохраните его в защищённом секрете `ATLAS_CI_TOKEN` отдельного шага публикации. Не передавайте ключ процессу pytest или коду из проверяемой ветки.

В CI запускайте проверку в чистом каталоге артефактов. Сохраняйте JSON и при падении тестов. Перед публикацией убедитесь, что артефакт появился в текущем запуске и `revision` совпадает с коммитом сборки. Если сборка оборвалась до создания файла, предыдущий отчёт использовать нельзя. Сохраните ненулевой код pytest как результат проверки.

Выполните отправку из каталога, где лежит `artifacts/helpdesk.json`. Укажите адрес Atlas в `ATLAS_URL` без завершающего слеша. Для удалённой установки используйте HTTPS. Для рабочей ветки подставьте имя `atlas/…` вместо `main`.

```sh
printf 'Authorization: Bearer %s\n' "$ATLAS_CI_TOKEN" | \
  curl --fail-with-body --silent --show-error --header @- \
    --header 'Content-Type: application/json' --data-binary @artifacts/helpdesk.json \
    "$ATLAS_URL/api/run?project=helpdesk&branch=main"
```

Сервер сверяет доступность коммита в выбранной ветке, идентификаторы тестов, порядок шагов и заявленные проверки. Для старого коммита откройте соответствующую версию в истории. Для каждого SHA показывается последний загруженный отчёт, поэтому публикуйте полный набор одним запуском. Проверка структуры отчёта не защищает от подделки данных отправителем. Доверяйте ключ только контролируемой задаче CI.
