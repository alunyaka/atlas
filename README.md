# Atlas · интерактивная карта продукта

Atlas связывает требования, модули, код и автотесты на одной карте. Выберите тест, чтобы увидеть весь его маршрут и найти проверки, которые он пропускает.

## Демо за две команды

Нужны Docker Desktop в режиме Linux-контейнеров или Docker Engine с BuildKit и Docker Compose v2 с поддержкой `--wait`. При первой сборке потребуется интернет. Python, Git и SQLite входят в образ.

Склонируйте репозиторий командой `git clone https://github.com/alunyaka/atlas.git` и перейдите в него через `cd atlas`. Если Git не установлен, скачайте и распакуйте [ZIP](https://github.com/alunyaka/atlas/archive/refs/heads/main.zip).

В папке с `compose.demo.yaml` выполните две команды по очереди. Они одинаковы для PowerShell, Bash и zsh.

```sh
docker compose -f compose.demo.yaml up -d --build --wait
docker compose -f compose.demo.yaml exec atlas python -m tools.local_demo
```

Вторая команда попросит дважды ввести новый пароль администратора `demo` длиной от 12 до 256 символов. При вводе символы скрыты. Когда появится `OK · Atlas · demo`, [откройте Atlas](http://127.0.0.1:3001/) и войдите под именем **demo** с этим паролем.

| Проект | Что попробовать |
|---|---|
| [Маркетплейс · Git + API](http://127.0.0.1:3001/?project=market-ci&branch=main#/test/late_money) | Пройдите семь шагов `late_money`. Что проверяет тест, когда банк дважды подтверждает списание? В [публикациях](http://127.0.0.1:3001/?manage=publish&id=market-ci) посмотрите, как аналитика из Git объединяется с кодом и тестами из API. |
| [Внутренняя поддержка](http://127.0.0.1:3001/?project=helpdesk&branch=main#/requirement/deadline) | Что меняется на 30-й минуте ожидания? Выберите «Редактировать» → «Создать ветку». Уточните текст `deadline` в `requirements.atlas` и сделайте коммит в локальный Git. |
| [Маркетплейс](http://127.0.0.1:3001/?project=marketplace&branch=main#/) | Какие четыре проверки остались без теста? Откройте «4 без теста» или [сводку и риски](http://127.0.0.1:3001/?project=marketplace&branch=main#/summary). Все слои читаются из Git. Карта доступна для просмотра. |

**Остановка** — `docker compose -f compose.demo.yaml down`. Проекты, пароль и изменения сохраняются в отдельном томе Docker. Для следующего запуска достаточно `docker compose -f compose.demo.yaml up -d --wait`. [Проверка установки и смена порта](docs/deploy.md#пробная-установка-с-docker-compose).

Демо работает без внешнего Git и CI. Помощник отправляет файлы `.atlas` через локальный API и отзывает временные ключи. В учебном маркетплейсе нет отчёта о запуске. «Тесты с маркерами 0 из 7» означает, что ни у одного из семи тестов не указан диапазон строк кода. [Результаты прогонов](docs/pytest.md) загружаются отдельно.

## Работа со своим продуктом

Для каждого слоя Atlas может читать `.atlas` из Git или [принимать файлы по API из пайплайна](docs/pipeline.md). В режиме трёх API-слоёв серверу не нужен доступ к Git. Из карточки теста можно открыть точный фрагмент на GitHub или GitLab по маркеру в `.atlas` без изменений в самих тестах.

**[Развернуть в компании](docs/deploy.md)** · [Освоить интерфейс](docs/web.md) · [Спецификация языка](docs/spec.md) · [Грамматика](docs/grammar.ebnf)

### Подключить свой проект

1. Передайте агенту [задание и критерии приёмки](docs/agents.md). Пример структуры и всех связей есть в [Helpdesk](examples/helpdesk).
2. Подготовьте файлы `.atlas` для аналитики, кода и тестов. Разместите их в одном или нескольких репозиториях. Свяжите существующие тесты с проверками через `target` и `covers`.
3. В **Управление проектами → Проекты** выберите источник и пути для каждого слоя. Для Git сначала добавьте [подключения](docs/markers.md) в каталог. Для API после сохранения проекта выдайте [ключи пайплайнам](docs/pipeline.md) и отправьте файлы. Слои Git можно редактировать в браузере по роли. Слои API обновляет пайплайн.
4. На карте откройте «Сводка и риски». До загрузки отчёта здесь видны реализация переходов, покрытие проверок и ссылки на код. После загрузки отчёта появятся результаты запуска. Для ревью и слияния используйте ваш Git-сервер.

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
