from . import work
from .case import Case


def classify(case: Case, cause: int) -> None:
    if case.outage:
        work.expedite(case, case.record("triage.urgent", cause))
    else:
        work.assign(case, case.record("triage.standard", cause))
