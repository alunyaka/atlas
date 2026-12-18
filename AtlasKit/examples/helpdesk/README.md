# Внутренняя поддержка

Проследите эскалацию заявки от [требования `deadline`](atlas/requirements.atlas) через [сценарий `sla_boundary`](atlas/scenarios.atlas) до [привязки `timeout`](atlas/tests.atlas). В [тесте](tests/test_flow.py#L42-L49) проверяются 29-я и 30-я минуты ожидания. Для сверки с [кодом обработчика](helpdesk/work.py) достаточно прочитать файлы.

Запустите из каталога `AtlasKit` проверку модели и ссылок.

```sh
python3 -B tools/atlas.py examples/helpdesk/atlas --check-links examples/helpdesk
```

В комплект входит статический пример. Для экспериментов с результатами запуска есть [полная версия проекта](https://github.com/alunyaka/atlas/tree/1d757091c0cc6e16191a116b4beb79e2b5596a9e/examples/helpdesk).
