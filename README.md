# Atlas DSL

Проект спецификации 0.1 · Python 3.10+ · без внешних зависимостей

Один покупатель оплатил заказ, два продавца отправили по посылке. Сможет ли заказ перейти в «Доставлен» после вручения только одной? Atlas связывает правила аналитика, переходы в коде и проверки QA. Из модели строятся схемы, по которым команда может обсуждать такие вопросы.

**[Открыть карту маркетплейса](examples/marketplace/map.md)** · [Разбор примера](examples/marketplace/README.md) · [Спецификация](docs/spec.md) · [Грамматика EBNF](docs/grammar.ebnf)

```mermaid
flowchart LR
    P["Оплата"] -->|Списание| O["Заказ"]
    O -->|Сборка| S["Продавец"]
    S -->|Посылка| D["Доставка"]
    D -->|Вручение| O
    O -->|Заявка| R["Возврат денег"]
    R -->|Результат| O
```

В [примере](examples/marketplace) пять модулей, семь сценариев и 14 ожиданий. Четыре из них намеренно оставлены без привязки к тесту. Все обработчики и тесты в модели вымышлены.

## Проверить модель и построить карту

Из корня репозитория выполните команды в терминале с UTF-8.

```sh
python tools/atlas.py examples/marketplace
python -m tools.map examples/marketplace > preview.md
python -m unittest discover -s tests
```

Первая команда проверяет все файлы `.atlas` в каталоге и его подкаталогах. Вторая создаёт Markdown с диаграммами Mermaid для GitHub. Третья запускает тесты самого языка. Чтобы обновить сохранённую карту после изменения примера, используйте `python -m tools.map examples/marketplace > examples/marketplace/map.md`.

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

implement Order.cancel {
    status done
    handler "orders.cancel"
}

test cancellation for cancel_unpaid {
    runner "pytest"
    target "tests/test_orders.py::test_cancel"
    covers no_charge
}
```

Аналитик может начать с `module` и `scenario`. Разработчик ссылается на тот же переход в `implement`, а QA связывает тест с конкретными `expect`. Блоки можно хранить отдельно. Каждый файл начинается с `atlas "0.1"`.

## Что можно проверить уже сейчас

Валидатор находит битые ссылки, невозможные переходы, перепутанные экземпляры и ошибки в источнике события. Текстовые условия и ожидания остаются требованиями для людей и тестов. `done` — отметка разработчика, `covers` — заявленная связь. Интеграции с pytest и CI для подтверждения реальных запусков пока нет.
