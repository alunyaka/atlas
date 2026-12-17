# Atlas · интерактивная карта продукта

Atlas показывает, как требование связано с переходами между состояниями, какой код их реализует, какие тесты проверяют результат. Из карточки автотеста можно открыть точный фрагмент кода на GitHub или GitLab. Для этого достаточно маркера в `.atlas`, без установки pytest и изменений в самих тестах. У каждого слоя свой источник. Atlas может читать `.atlas` напрямую из Git или [принимать их по API из пайплайна](docs/pipeline.md). Если все три слоя публикуются по API, серверу Atlas не нужен доступ к Git.

**[Развернуть в компании](docs/deploy.md)** · **[Поручить агенту подключить проект](docs/agents.md)** · [Освоить интерфейс](docs/web.md) · [Настроить три слоя и ссылки на код](docs/markers.md) · [Спецификация языка](docs/spec.md) · [Грамматика](docs/grammar.ebnf)

## Начать с двух проектов

| Проект | Что посмотреть |
|---|---|
| [Внутренняя поддержка](examples/helpdesk/README.md) | Рабочий Python-проект. 5 требований, 4 модуля, 15 переходов, 6 сценариев, 14 ожиданий и 6 маркеров тестов. Сравните поведение на 29-й и 30-й минутах. |
| [Маркетплейс](examples/marketplace/README.md) | Учебная модель. 6 требований, 5 модулей, 20 переходов, 7 сценариев, 14 ожиданий. Четыре из них намеренно оставлены без теста. Обработчики и тесты вымышлены. |

### Локальная проба командной версии

Понадобятся Docker с BuildKit и Compose v2. Для первой установки выполните из корня Atlas в отдельной оболочке.

```sh
export COMPOSE_PROJECT_NAME=atlas-trial ATLAS_PORT=3001 ATLAS_HTTP_LOCAL=1
docker compose build atlas
docker compose run --rm atlas python -m tools.seed
docker compose run --rm atlas python -m tools.admin user demo --email demo@example.org
docker compose run --rm atlas python -m tools.admin administrator demo
docker compose run --rm atlas python -m tools.admin grant demo helpdesk owner
docker compose run --rm atlas python -m tools.admin grant demo marketplace viewer
docker compose up -d --wait atlas
```

Откройте [Atlas на своём компьютере](http://127.0.0.1:3001/) и войдите под именем `demo` с заданным вами паролем. В проекте поддержки выберите **Требования → Эскалация через 30 минут → timeout**. Затем создайте ветку и проверьте редактирование. Примеры живут в отдельных локальных Git-репозиториях на именованном томе. Фактические результаты появляются после [отправки отчёта](docs/pytest.md). Для остановки выполните `docker compose down`. Для повторного запуска в той же оболочке достаточно последней команды.

Командный сервер рассчитан на один узел с локальным диском, SQLite, одним многопоточным процессом Gunicorn. Для рабочей установки нужен HTTPS. Права на репозитории требуются серверу только при прямом подключении Git. Настройте их по [инструкции администратора](docs/deploy.md). Переменная `ATLAS_HTTP_LOCAL=1` предназначена только для локальной пробы.

### Подключить свой проект

1. Передайте агенту [задание и критерии приёмки](docs/agents.md). Пример структуры и всех связей есть в [Helpdesk](examples/helpdesk).
2. Подготовьте файлы `.atlas` для аналитики, кода и тестов. Разместите их в одном или нескольких репозиториях. Свяжите существующие тесты с проверками через `target` и `covers`.
3. В **Управление проектами → Проекты** выберите источник и пути для каждого слоя. Для Git сначала добавьте [подключения](docs/markers.md) в каталог. Для API после сохранения проекта выдайте [ключи пайплайнам](docs/pipeline.md) и отправьте файлы. Слои Git можно редактировать в браузере по роли. Слои API обновляет пайплайн.
4. На карте откройте «Сводка и риски». Доля реализованных переходов, наличие тестов и результаты запуска считаются раздельно. Для ревью и слияния используйте ваш Git-сервер.

## Открыть локальную карту без авторизации

Для чтения файлов достаточно Python 3.11+. Из корня репозитория запустите `python -m tools.web examples/marketplace`. Откройте [локальную карту](http://127.0.0.1:3000/) или [диаграммы Mermaid](examples/marketplace/map.md).

```mermaid
flowchart LR
    P["Оплата"] -->|Списание| O["Заказ"]
    O -->|Сборка| S["Продавец"]
    S -->|Посылка| D["Доставка"]
    D -->|Вручение| O
    O -->|Заявка| R["Возврат денег"]
    R -->|Результат| O
```

1. Нажмите на карточку модуля для просмотра переходов или на подпись связи для просмотра событий и сценариев.
2. Откройте **Автотесты → late_money**. Весь [маршрут теста](http://127.0.0.1:3000/#/test/late_money) доступен в виде полосы шагов и подробной ленты. Выберите пятый шаг, чтобы посмотреть, что происходит при повторном подтверждении списания.
3. Нажмите `/` и найдите `PAY-91`. Из карточки обработчика можно открыть получателя его события или перейти прямо к шагу нужного сценария.
4. Выберите **4 без теста**, чтобы увидеть ожидания без привязки. Кнопка «Поделиться» копирует адрес выбранного экрана. Получателю нужен доступ к тому же серверу.

`tools.web` показывает снимок локального каталога только для чтения. По умолчанию слушает `127.0.0.1`. Для работы в команде используйте сервер выше. Inter и пиктограммы Lucide поставляются вместе с лицензиями в [web/assets](web/assets).

## Проверить модель и построить карту

```sh
python tools/atlas.py examples/marketplace
python tools/atlas.py examples/helpdesk/atlas --check-links examples/helpdesk
python -m tools.map examples/marketplace > preview.md
```

CLI проверяет ссылки и порядок переходов. Опция `--check-links` проверяет пути и объявления в Python статически. Для проверки фактического поведения нужен запуск тестов. Подробности в [спецификации](docs/spec.md).

## Минимальный проект

Сохраните этот фрагмент в отдельном файле `demo.atlas` и выполните `python tools/atlas.py demo.atlas`.

```text
atlas "0.1"
product Shop "Магазин"
input Cancel "Покупатель отменяет заказ"

module Order "Заказ" {
    initial Open "Ожидает оплаты"
    final Cancelled "Отменён"
    transition cancel Open -> Cancelled on Cancel
}

scenario cancel_unpaid "Отмена до оплаты" {
    priority high
    given "Заказ создан, оплаты нет"
    use o: Order
    step stop: o.cancel
    expect no_charge "При отмене деньги не списаны"
}

requirement safe_cancel "Отмена без списания" {
    priority high
    text "При отмене неоплаченного заказа деньги остаются у покупателя."
    transitions Order.cancel
    scenarios cancel_unpaid
}

implement Order.cancel {
    status done
    handler "orders.cancel"
}

test cancellation for cancel_unpaid {
    target "tests/test_orders.py::test_cancel - 18:31"
    covers no_charge
}
```

Аналитик может начать с `module` и `scenario`. Разработчик ссылается на тот же переход в `implement`, а QA связывает тест с конкретными `expect`. Блоки можно хранить отдельно. Каждый файл начинается с `atlas "0.1"`.


## Проверить сам Atlas

Нужны Git, Python 3.11+ и pytest 8 для полного набора. Для проверок веб-интерфейса установите Playwright для Python и Chromium. Проверки браузера выполняются отдельно от unittest.

```sh
python -m pip install -r requirements.txt -r examples/helpdesk/requirements-dev.txt playwright
python -m playwright install chromium
python -m unittest discover -s tests
python tests/browser_settings.py
python tests/browser_pipeline.py
python tests/browser_company.py
```

`browser_pipeline.py` создаёт смешанный проект и проект без Git, скачивает скрипт из интерфейса и публикует файлы по HTTP. `browser_settings.py` проверяет каталог, три независимых репозитория, ссылки и коммит маркера без запуска тестов продукта. `browser_company.py` создаёт временные Git и SQLite, запускает тесты поддержки, отправляет отчёт, входит в веб-интерфейс и проверяет роли, черновик, разрешение конфликта с параллельным push агента, коммит, историю и сравнение версий. Для проверки отдельного режима чтения запустите `python -m tools.web examples/marketplace` и в другом терминале выполните `python tests/browser_smoke.py`.
