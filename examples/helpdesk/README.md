# Пилот Atlas · Внутренняя поддержка

Как убедиться, что дежурный получит заявку ровно на 30-й минуте и только один раз? В этом проекте можно изменить границу в условии Python, запустить тест и увидеть, на каком шаге фактическая обработка разошлась со сценарием.

Проект рассчитан на отдельный Git-репозиторий. В его корне лежат модель `atlas/`, пакет `helpdesk/` и тесты `tests/`. Сам Atlas нужен для проверки модели и записи результатов. Приложение на Python 3.11+ работает отдельно, хранит данные в памяти и добавляет уведомления в очередь `outbox`. Таймер вызывается явно. Внешней доставки сообщений, фонового процесса и базы заявок нет.

## Открыть тест без запуска

В `atlas/tests.atlas` у `timeout` указан маркер `tests/test_flow.py::test_timeout - 42:49`. Он ведёт к проверкам на 29-й и 30-й минутах. Для просмотра и редактирования привязок достаточно [настроить пути к файлам Atlas](../../docs/markers.md). В этом примере уже есть интеграция с pytest. Она нужна только для экспериментов с результатами прогона.

## Попробовать обработку

Выполните из каталога пилота без установки зависимостей.

```sh
python - <<'PY'
from helpdesk.intake import submit
from helpdesk.work import tick, resolve

case = submit("Анна", "Принтер")
for minute in (29, 30, 30):
    tick(case, minute)
    print(minute, case.team, len(case.outbox))
print(resolve(case, "first_line", "Перезапуск"))
print(resolve(case, "on_call", "Установлен драйвер"))
print(case.status, case.outbox)
PY
```

Первая строка вывода — `29 first_line 0`. Обе следующие — `30 on_call 1`. Ответ первой линии отклонён, решение дежурного принято. В очереди остаются два сообщения, одно дежурному и одно Анне.

## Проверить модель и запустить тесты

В копии, поставляемой вместе с Atlas, начните из корня Atlas. Путь к Atlas сохраните до перехода в каталог приложения. Для отдельного репозитория укажите абсолютный путь к установленной копии Atlas в `ATLAS_ROOT` и перейдите в корень репозитория поддержки.

```sh
export ATLAS_ROOT="$PWD"
cd examples/helpdesk
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python "$ATLAS_ROOT/tools/atlas.py" atlas --check-links .
PYTHONPATH="$ATLAS_ROOT" python -m pytest -p tools.pytest_atlas
```

В модели пять [требований](atlas/requirements.atlas), четыре [модуля](atlas/domain.atlas), шесть [сценариев](atlas/scenarios.atlas) и 14 ожиданий. [Привязки обработчиков](atlas/implementation.atlas) ведут в Python. [Привязки тестов](atlas/tests.atlas) ведут к функциям [test_flow.py](tests/test_flow.py).

| Ситуация | Сценарий | ID теста |
|---|---|---|
| Обычная заявка закрыта первой линией | `routine_case` | `regular` |
| Вместо описания пробелы | `blank_case` | `missing_description` |
| Общий сбой потребовал дежурного | `outage_case` | `outage` |
| События на 29-й и 30-й минутах | `sla_boundary` | `timeout` |
| Таймер опоздал и прислал повтор | `delayed_timer` | `duplicate` |
| Первая линия пытается закрыть переданную заявку | `wrong_team` | `unauthorized` |

## Проследить ошибку

В одноразовой копии откройте [work.py](helpdesk/work.py). Замените условие `elapsed_minutes < SLA_MINUTES` на `elapsed_minutes <= SLA_MINUTES` и выполните команду ниже.

```sh
PYTHONPATH="$ATLAS_ROOT" python -m pytest -p tools.pytest_atlas tests/test_flow.py::test_timeout
```

На пятом шаге плагин ожидает `job.escalate`, однако получает `job.wait`. Проверка `before` уже прошла, до `on_time` выполнение не дошло. Верните исходное условие и повторите весь набор.

## Получить отчёт для Atlas

В чистой рабочей копии Git с коммитом выполните команду в каталоге пилота.

```sh
PYTHONPATH="$ATLAS_ROOT" python -m pytest -p tools.pytest_atlas \
  --atlas-model atlas --atlas-report artifacts/helpdesk.json --atlas-environment local
```

Для публикации нужен коммит именно подключённого репозитория поддержки. Если вы тестировали вложенную копию в репозитории Atlas, её SHA относится к этому внешнему репозиторию. В каталоге документации самого Atlas файл `docs/pytest.md` описывает создание отдельного Git-проекта, формат результатов и отправку отчёта. Порядок изменения модели приведён в [AGENTS.md](AGENTS.md).
