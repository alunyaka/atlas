# Каталог сервисов, библиотек и контрактов

Каталог отвечает на вопрос «Какая команда работает с MySQL из Scala и где посмотреть пример?». Один запрос проходит по разрешённым сервисам. Результат указывает, что именно нашли, в каком профиле и на какой ревизии. Сводка версий доступна от библиотеки к её потребителям. [Задача R3.7](../ROADMAP-3.md#catalog).

В [основном интерфейсе Atlas](lens-unified.md#search) выберите «Каталог компании». Для просмотра Git-проектов достаточно обычного входа. На том же сервере можно принимать описи из CI. Если раньше вы запускали каталог отдельным процессом, используйте [инструкцию по переносу](lens-unified.md#migration).

Ниже — автономная проверка с Python 3.11+ и копией Atlas. Она показывает, как создать ключи, проверить состав публикации и выполнить запросы из CLI. Установка пакетов проекта и запуск его кода не требуются.

## Проверить на маленьком проекте

Выполняйте команды из корня Atlas в одной оболочке. Пример создаёт временный каталог вне репозитория. Рабочая копия считается по содержимому. Для настоящего CI ниже приведён вариант с коммитом Git.

```sh
umask 077
export CATALOG_DIR="$(mktemp -d)"
mkdir -p "$CATALOG_DIR/shop/src/main/scala"
cat > "$CATALOG_DIR/shop/src/main/scala/Pool.scala" <<'EOF'
import com.zaxxer.hikari.HikariConfig
object Pool {
  def config(): HikariConfig = {
    val cfg = new HikariConfig()
    cfg.setJdbcUrl("jdbc:mysql://db/shop")
    cfg
  }
}
EOF
cat > "$CATALOG_DIR/shop/pom.xml" <<'EOF'
<project>
  <dependencies>
    <dependency>
      <groupId>com.zaxxer</groupId>
      <artifactId>HikariCP</artifactId>
      <version>5.1.0</version>
    </dependency>
    <dependency>
      <groupId>com.mysql</groupId>
      <artifactId>mysql-connector-j</artifactId>
      <version>8.4.0</version>
    </dependency>
  </dependencies>
</project>
EOF
./atlas scan --repo "$CATALOG_DIR/shop" --worktree --profile runtime -o "$CATALOG_DIR/scan.json"
./atlas catalog key "$CATALOG_DIR/reader.key" --json > "$CATALOG_DIR/reader.json"
./atlas catalog key "$CATALOG_DIR/ci.key" --json > "$CATALOG_DIR/ci.json"
```

В файлах `*.key` находятся случайные секреты. Команда создаёт их с правами владельца и отказывается перезаписывать файл. В стандартный вывод попадает только SHA-256. Следующая команда создаёт два разных документа. Реестр полномочий `catalog.json` хранит оператор на сервере. В CI отправляют только настройки одного сервиса `descriptor.json` и его ключ.

```sh
python3 - <<'PY'
import json, os
from pathlib import Path
d = Path(os.environ["CATALOG_DIR"])
def read(name):
    return json.loads((d / name).read_text())
def write(name, value):
    (d / name).write_text(json.dumps(value, indent=2))
service = {"project":"shop", "repo":"shop", "branch":"main", "profile":"runtime", "roots":["."]}
write("catalog.json", {
    "schema":"atlas-catalog/1",
    "services":{"orders":dict(service, owner="sales", contact="orders-team")},
    "aliases":{"mysql":["maven:com.zaxxer:HikariCP", "maven:com.mysql:mysql-connector-j"]},
    "groups":{"team":{"services":["orders"], "sources":["orders"]}},
    "readers":{read("reader.json")["sha256"]:["team"]},
    "publishers":{read("ci.json")["sha256"]:"orders"},
    "publicContracts":[{"name":"order.created", "version":"v1", "owner":"sales"}],
    "staleAfterDays":30
})
write("descriptor.json", dict(service, service="orders", configuration="release-1",
     build="ci-12", sequence=12, layers={"code":read("scan.json")["revision"]}))
PY
./atlas catalog preview "$CATALOG_DIR/scan.json" --descriptor "$CATALOG_DIR/descriptor.json" -o "$CATALOG_DIR/payload.json"
```

Проверьте выведенный JSON. В нём видны имена, относительные пути, версии, координаты и связи. Тела файлов, текст SQL и строка подключения JDBC в публикацию не включены. В закрытой сети сохраняйте предварительный просмотр в защищённом месте, например в файле вместо общедоступного журнала CI.

Для первой проверки можно обойтись без сети. Локальный режим предназначен для оператора, у которого есть доступ к самим файлам БД.

```sh
./atlas catalog publish "$CATALOG_DIR/payload.json" --config "$CATALOG_DIR/catalog.json" --db "$CATALOG_DIR/catalog.db" --token-file "$CATALOG_DIR/ci.key"
./atlas find services --language scala --uses mysql --config "$CATALOG_DIR/catalog.json" --db "$CATALOG_DIR/catalog.db" --token-file "$CATALOG_DIR/reader.key"
./atlas find packages --package HikariCP --config "$CATALOG_DIR/catalog.json" --db "$CATALOG_DIR/catalog.db" --token-file "$CATALOG_DIR/reader.key"
./atlas find contracts --config "$CATALOG_DIR/catalog.json" --db "$CATALOG_DIR/catalog.db" --token-file "$CATALOG_DIR/reader.key"
./atlas find services --language scala --uses mysql --config "$CATALOG_DIR/catalog.json" --db "$CATALOG_DIR/catalog.db" --token-file "$CATALOG_DIR/reader.key" -o "$CATALOG_DIR/map.json"
```

Откройте сохранённую страницу командой `./atlas view "$CATALOG_DIR/map.json"`. Это самостоятельная карта `atlas-scan/1`. Она содержит только переданные данные и разрешённые адреса. Исходный текст из проекта в экспорт не попадает.

### Как прочитать результат

В сервисе `orders` у HikariCP есть импорт и статически найденный вызов настройки JDBC на строке 5 в `Pool.scala`. Для второго пакета, `mysql-connector-j`, в примере есть только объявление. POM задаёт запрошенные версии. Пока нет графа разрешения или другого источника выбранной версии, поле `version` остаётся пустым.

| Уровень | Основание | Граница вывода |
|---|---|---|
| `candidate` | Совпадение по зависимости и языку в разрешённой области | Прямое использование ещё не подтверждено |
| `path` | Один файл явно импортирует библиотеку и содержит обращение к технологии из её списка псевдонимов | Статическое свидетельство на уровне файла. Анализ не доказывает передачу конкретного объекта между двумя вызовами |
| `observed` | Доверенный CI передал наблюдение выбранной цепочки для действующей поставки | Только указанное развёртывание, окружение и аудитория на момент публикации |

`aliases` задаёт возможные соответствия. Для JDBC стоит использовать полные координаты Maven с группой. HikariCP работает с разными СУБД. Сама запись в этом списке не доказывает использование MySQL. Если исходник находится в соседнем сервисе, поиск по умолчанию его исключит.

## Подключить сервер и отправить снимок из CI

Установите [реестр на сервере Atlas](lens-unified.md#publish). У сервиса `orders` из примера поле `project` равно `shop`. Чтобы увидеть эту публикацию в браузере, у пользователя должно быть право чтения кода и тестов проекта с ID `shop`. На стороне CI укажите адрес действующего Atlas без пути и без завершающего `/api`. В примере замените адрес своим.

```sh
export ATLAS_CATALOG_URL=https://atlas.example.org
./atlas catalog publish "$CATALOG_DIR/payload.json" --token-file "$CATALOG_DIR/ci.key"
./atlas find services --language scala --uses mysql --token-file "$CATALOG_DIR/reader.key"
./atlas find packages --token-file "$CATALOG_DIR/reader.key"
```

Для изолированной проверки прежнего HTTP-клиента можно по-прежнему запустить `./atlas catalog serve --config "$CATALOG_DIR/catalog.json" --db "$CATALOG_DIR/catalog.db" --port 8320` и направить команды на `http://127.0.0.1:8320`. Этот способ использует отдельные ключи, слушает только локальный адрес и не предоставляет браузерный сеанс Atlas. В основной установке он не требуется.

Повтор уже принятого снимка возвращает `unchanged` и исходную дату публикации. У каждого сервиса собственный возрастающий `sequence`. Другие данные с прежним номером или запоздалая публикация получают HTTP 409. В SQLite хранится последняя успешная опись каждого сервиса. Проверка номера и замена проходят в одной транзакции. Для новой сборки увеличьте номер. Не сбрасывайте его при ротации ключа.

В CI сканируйте закреплённую ревизию, например командой `./atlas scan --repo "$CHECKOUT" --ref "$COMMIT_SHA" --profile runtime --root orders -o scan.json`. Перед запуском `catalog preview` подготовьте новый дескриптор с фактической веткой, согласованным корнем `["orders"]`, именем профиля, идентификаторами конфигурации и сборки, ревизиями слоёв и номером публикации. В `layers` указывают точные SHA доступных слоёв Git или API. Сам SHA анализируемого кода берётся из снимка. Ключ передавайте через `--token-file` либо переменную секрета `ATLAS_CATALOG_TOKEN`. Не помещайте ключи в Git и не выдавайте их коду проверяемого проекта. Разрешение на публикацию давайте доверенному этапу CI на зафиксированной версии инструментов.

### Контракт API

CLI отправляет заголовок `Authorization: Bearer <ключ>`. Адрес можно задать через `--url` вместо `ATLAS_CATALOG_URL`. Команды с `--config` и `--db` работают локально и используют те же фильтры. В основном Atlas запросы GET из браузера используют [права текущего сеанса](lens-unified.md#access). Клиенты с Bearer используют реестр и получают только опубликованные описи. Для POST всегда требуется ключ издателя.

| Запрос | Назначение |
|---|---|
| `POST /api/catalog/v1/publish` | Отправить JSON `atlas-catalog-snapshot/1` с ключом CI. Тип `application/json`, размер до 8 МиБ |
| `GET /api/catalog/v1/services` | Показать страницу сервисов, владельцев, доказательств и подтверждённых связей между ними |
| `GET /api/catalog/v1/packages` | Сгруппировать пакеты по экосистеме, имени, выбранной версии и координатам JVM, показать число сервисов и владельцев |
| `GET /api/catalog/v1/contracts` | Вернуть опубликованные отдельно названия, версии и владельцев без сторон связи |
| `GET /api/catalog/v1/map` | Получить карту текущей страницы, аналог `find services -o map.json` |

Обычные ответы имеют статус 200. Ошибка формата даёт 400, отсутствие полномочий для входа 401, запрет доступа 403. В ответе нет имени закрытого сервиса. Клиент разрешает незашифрованный HTTP только для локального адреса и не переходит по перенаправлениям.

У поиска сервисов и библиотек одинаковые фильтры. В HTTP используйте имена без `--`.

- `--project`, `--service`, `--owner`, `--profile`, `--language`, `--uses` ограничивают область. Совпадения точные, регистр букв не учитывается.
- `--package` и `--version` ищут имя и выбранную версию. Для неизвестной версии используйте `--version unknown`.
- `--scope runtime` исключает тестовые и отладочные зависимости. Доступны также `tests` и `all`. Профиль `runtime` не утверждает наличие пакета в развёрнутом образе.
- `--mode service` требует совпадения в одном сервисе. В режиме `project` совпадение языка допускается в другом доступном сервисе того же проекта и профиля. Такие результаты содержат `adjacent: true` и остаются кандидатами.
- `--evidence` выбирает конкретный уровень. `--environment production` требует соответствующего наблюдения.
- `--limit` от 1 до 100, по умолчанию 25. `--offset` начинается с 0, следующая страница указана в `next_offset`. Флаг `truncated` также учитывает сокращённые списки. Для сервиса показываем до 50 пакетов и до 5 примеров тестов. Примеры тестов не утверждают покрытие библиотеки. Для одной версии выводим до 50 сервисов. Сузьте запрос при `morePackages` или `moreServices`.
- `find contracts` принимает только `owner`, `version`, `limit` и `offset`.

## Правила доступа и доверия

1. В `services` оператор регистрирует стабильный ID, проект, логический ID репозитория, ветку, профиль, корни, владельца и при необходимости контакт. Для одной записи предусмотрены одна активная ветка, репозиторий и профиль. В одной ветке одного репозитория корни сервисов не пересекаются. Для раздельной выдачи используйте отдельные записи. После смены границ предыдущие данные исключаются до новой публикации.
2. В `publishers` каждому SHA-256 ключа соответствует ровно один сервис. В `readers` отдельный ключ читателя связан с группами. Использовать один ключ в обеих ролях нельзя. Внутри группы `services` предоставляет метаданные перечисленных сервисов, включая версии, названия пакетов и контакты, а `sources` дополнительно открывает пути, строки, примеры тестов и адреса наблюдений. Не разрешайте `services` группе, которой запрещены названия пакетов.
3. Сначала отбираются доступные записи, затем вычисляются пути и количества. Для связи сервисов добавьте в реестр `"contracts":[{"consumer":"cart","provider":"orders","name":"orders.create","version":"v2","confirmed":true}]`. Оба ID должны быть зарегистрированы. Используйте `confirmed` только после подтверждения потребителем. Связь показывается, когда обе стороны попали на запрошенную страницу. Для общедоступных внутри каталога объявлений существует отдельное поле `publicContracts`. Оно не содержит ID сервисов.
4. Обновляйте реестр атомарной заменой файла. Каждый запрос перечитывает полномочия. Удаление ключа из `readers` или группы из списка пользователя действует со следующего запроса. Уже выданные файлы экспорта отозвать нельзя. Результаты HTTP помечаются `no-store`.
5. Срок свежести по умолчанию составляет 30 дней. Поля `published`, `stale` и `partial` показывают момент последней успешной загрузки, устаревание и неполноту. Устаревшее наблюдение нельзя считать подтверждением текущей версии.

### Наблюдение в окружении

Для `observed` доверенный сборщик CI добавляет в дескриптор список `observations` и передаёт сведения о поставках `catalog preview … --evidence evidence.json`. Поля `source`, `package` и `technology` берутся из ID текущего снимка. Пример одной записи с условными идентификаторами и хешем образа приведён ниже.

```json
{
  "source": "file:src/main/scala/Pool.scala",
  "package": "package:pom.xml::maven:com.zaxxer:HikariCP",
  "technology": "tech:src/main/scala/Pool.scala::mysql",
  "trace": "trace-12",
  "deployment": "d1",
  "environment": "production",
  "audience": "canary",
  "artifact": "sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
}
```

Предпросмотр выбирает активную поставку из `atlas-evidence/1`, сверяет проект, ревизию, сборку, образ, окружение, аудиторию и включённое состояние. При расхождении подготовка останавливается. На сервер уходят адрес наблюдения и разрешённые метаданные без сырой трассы. Сервер проверяет схему, границы сервиса и ключ издателя. За достоверность сведений об использовании и развёртывании отвечает издатель. Автоматического доступа к работающей среде у каталога нет.
