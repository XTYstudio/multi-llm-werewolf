from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    WEREWOLF = "Werewolf"
    VILLAGER = "Villager"
    SEER = "Seer"
    WITCH = "Witch"
    FOX = "Fox"


class Visibility(StrEnum):
    PUBLIC = "public"
    FACTION = "faction"
    PLAYER = "player"


@dataclass(frozen=True)
class Event:
    kind: str
    text: str
    visibility: Visibility
    audience: str | None = None


class EventLog:
    def __init__(self, on_event: Callable[[Event], None] | None = None) -> None:
        self._events: list[Event] = []
        self._on_event = on_event

    @property
    def events(self) -> tuple[Event, ...]:
        return tuple(self._events)

    def public(self, kind: str, text: str) -> None:
        self._append(Event(kind, text, Visibility.PUBLIC))

    def for_faction(self, role: Role, kind: str, text: str) -> None:
        self._append(Event(kind, text, Visibility.FACTION, role))

    def for_player(self, seat: str, kind: str, text: str) -> None:
        self._append(Event(kind, text, Visibility.PLAYER, seat))

    def _append(self, event: Event) -> None:
        self._events.append(event)
        if self._on_event is not None:
            self._on_event(event)

    def public_events(self) -> tuple[Event, ...]:
        return tuple(event for event in self._events if event.visibility == Visibility.PUBLIC)

    def visible_to(self, seat: str, role: Role) -> tuple[Event, ...]:
        return tuple(
            event for event in self._events
            if event.visibility == Visibility.PUBLIC
            or (event.visibility == Visibility.FACTION and event.audience == role)
            or (event.visibility == Visibility.PLAYER and event.audience == seat)
        )
