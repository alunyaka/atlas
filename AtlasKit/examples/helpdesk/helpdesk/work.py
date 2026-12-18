from . import notices
from .case import Case

SLA_MINUTES = 30


def assign(case: Case, cause: int) -> None:
    case.team = "first_line"
    case.status = "assigned"
    case.record("job.assign", cause)


def expedite(case: Case, cause: int) -> None:
    case.team = "on_call"
    case.status = "escalated"
    notices.page(case, case.record("job.expedite", cause))


def tick(case: Case, elapsed_minutes: int) -> None:
    """Таймер передаёт возраст заявки в минутах с регистрации."""
    if elapsed_minutes < 0:
        raise ValueError("Отрицательное время ожидания")
    if case.status == "escalated":
        case.record("job.ignore")
    elif case.status != "assigned":
        raise ValueError("Заявка не в работе")
    elif elapsed_minutes < SLA_MINUTES:
        case.record("job.wait")
    else:
        case.team = "on_call"
        case.status = "escalated"
        notices.page(case, case.record("job.escalate"))


def resolve(case: Case, team: str, solution: str) -> bool:
    if case.status not in {"assigned", "escalated"} or not solution.strip():
        raise ValueError("Нужны активная заявка и непустое решение")
    if case.status == "escalated" and team == "first_line":
        case.record("job.deny")
        return False
    if team != case.team:
        raise ValueError("Команда не назначена на заявку")
    action = "job.finish" if case.status == "escalated" else "job.solve"
    case.status = "closed"
    case.resolution = solution.strip()
    notices.reply(case, case.record(action))
    return True
