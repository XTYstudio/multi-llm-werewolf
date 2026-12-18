import random
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from .events import Event, Visibility
from .localization import contains_han, option_label, translate


ABSTAIN = "Abstain"
PASS = "Pass"


class Action(StrEnum):
    WOLF_DISCUSSION = "Wolf discussion"
    WOLF_NOMINATION = "Wolf nomination"
    SEER_INSPECTION = "Seer inspection"
    WITCH_POTION = "Witch potion"
    SPEECH = "Daytime speech"
    VOTE = "Vote"
    LAST_WORDS = "Last words"


@dataclass(frozen=True)
class ActionRequest:
    action: Action
    seat: str
    history: tuple[Event, ...]
    options: tuple[str, ...] = ()


class Player(Protocol):
    def act(self, request: ActionRequest) -> str: ...


class FakePlayer:
    def __init__(self, rng: random.Random, language: str = "en") -> None:
        self.rng = rng
        self.language = language

    def act(self, request: ActionRequest) -> str:
        if request.options:
            return self.rng.choice(request.options)
        if request.action == Action.WOLF_DISCUSSION:
            return translate(self.language, "Let's compare our nominations.")
        if request.action == Action.LAST_WORDS:
            return translate(self.language, "Review the votes carefully.")
        return translate(self.language, "I'll listen to the other players before voting.")


class HumanPlayer:
    def __init__(self, language: str = "en", redact: Callable[[str], str] | None = None) -> None:
        self._language = language
        self._redact = redact
        self._seen_events = 0
        self.seen_public_events = 0

    def act(self, request: ActionRequest) -> str:
        print(f"\n{request.seat} | {self._text(request.action)}")
        self.observe(request.history)

        if request.options:
            choices = {str(number): option for number, option in enumerate(request.options, 1)}
            for number, option in choices.items():
                print(f"  {number}. {option_label(self._language, option)}")
            while True:
                choice = input(self._text("Choose a number: ")).strip()
                if choice in choices:
                    return choices[choice]
                print(self._text("Enter one of the listed numbers."))

        while True:
            speech = input(self._text("What do you say? ")).strip()
            if self._language == "en" and contains_han(speech):
                print("Enter your message in English for this game.")
                continue
            if speech:
                return self._redact(speech) if self._redact is not None else speech
            print(self._text("Enter a message."))

    def observe(self, history: tuple[Event, ...]) -> None:
        for event in history[self._seen_events:]:
            prefix = "" if event.visibility == Visibility.PUBLIC else self._text("[Private] ")
            print(f"{prefix}{event.text}")
        self._seen_events = len(history)
        self.seen_public_events = sum(event.visibility == Visibility.PUBLIC for event in history)

    def _text(self, template: str) -> str:
        return translate(self._language, template)
