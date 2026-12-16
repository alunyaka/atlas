"""Вызываем публичные операции, сверяем журнал приложения и данные заявки."""
from helpdesk.case import Notice
from helpdesk.intake import submit
from helpdesk.work import resolve, tick


def trace(atlas, case):
    ids = []
    for action in case.history:
        cause = ids[action.cause] if action.cause is not None else None
        ids.append(atlas.step(action.name, via=cause))


def test_regular(atlas):
    case = submit("Анна", "  Принтер  ")
    atlas.check("assigned_first", case.description == "Принтер"
                and case.status == "assigned" and case.team == "first_line")
    resolve(case, "first_line", "Установлен драйвер")
    trace(atlas, case)
    atlas.check("resolved", case.status == "closed" and case.resolution == "Установлен драйвер")
    atlas.check("author_reply", case.outbox == [Notice("Анна", "Установлен драйвер")])


def test_missing_description(atlas):
    case = submit("Анна", "  \n")
    trace(atlas, case)
    atlas.check("unassigned", case.status == "returned" and case.team is None)
    atlas.check("prompt", case.outbox == [Notice("Анна", "Опишите проблему")])


def test_outage(atlas):
    case = submit("Олег", "Не работает почта", outage=True)
    alert = Notice("on_call", "Не работает почта")
    atlas.check("immediate", case.status == "escalated"
                and case.team == "on_call" and case.outbox == [alert])
    resolve(case, "on_call", "Почта восстановлена")
    trace(atlas, case)
    atlas.check("fixed", case.status == "closed" and case.resolution == "Почта восстановлена")
    atlas.check("two_recipients", case.outbox == [alert, Notice("Олег", "Почта восстановлена")])


def test_timeout(atlas):
    case = submit("Анна", "Принтер")
    tick(case, 29)
    atlas.check("before", case.status == "assigned" and case.team == "first_line" and not case.outbox)
    tick(case, 30)
    trace(atlas, case)
    atlas.check("on_time", case.status == "escalated" and case.team == "on_call"
                and case.outbox == [Notice("on_call", "Принтер")])


def test_duplicate(atlas):
    case = submit("Анна", "Принтер")
    alert = Notice("on_call", "Принтер")
    tick(case, 40)
    atlas.check("late", case.status == "escalated"
                and case.team == "on_call" and case.outbox == [alert])
    tick(case, 40)
    trace(atlas, case)
    atlas.check("once", case.team == "on_call" and case.outbox == [alert])


def test_unauthorized(atlas):
    case = submit("Анна", "Принтер")
    tick(case, 30)
    accepted = resolve(case, "first_line", "Перезапуск")
    trace(atlas, case)
    atlas.check("retained", accepted is False and case.status == "escalated"
                and case.team == "on_call" and case.resolution is None)
    atlas.check("silent", case.outbox == [Notice("on_call", "Принтер")])
