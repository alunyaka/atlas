from . import notices, triage
from .case import Case


def submit(author: str, description: str, *, outage: bool = False) -> Case:
    case = Case(author, description.strip(), outage)
    if not case.description:
        case.status = "returned"
        notices.clarify(case, case.record("form.reject"))
    else:
        case.status = "accepted"
        triage.classify(case, case.record("form.accept"))
    return case
