from .case import Case, Notice


def clarify(case: Case, cause: int) -> None:
    case.outbox.append(Notice(case.author, "Опишите проблему"))
    case.record("response.clarify", cause)


def page(case: Case, cause: int) -> None:
    case.outbox.append(Notice("on_call", case.description))
    case.record("alert.page", cause)


def reply(case: Case, cause: int) -> None:
    if not case.resolution:
        raise ValueError("Нет решения для ответа")
    case.outbox.append(Notice(case.author, case.resolution))
    case.record("response.reply", cause)
