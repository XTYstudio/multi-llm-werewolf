import random
from collections.abc import Callable

import pytest

import werewolf.game as game_module
from werewolf.events import Event, Visibility
from werewolf.game import NINE_SEATS, SEATS, Game, Winner
from werewolf.players import ABSTAIN, PASS, Action, ActionRequest, FakePlayer, Player


# Seed 42 assigns the special roles to these seats.
SEED = 42
WOLVES = ("Player 2", "Player 5")
SEER = "Player 4"
WITCH = "Player 6"
NON_WOLVES = tuple(seat for seat in SEATS if seat not in WOLVES)


class RecordingFakePlayer(FakePlayer):
    def __init__(self, choose: Callable[[ActionRequest], str]) -> None:
        super().__init__(random.Random(0))
        self.requests: list[ActionRequest] = []
        self.observations: list[tuple[Event, ...]] = []
        self.choose = choose

    def act(self, request: ActionRequest) -> str:
        self.requests.append(request)
        if request.options:
            return self.choose(request)
        return super().act(request)

    def observe(self, history: tuple[Event, ...]) -> None:
        self.observations.append(history)


def choose_first_target_or_abstain(request: ActionRequest) -> str:
    if request.action == Action.VOTE:
        return ABSTAIN
    if request.action == Action.WITCH_POTION:
        return PASS
    return request.options[0]


def play_with_fakes(choose: Callable[[ActionRequest], str] = choose_first_target_or_abstain, *, seats=SEATS):
    fakes = {seat: RecordingFakePlayer(choose) for seat in seats}
    players: dict[str, Player] = dict(fakes)
    game = Game(players, seed=SEED)
    return game, game.run(), fakes


def test_same_seed_repeats_entire_fake_game():
    first_game, first_result, _ = play_with_fakes()
    second_game, second_result, _ = play_with_fakes()

    assert first_result == second_result
    assert first_game.events.events == second_game.events.events
    assert first_result.seed == SEED


def test_requests_hide_wolf_events_and_other_players_roles():
    game, _, fakes = play_with_fakes()

    special_roles = {WOLVES[0]: "Werewolf", WOLVES[1]: "Werewolf", SEER: "Seer", WITCH: "Witch"}
    for seat, fake in fakes.items():
        expected_role = special_roles.get(seat, "Villager")
        histories = [request.history for request in fake.requests] + fake.observations
        assert histories
        for history in histories:
            roles = [event for event in history if event.kind == "role"]
            assert len(roles) == 1
            assert roles[0].audience == seat
            assert roles[0].text == f"Your role is {expected_role}."
            if seat in NON_WOLVES:
                assert all(event.visibility != Visibility.FACTION for event in history)

    wolf_requests = fakes[WOLVES[1]].requests
    assert any(event.kind == "wolf_team" for event in wolf_requests[0].history)
    assert any(
        event.kind == "wolf_chat" and event.text.startswith(f"{WOLVES[0]}:")
        for event in wolf_requests[0].history
    )
    assert {event.kind for event in game.events.public_events()}.isdisjoint(
        {"role", "wolf_team", "wolf_chat", "wolf_nominations"}
    )


@pytest.mark.parametrize("agree_on_second_round", [True, False])
def test_wolf_disagreement_gets_one_more_round_then_chooses_a_nominee(agree_on_second_round):
    def choose(request: ActionRequest) -> str:
        if request.action != Action.WOLF_NOMINATION:
            return choose_first_target_or_abstain(request)
        if agree_on_second_round and any(
            event.kind == "wolf_nominations" for event in request.history
        ):
            return request.options[1]
        return request.options[WOLVES.index(request.seat)]

    game, _, fakes = play_with_fakes(choose)
    night_one_death = next(event for event in game.events.events if event.kind == "night_death")
    expected_seats = NON_WOLVES[1:2] if agree_on_second_round else NON_WOLVES[:2]
    assert night_one_death.text in {f"{seat} died overnight." for seat in expected_seats}

    for seat in WOLVES:
        requests = [
            request for request in fakes[seat].requests
            if {event.text for event in request.history if event.kind == "night"}
            == {"Night 1 begins."}
        ]
        assert [request.action for request in requests[:4]] == [
            Action.WOLF_DISCUSSION, Action.WOLF_NOMINATION,
            Action.WOLF_DISCUSSION, Action.WOLF_NOMINATION,
        ]
        assert requests[1].options == requests[3].options == NON_WOLVES
        assert any(event.kind == "wolf_nominations" for event in requests[2].history)


def test_unanimous_wolves_skip_second_round_and_first_night_has_last_words():
    game, result, _ = play_with_fakes()
    events = game.events.events
    first_day = next(index for index, event in enumerate(events) if event.kind == "day")

    assert [event.kind for event in events[:first_day]].count("wolf_chat") == 2
    assert [event.kind for event in events[:first_day]].count("wolf_nominations") == 1
    assert [event.text for event in events if event.kind == "night_death"] == [
        "Player 1 died overnight.", "Player 3 died overnight.",
    ]
    last_words = [event.text for event in events if event.kind == "last_words"]
    assert last_words == ["Player 1's last words: Review the votes carefully."]
    assert result.winner == Winner.WEREWOLVES
    assert result.days == 2


@pytest.mark.parametrize("tied", [True, False])
def test_votes_stay_hidden_until_everyone_voted_and_no_one_leaves(tied):
    tie_votes = {
        "Player 2": "Player 3", "Player 3": "Player 4", "Player 4": "Player 3",
        "Player 5": "Player 4", "Player 6": ABSTAIN,
    }

    def choose(request: ActionRequest) -> str:
        if tied and request.action == Action.VOTE:
            return tie_votes[request.seat]
        return choose_first_target_or_abstain(request)

    game, _, fakes = play_with_fakes(choose)
    for seat, fake in fakes.items():
        votes = [request for request in fake.requests if request.action == Action.VOTE]
        assert len(votes) == (0 if seat == "Player 1" else 1)
        for request in votes:
            assert all(event.kind != "votes" for event in request.history)
            assert request.options == SEATS[1:] + (ABSTAIN,)

    events = game.events.public_events()
    speeches = [event.text.split(":", 1)[0] for event in events if event.kind == "speech"]
    assert sorted(speeches) == list(SEATS[1:])
    expected_ballot = ", ".join(
        f"{seat} -> {tie_votes[seat] if tied else ABSTAIN}" for seat in SEATS[1:]
    )
    assert [event.text for event in events if event.kind == "votes"] == [f"Votes: {expected_ballot}."]
    outcome = next(event.text for event in events if event.kind == "vote_outcome")
    assert outcome == (
        "The vote tied. Nobody was eliminated." if tied
        else "Everyone abstained. Nobody was eliminated."
    )


def test_eliminated_wolves_get_last_words_and_village_wins():
    def choose(request: ActionRequest) -> str:
        if request.action == Action.VOTE:
            return next(seat for seat in WOLVES if seat in request.options)
        return choose_first_target_or_abstain(request)

    game, result, fakes = play_with_fakes(choose)

    assert result.winner == Winner.VILLAGE
    assert result.days == 2
    assert [event.text for event in game.events.public_events() if event.kind == "last_words"] == [
        "Player 1's last words: Review the votes carefully.",
        "Player 2's last words: Review the votes carefully.",
        "Player 5's last words: Review the votes carefully.",
    ]
    lone_wolf_requests = [
        request for request in fakes[WOLVES[1]].requests
        if any(event.text == "Night 2 begins." for event in request.history)
    ]
    assert lone_wolf_requests[0].action == Action.WOLF_NOMINATION
    assert Action.WOLF_DISCUSSION not in [request.action for request in lone_wolf_requests]


def test_day_limit_returns_draw_when_neither_side_has_won(monkeypatch):
    monkeypatch.setattr(game_module, "MAX_DAYS", 1)
    _, result, _ = play_with_fakes()

    assert result.winner == Winner.DRAW
    assert result.days == 1


def test_wolves_cannot_nominate_a_wolf():
    def choose(request: ActionRequest) -> str:
        return WOLVES[0]

    with pytest.raises(ValueError, match="illegal choice for Wolf nomination"):
        play_with_fakes(choose)


def test_night_order_and_private_information_reach_only_the_correct_players():
    actions = []

    def choose(request: ActionRequest) -> str:
        actions.append(request.action)
        if request.action == Action.SEER_INSPECTION:
            if Action.WITCH_POTION in actions:
                assert "Player 1" not in request.options
                return WITCH
            assert request.options == SEATS
            return WOLVES[0]
        return choose_first_target_or_abstain(request)

    game, _, fakes = play_with_fakes(choose)
    assert actions[:4] == [
        Action.WOLF_NOMINATION, Action.WOLF_NOMINATION,
        Action.SEER_INSPECTION, Action.WITCH_POTION,
    ]

    private_kinds = {
        "seer_result": SEER,
        "witch_target": WITCH,
        "witch_inventory": WITCH,
        "witch_action": WITCH,
    }
    for seat, fake in fakes.items():
        histories = [request.history for request in fake.requests] + fake.observations
        for history in histories:
            for event in history:
                if event.kind in private_kinds:
                    assert event.visibility == Visibility.PLAYER
                    assert private_kinds[event.kind] == event.audience == seat

    assert not {event.kind for event in game.events.public_events()}.intersection(private_kinds)
    seer_history = fakes[SEER].observations[-1]
    assert [event.text for event in seer_history if event.kind == "seer_result"] == [
        "Inspection: Player 2 is a werewolf.", "Inspection: Player 6 is not a werewolf.",
    ]
    witch_requests = [request for request in fakes[WITCH].requests if request.action == Action.WITCH_POTION]
    first_witch_history = witch_requests[0].history
    assert any(event.text == "The wolves targeted Player 1 tonight." for event in first_witch_history)
    assert any(event.text == "Potions remaining: antidote, poison." for event in first_witch_history)
    assert not any(event.kind == "night_death" for event in first_witch_history)


def test_witch_can_use_each_potion_once_and_gets_updates_after_using_both():
    potion_choices = iter(("Save Player 1", "Poison Player 2"))

    def choose(request: ActionRequest) -> str:
        if request.action == Action.WITCH_POTION:
            return next(potion_choices)
        return choose_first_target_or_abstain(request)

    game, _, fakes = play_with_fakes(choose)
    requests = [request for request in fakes[WITCH].requests if request.action == Action.WITCH_POTION]
    assert len(requests) == 2
    assert "Save Player 1" in requests[0].options
    assert "Save Player 1" not in requests[1].options
    assert any(event.text == "Potions remaining: poison." for event in requests[1].history)
    assert any(event.text == "Potions remaining: none." for event in fakes[WITCH].observations[0])

    events = game.events.public_events()
    assert [event.text for event in events if event.kind == "night_death"][:2] == [
        "Nobody died overnight.", "Player 1, Player 2 died overnight.",
    ]
    assert not any(event.kind == "last_words" for event in events)


def test_witch_cannot_save_herself_but_can_poison_before_night_deaths_resolve():
    def choose(request: ActionRequest) -> str:
        if request.action == Action.WOLF_NOMINATION:
            return WITCH if WITCH in request.options else request.options[0]
        if request.action == Action.WITCH_POTION:
            assert f"Save {WITCH}" not in request.options
            return "Poison Player 2"
        return choose_first_target_or_abstain(request)

    game, _, fakes = play_with_fakes(choose)
    assert [request.action for request in fakes[WITCH].requests] == [Action.WITCH_POTION, Action.LAST_WORDS]
    events = game.events.public_events()
    assert next(event.text for event in events if event.kind == "night_death") == (
        "Player 2, Player 6 died overnight."
    )
    assert [event.text for event in events if event.kind == "last_words"] == [
        "Player 2's last words: Review the votes carefully.",
        "Player 6's last words: Review the votes carefully.",
    ]


def test_poison_and_wolf_attack_on_the_same_player_count_as_one_death():
    def choose(request: ActionRequest) -> str:
        if request.action == Action.WITCH_POTION and "Poison Player 1" in request.options:
            return "Poison Player 1"
        return choose_first_target_or_abstain(request)

    game, _, fakes = play_with_fakes(choose)
    deaths = [event.text for event in game.events.public_events() if event.kind == "night_death"]
    assert deaths[0] == "Player 1 died overnight."
    requests = [request for request in fakes[WITCH].requests if request.action == Action.WITCH_POTION]
    assert requests[1].options == (PASS, "Save Player 3")


def test_witch_cannot_use_both_potions_on_the_same_night():
    def choose(request: ActionRequest) -> str:
        if request.action == Action.WITCH_POTION:
            return "Save Player 1, Poison Player 2"
        return choose_first_target_or_abstain(request)

    with pytest.raises(ValueError, match="illegal choice for Witch potion"):
        play_with_fakes(choose)


NINE_FOX = "Player 5"  # Nine-seat game with seed 42.


def test_fox_survives_the_wolf_attack_and_only_witch_gets_the_target(monkeypatch):
    monkeypatch.setattr(game_module, "MAX_DAYS", 1)

    def choose(request: ActionRequest) -> str:
        if request.action == Action.WOLF_NOMINATION:
            return NINE_FOX
        return choose_first_target_or_abstain(request)

    game, result, fakes = play_with_fakes(choose, seats=NINE_SEATS)
    assert result.winner == Winner.DRAW
    assert [event.text for event in game.events.public_events() if event.kind == "night_death"] == [
        "Nobody died overnight."
    ]
    assert Action.VOTE in [request.action for request in fakes[NINE_FOX].requests]
    for seat, fake in fakes.items():
        for request in fake.requests:
            for event in request.history:
                if event.kind == "role" and event.text == "Your role is Fox.":
                    assert seat == NINE_FOX
                if event.kind == "witch_target":
                    assert seat == "Player 7" and event.text == "The wolves targeted Player 5 tonight."


@pytest.mark.parametrize("method", ["inspect", "poison", "vote"])
def test_fox_dies_from_inspection_poison_or_a_vote(method):
    def choose(request: ActionRequest) -> str:
        if method == "inspect" and request.action == Action.SEER_INSPECTION and NINE_FOX in request.options:
            return NINE_FOX
        if method == "poison" and request.action == Action.WITCH_POTION and f"Poison {NINE_FOX}" in request.options:
            return f"Poison {NINE_FOX}"
        if method == "vote" and request.action == Action.VOTE and NINE_FOX in request.options:
            return NINE_FOX
        return choose_first_target_or_abstain(request)

    game, result, fakes = play_with_fakes(choose, seats=NINE_SEATS)
    assert result.winner != Winner.FOX
    deaths = game.events.public_events()
    if method == "vote":
        assert any(event.text == "Player 5 was voted out." for event in deaths)
    else:
        assert any(event.text == "Player 1, Player 5 died overnight." for event in deaths)
    if method == "inspect":
        assert any(event.text == "Inspection: Player 5 is not a werewolf."
                   for event in fakes["Player 4"].observations[0])
    assert [request.action for request in fakes[NINE_FOX].requests].count(Action.LAST_WORDS) == 1


@pytest.mark.parametrize("remove_wolves", [True, False])
def test_live_fox_replaces_village_or_wolves_when_their_win_condition_is_met(remove_wolves):
    def choose(request: ActionRequest) -> str:
        if remove_wolves and request.action == Action.VOTE:
            return next(seat for seat in ("Player 8", "Player 9") if seat in request.options)
        if request.action == Action.WOLF_NOMINATION:
            return next(seat for seat in request.options if seat != NINE_FOX)
        return choose_first_target_or_abstain(request)

    _, result, _ = play_with_fakes(choose, seats=NINE_SEATS)
    assert result.winner == Winner.FOX
    assert result.days == (2 if remove_wolves else 4)


def test_fox_and_last_wolf_dying_the_same_night_leaves_a_village_win():
    def choose(request: ActionRequest) -> str:
        second_night = any(event.text == "Night 2 begins." for event in request.history)
        if request.action == Action.VOTE:
            return "Player 8"
        if second_night and request.action == Action.SEER_INSPECTION:
            return NINE_FOX
        if second_night and request.action == Action.WITCH_POTION:
            return "Poison Player 9"
        return choose_first_target_or_abstain(request)

    game, result, _ = play_with_fakes(choose, seats=NINE_SEATS)
    assert result.winner == Winner.VILLAGE and result.days == 2
    assert any(event.text == "Player 2, Player 5, Player 9 died overnight."
               for event in game.events.public_events())
