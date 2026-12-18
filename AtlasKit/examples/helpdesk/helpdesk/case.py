from dataclasses import dataclass, field


@dataclass(frozen=True)
class Notice:
    recipient: str
    message: str


@dataclass(frozen=True)
class Action:
    name: str
    cause: int | None


@dataclass
class Case:
    author: str
    description: str
    outage: bool
    status: str = "new"
    team: str | None = None
    resolution: str | None = None
    outbox: list[Notice] = field(default_factory=list)
    history: list[Action] = field(default_factory=list)

    def record(self, name: str, cause: int | None = None) -> int:
        """Причина — индекс более ранней записи в истории этой заявки."""
        self.history.append(Action(name, cause))
        return len(self.history) - 1
