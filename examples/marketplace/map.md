# Маркетплейс · карта модели

Сгенерировано из `.atlas`. Стрелки объединяют связи `via` из сценариев. На них указаны внутренние события.

```mermaid
flowchart LR
    m_Order["Заказ"]
    m_Payment["Оплата"]
    m_Seller["Продавец"]
    m_Shipment["Доставка"]
    m_Refund["Возврат денег"]
    m_Order -->|"RefundRequested"| m_Refund
    m_Order -->|"OrderPaid"| m_Seller
    m_Payment -->|"PaymentCaptured"| m_Order
    m_Refund -->|"RefundRejected, RefundSettled"| m_Order
    m_Seller -->|"ParcelPacked"| m_Shipment
    m_Shipment -->|"ParcelDelivered"| m_Order
```

Переходы без сценария — нет.

## Готовность

«Реализовано» считает различные переходы со статусом `done`. «С тестом» считает ожидания, перечисленные в `covers`. Данные о прогонах не учитываются.

| Сценарий | Приоритет | Реализовано | С тестом | Без теста |
|---|---|---:|---:|---|
| [Два продавца отправляют заказ разными посылками](#case-split_delivery) | critical | 7/7 | 2/2 | — |
| [Покупатель отменяет неоплаченный заказ](#case-cancel_unpaid) | high | 1/1 | 2/2 | — |
| [После отмены банк дважды подтверждает одно списание](#case-late_duplicate) | critical | 7/7 | 1/2 | `no_dispatch` |
| [Покупатель возвращает один товар из общей посылки](#case-partial_refund) | high | 10/10 | 2/2 | — |
| [Сумма возврата на рубль выше цены товара](#case-over_limit) | critical | 7/9 | 1/2 | `no_debit` |
| [После временного отказа банка возврат проходит со второй попытки](#case-retry_refund) | high | 7/8 | 0/2 | `same_key`, `once` |
| [Повтор подтверждения оплаты перед отправкой](#case-duplicate_payment) | high | 5/5 | 2/2 | — |

## Модули

Скруглённый блок означает начальное состояние, двойная рамка — конечное.

### Заказ · `Order`

```mermaid
flowchart TD
    s_Pending(["Ожидает оплаты"])
    s_Paid["Оплачен"]
    s_Partial["Доставлен частично"]
    s_Delivered["Доставлен"]
    s_Reviewing["Проверка суммы возврата"]
    s_Cancelled["Отменён до оплаты"]
    s_Compensating["Возврат после отмены"]
    s_Refunded[["Возвращена часть оплаты"]]
    s_Closed[["Отменён, деньги возвращены"]]
    s_Pending -->|"pay"| s_Paid
    s_Pending -->|"cancel"| s_Cancelled
    s_Cancelled -->|"late"| s_Compensating
    s_Compensating -->|"close"| s_Closed
    s_Paid -->|"first"| s_Partial
    s_Partial -->|"finish"| s_Delivered
    s_Paid -->|"single"| s_Delivered
    s_Delivered -->|"return_item"| s_Reviewing
    s_Reviewing -->|"decline"| s_Delivered
    s_Reviewing -->|"refund_item"| s_Refunded
```

| Переход | Триггер | Условие | Реализация |
|---|---|---|---|
| `pay` | Списание зарегистрировано | — | done orders.mark_paid |
| `cancel` | Покупатель отменяет заказ | — | done orders.cancel |
| `late` | Списание зарегистрировано | — | done orders.compensate |
| `close` | Деньги возвращены | — | done orders.close_cancelled |
| `first` | Посылка вручена | Вручена первая из двух посылок | done orders.record_arrival |
| `finish` | Посылка вручена | Вручена вторая посылка с другим номером | done orders.mark_delivered |
| `single` | Посылка вручена | У заказа одна посылка | done orders.mark_delivered |
| `return_item` | Покупатель запросил возврат за товар | Запрошен возврат за одну из двух позиций | done orders.request_refund |
| `decline` | Сумма превышает доступный остаток | — | — |
| `refund_item` | Деньги возвращены | — | done orders.confirm_refund |

### Оплата · `Payment`

```mermaid
flowchart TD
    s_Waiting(["Ожидает подтверждения банка"])
    s_Captured["Списание учтено"]
    s_Waiting -->|"capture"| s_Captured
    s_Captured -->|"duplicate"| s_Captured
```

| Переход | Триггер | Условие | Реализация |
|---|---|---|---|
| `capture` | Банк подтвердил списание | Первое подтверждение списания | done billing.capture |
| `duplicate` | Банк подтвердил списание | Идентификатор списания уже зарегистрирован | done billing.check_idempotency |

### Продавец · `Seller`

```mermaid
flowchart TD
    s_Waiting(["Ожидает оплаты заказа"])
    s_Packed[["Посылка собрана"]]
    s_Waiting -->|"pack"| s_Packed
```

| Переход | Триггер | Условие | Реализация |
|---|---|---|---|
| `pack` | Заказ оплачен | В заказе есть товары этого продавца | done warehouse.pack |

### Доставка · `Shipment`

```mermaid
flowchart TD
    s_Waiting(["Ожидает посылку"])
    s_Transit["В пути"]
    s_Delivered[["Вручена покупателю"]]
    s_Waiting -->|"dispatch"| s_Transit
    s_Transit -->|"deliver"| s_Delivered
```

| Переход | Триггер | Условие | Реализация |
|---|---|---|---|
| `dispatch` | Посылка готова к отправке | Номер посылки совпадает с заявкой на доставку | done shipping.dispatch |
| `deliver` | Курьер подтвердил вручение | — | done shipping.confirm |

### Возврат денег · `Refund`

```mermaid
flowchart TD
    s_Requested(["Проверка лимита"])
    s_Processing["Запрос отправлен в банк"]
    s_Delayed["Ожидает повтора"]
    s_Settled[["Деньги зачислены покупателю"]]
    s_Rejected[["Лимит превышен"]]
    s_Requested -->|"start"| s_Processing
    s_Requested -->|"reject"| s_Rejected
    s_Processing -->|"fail"| s_Delayed
    s_Delayed -->|"retry"| s_Processing
    s_Processing -->|"settle"| s_Settled
```

| Переход | Триггер | Условие | Реализация |
|---|---|---|---|
| `start` | Заказ передал сумму к возврату | Сумма положительна и не превышает остаток оплаты и стоимость возвращаемых товаров | done refunds.start |
| `reject` | Заказ передал сумму к возврату | Сумма выше остатка оплаты или стоимости возвращаемых товаров | doing refunds.check_limit |
| `fail` | Банк временно отклонил возврат | — | done refunds.defer |
| `retry` | Наступило время повторной попытки | Ключ операции сохранён | planned |
| `settle` | Банк подтвердил возврат | — | done refunds.settle |

## Сценарии

Стрелка показывает триггер и выбранный переход. Порядок задан шагами сценария. Внешняя среда включает покупателя, банк и таймеры.

<a name="case-split_delivery"></a>

### Два продавца отправляют заказ разными посылками · `split_delivery`

Покупатель заказал чайник за 3 000 ₽ у продавца А и термос за 2 000 ₽ у продавца Б. Термос приезжает первым.

`o` — Заказ, `p` — Оплата, `seller_a` — Продавец, `seller_b` — Продавец, `parcel_a` — Доставка, `parcel_b` — Доставка

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    participant a_p as p
    participant a_seller_a as seller_a
    participant a_seller_b as seller_b
    participant a_parcel_a as parcel_a
    participant a_parcel_b as parcel_b
    Env->>a_p: BankConfirmed → capture
    a_p->>a_o: PaymentCaptured → pay
    a_o->>a_seller_a: OrderPaid → pack
    a_o->>a_seller_b: OrderPaid → pack
    a_seller_a->>a_parcel_a: ParcelPacked → dispatch
    a_seller_b->>a_parcel_b: ParcelPacked → dispatch
    Env->>a_parcel_b: DeliveryConfirmed → deliver
    a_parcel_b->>a_o: ParcelDelivered → first
    Env->>a_parcel_a: DeliveryConfirmed → deliver
    a_parcel_a->>a_o: ParcelDelivered → finish
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `separate` | У посылок разные номера. Каждый продавец отправил только свой товар. | `both_sellers` |
| `complete` | После вручения термоса заказ доставлен частично. После вручения чайника доставлен целиком. | `both_sellers` |

<a name="case-cancel_unpaid"></a>

### Покупатель отменяет неоплаченный заказ · `cancel_unpaid`

Заказ создан, подтверждение списания от банка не поступало.

`o` — Заказ

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    Env->>a_o: CancelRequested → cancel
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `cancelled` | Заказ отменён и недоступен для сборки. | `cancel_before_payment` |
| `no_refund` | Банк не получил запрос на возврат денег. | `cancel_before_payment` |

<a name="case-late_duplicate"></a>

### После отмены банк дважды подтверждает одно списание · `late_duplicate`

Банк списал 5 000 ₽. Пока подтверждение в пути, покупатель отменяет заказ. Банк повторяет уведомление до завершения возврата.

`o` — Заказ, `p` — Оплата, `r` — Возврат денег

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    participant a_p as p
    participant a_r as r
    Env->>a_o: CancelRequested → cancel
    Env->>a_p: BankConfirmed → capture
    a_p->>a_o: PaymentCaptured → late
    a_o->>a_r: RefundRequested → start
    Env->>a_p: BankConfirmed → duplicate
    Env->>a_r: RefundConfirmed → settle
    a_r->>a_o: RefundSettled → close
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `once` | Покупателю зачислен ровно один возврат на 5 000 ₽. | `late_money` |
| `no_dispatch` | Заказ остался отменённым. Ни один продавец не получил задание на сборку. | **Нет теста** |

<a name="case-partial_refund"></a>

### Покупатель возвращает один товар из общей посылки · `partial_refund`

Один продавец отправляет чайник за 3 000 ₽ и термос за 2 000 ₽. Покупатель возвращает только термос и просит 2 000 ₽.

`o` — Заказ, `p` — Оплата, `seller` — Продавец, `parcel` — Доставка, `r` — Возврат денег

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    participant a_p as p
    participant a_seller as seller
    participant a_parcel as parcel
    participant a_r as r
    Env->>a_p: BankConfirmed → capture
    a_p->>a_o: PaymentCaptured → pay
    a_o->>a_seller: OrderPaid → pack
    a_seller->>a_parcel: ParcelPacked → dispatch
    Env->>a_parcel: DeliveryConfirmed → deliver
    a_parcel->>a_o: ParcelDelivered → single
    Env->>a_o: ReturnRequested → return_item
    a_o->>a_r: RefundRequested → start
    Env->>a_r: RefundConfirmed → settle
    a_r->>a_o: RefundSettled → refund_item
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `amount` | Покупателю вернулись ровно 2 000 ₽ за термос. | `returned_amount` |
| `balance` | За чайник по-прежнему учтена оплата 3 000 ₽. | `retained_balance` |

<a name="case-over_limit"></a>

### Сумма возврата на рубль выше цены товара · `over_limit`

В одной посылке чайник за 3 000 ₽ и термос за 2 000 ₽. За термос запрошен возврат 2 001 ₽ при общей оплате 5 000 ₽.

`o` — Заказ, `p` — Оплата, `seller` — Продавец, `parcel` — Доставка, `r` — Возврат денег

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    participant a_p as p
    participant a_seller as seller
    participant a_parcel as parcel
    participant a_r as r
    Env->>a_p: BankConfirmed → capture
    a_p->>a_o: PaymentCaptured → pay
    a_o->>a_seller: OrderPaid → pack
    a_seller->>a_parcel: ParcelPacked → dispatch
    Env->>a_parcel: DeliveryConfirmed → deliver
    a_parcel->>a_o: ParcelDelivered → single
    Env->>a_o: ReturnRequested → return_item
    a_o->>a_r: RefundRequested → reject
    a_r->>a_o: RefundRejected → decline
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `limit` | Покупатель видит причину отказа и доступный лимит 2 000 ₽. | `refusal_message` |
| `no_debit` | Запрос в банк не отправлен. В заказе по-прежнему учтено 5 000 ₽. | **Нет теста** |

<a name="case-retry_refund"></a>

### После временного отказа банка возврат проходит со второй попытки · `retry_refund`

Подтверждение оплаты 5 000 ₽ приходит после отмены. Банк временно недоступен при первой попытке возврата.

`o` — Заказ, `p` — Оплата, `r` — Возврат денег

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    participant a_p as p
    participant a_r as r
    Env->>a_o: CancelRequested → cancel
    Env->>a_p: BankConfirmed → capture
    a_p->>a_o: PaymentCaptured → late
    a_o->>a_r: RefundRequested → start
    Env->>a_r: RefundFailed → fail
    Env->>a_r: RetryRequested → retry
    Env->>a_r: RefundConfirmed → settle
    a_r->>a_o: RefundSettled → close
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `same_key` | Обе попытки возврата передали банку один и тот же ключ операции. | **Нет теста** |
| `once` | Заказ закрыт после подтверждения банка. Покупатель получил 5 000 ₽ один раз. | **Нет теста** |

<a name="case-duplicate_payment"></a>

### Повтор подтверждения оплаты перед отправкой · `duplicate_payment`

Покупатель заказывает один чайник. После сборки посылки банк повторно присылает тот же идентификатор списания.

`o` — Заказ, `p` — Оплата, `seller` — Продавец, `parcel` — Доставка

```mermaid
sequenceDiagram
    autonumber
    participant Env as Внешняя среда
    participant a_o as o
    participant a_p as p
    participant a_seller as seller
    participant a_parcel as parcel
    Env->>a_p: BankConfirmed → capture
    a_p->>a_o: PaymentCaptured → pay
    a_o->>a_seller: OrderPaid → pack
    Env->>a_p: BankConfirmed → duplicate
    a_seller->>a_parcel: ParcelPacked → dispatch
```

| Ожидание | Проверка | Привязка |
|---|---|---|
| `one_payment` | В заказе учтено одно списание. | `duplicate_bank_message` |
| `one_parcel` | Продавец получил одно задание на сборку, в доставке одна посылка. | `duplicate_bank_message` |
