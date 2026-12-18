import random
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from .events import Event, EventLog, Role
from .localization import option_label, translate
from .players import ABSTAIN, PASS, Action, ActionRequest, Player


SEATS = tuple(f"Player {number}" for number in range(1, 7))
NINE_SEATS = SEATS + ("Player 7", "Player 8", "Player 9")
SEAT_LAYOUTS = {len(SEATS): SEATS, len(NINE_SEATS): NINE_SEATS}
MAX_DAYS = 10


class Winner(StrEnum):
    VILLAGE = "Village"
    WEREWOLVES = "Werewolves"
    FOX = "Fox"
    DRAW = "Draw"


@dataclass(frozen=True)
class GameResult:
    winner: Winner
    days: int
    seed: int


def deal_roles(seats: tuple[str, ...], rng: random.Random) -> dict[str, Role]:
    roles = [Role.WEREWOLF, Role.WEREWOLF, Role.VILLAGER, Role.VILLAGER, Role.SEER, Role.WITCH]
    if seats == NINE_SEATS:
        roles.extend((Role.VILLAGER, Role.VILLAGER, Role.FOX))
    rng.shuffle(roles)
    return dict(zip(seats, roles, strict=True))


class Game:
    def __init__(self, players: dict[str, Player], seed: int, language: str = "en",
                 events: EventLog | None = None) -> None:
        seats = SEAT_LAYOUTS.get(len(players))
        if seats is None or set(players) != set(seats):
            raise ValueError("A game requires consecutive seats starting at Player 1, with six or nine players.")
        self._seats = seats
        self._players = players.copy()
        self._seed = seed
        self._language = language
        self._rng = random.Random(seed)
        self._living = set(seats)
        self.events = events if events is not None else EventLog()

        self._roles = deal_roles(seats, self._rng)
        self._werewolves = tuple(seat for seat in seats if self._roles[seat] == Role.WEREWOLF)
        self._seer = next(seat for seat in seats if self._roles[seat] == Role.SEER)
        self._witch = next(seat for seat in seats if self._roles[seat] == Role.WITCH)
        self._fox = next((seat for seat in seats if self._roles[seat] == Role.FOX), None)
        self._antidote_available = True
        self._poison_available = True
        for seat, role in self._roles.items():
            self.events.for_player(seat, "role", self._text("Your role is {role}.", role=self._text(role)))
        self.events.for_faction(
            Role.WEREWOLF, "wolf_team", self._text("Werewolves: {seats}.", seats=", ".join(self._werewolves))
        )

    def run(self) -> GameResult:
        for day in range(1, MAX_DAYS + 1):
            self.events.public("night", self._text("Night {day} begins.", day=day))
            deaths = self._run_night()

            self.events.public("day", self._text("Day {day} begins.", day=day))
            announcement = (self._text("{seats} died overnight.", seats=", ".join(deaths))
                            if deaths else self._text("Nobody died overnight."))
            self.events.public("night_death", announcement)
            if day == 1:
                for seat in deaths:
                    self._last_words(seat)
            winner = self._winner()
            if winner is not None:
                return self._finish(winner, day)

            self._run_day()
            winner = self._winner()
            if winner is not None:
                return self._finish(winner, day)

        return self._finish(Winner.DRAW, MAX_DAYS)

    def _text(self, template: str, **values) -> str:
        return translate(self._language, template, **values)

    def _run_night(self) -> tuple[str, ...]:
        victim = self._wolf_target()
        inspected_fox = None
        if self._seer in self._living:
            target = self._ask(self._seer, Action.SEER_INSPECTION, self._living_seats())
            if target == self._fox:
                inspected_fox = target
            result = ("Inspection: {target} is a werewolf." if self._roles[target] == Role.WEREWOLF
                      else "Inspection: {target} is not a werewolf.")
            self.events.for_player(self._seer, "seer_result", self._text(result, target=target))
            self._show_updates(self._seer)

        deaths = set() if victim == self._fox else {victim}
        if self._witch in self._living:
            self._use_witch_potion(victim, deaths)
        if inspected_fox is not None:
            deaths.add(inspected_fox)

        # Resolve both potions and the wolf attack before checking for a winner.
        ordered_deaths = tuple(seat for seat in self._living_seats() if seat in deaths)
        self._living.difference_update(deaths)
        return ordered_deaths

    def _use_witch_potion(self, victim: str, deaths: set[str]) -> None:
        self.events.for_player(
            self._witch, "witch_target", self._text("The wolves targeted {victim} tonight.", victim=victim)
        )
        remaining = []
        if self._antidote_available:
            remaining.append(self._text("antidote"))
        if self._poison_available:
            remaining.append(self._text("poison"))
        self.events.for_player(
            self._witch, "witch_inventory",
            self._text("Potions remaining: {potions}.", potions=", ".join(remaining) or self._text("none")),
        )

        save = f"Save {victim}"
        choices = [PASS]
        if self._antidote_available and victim != self._witch:
            choices.append(save)
        poison_targets = {}
        if self._poison_available:
            poison_targets = {f"Poison {seat}": seat for seat in self._living_seats()}
            choices.extend(poison_targets)
        if len(choices) == 1:
            self._show_updates(self._witch)
            return

        action = self._ask(self._witch, Action.WITCH_POTION, tuple(choices))
        if action == save:
            deaths.discard(victim)
            self._antidote_available = False
        elif action in poison_targets:
            deaths.add(poison_targets[action])
            self._poison_available = False
        self.events.for_player(self._witch, "witch_action", self._text(
            "Potion choice: {action}.", action=option_label(self._language, action)
        ))

    def _history(self, seat: str) -> tuple[Event, ...]:
        return self.events.visible_to(seat, self._roles[seat])

    def _show_updates(self, seat: str) -> None:
        # Interactive players can display updates before their next action request.
        observe = getattr(self._players[seat], "observe", None)
        if observe is not None:
            observe(self._history(seat))

    def _ask(self, seat: str, action: Action, options: tuple[str, ...] = ()) -> str:
        answer = self._players[seat].act(ActionRequest(action, seat, self._history(seat), options))
        if options and answer not in options:
            raise ValueError(f"{seat} returned an illegal choice for {action}.")
        return answer

    def _wolf_target(self) -> str:
        wolves = tuple(seat for seat in self._werewolves if seat in self._living)
        targets = tuple(seat for seat in self._living_seats() if seat not in wolves)
        if len(wolves) == 1:
            return self._ask(wolves[0], Action.WOLF_NOMINATION, targets)

        for round_number in (1, 2):
            for seat in wolves:
                speech = self._ask(seat, Action.WOLF_DISCUSSION)
                self.events.for_faction(Role.WEREWOLF, "wolf_chat", f"{seat}: {speech}")

            first, second = (
                self._ask(seat, Action.WOLF_NOMINATION, targets) for seat in wolves
            )
            self.events.for_faction(
                Role.WEREWOLF,
                "wolf_nominations",
                self._text(
                    "Night nominations, round {number}: {wolf1} chose {first}, {wolf2} chose {second}.",
                    number=round_number, wolf1=wolves[0], wolf2=wolves[1], first=first, second=second,
                ),
            )
            if first == second:
                return first

        return self._rng.choice((first, second))

    def _run_day(self) -> None:
        speakers = list(self._living_seats())
        self._rng.shuffle(speakers)
        for seat in speakers:
            speech = self._ask(seat, Action.SPEECH)
            self.events.public("speech", f"{seat}: {speech}")

        voters = self._living_seats()
        options = voters + (ABSTAIN,)
        votes = {seat: self._ask(seat, Action.VOTE, options) for seat in voters}
        ballot = ", ".join(f"{seat} -> {option_label(self._language, target)}" for seat, target in votes.items())
        self.events.public("votes", self._text("Votes: {ballot}.", ballot=ballot))

        totals = Counter(target for target in votes.values() if target != ABSTAIN)
        if not totals:
            self.events.public("vote_outcome", self._text("Everyone abstained. Nobody was eliminated."))
            return
        highest = max(totals.values())
        leaders = [seat for seat, count in totals.items() if count == highest]
        if len(leaders) != 1:
            self.events.public("vote_outcome", self._text("The vote tied. Nobody was eliminated."))
            return

        eliminated = leaders[0]
        self._living.remove(eliminated)
        self.events.public("vote_outcome", self._text("{seat} was voted out.", seat=eliminated))
        self._last_words(eliminated)

    def _last_words(self, seat: str) -> None:
        speech = self._ask(seat, Action.LAST_WORDS)
        self.events.public("last_words", self._text("{seat}'s last words: {speech}", seat=seat, speech=speech))

    def _living_seats(self) -> tuple[str, ...]:
        return tuple(seat for seat in self._seats if seat in self._living)

    def _winner(self) -> Winner | None:
        wolf_count = sum(seat in self._living for seat in self._werewolves)
        fox_alive = self._fox in self._living
        village_count = len(self._living) - wolf_count - fox_alive
        if wolf_count == 0:
            return Winner.FOX if fox_alive else Winner.VILLAGE
        if wolf_count >= village_count:
            return Winner.FOX if fox_alive else Winner.WEREWOLVES
        return None

    def _finish(self, winner: Winner, day: int) -> GameResult:
        self.events.public("result", self._text("Result: {winner} (Day {day}).", winner=self._text(winner), day=day))
        return GameResult(winner, day, self._seed)
