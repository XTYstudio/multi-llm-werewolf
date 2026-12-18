import argparse
import random
import secrets
import sys
from dataclasses import asdict
from pathlib import Path

from werewolf.config import ConfigError, GameConfig, SeatConfig, load_config, load_keys
from werewolf.events import EventLog
from werewolf.game import SEAT_LAYOUTS, Game
from werewolf.journal import GameJournal
from werewolf.localization import LocaleError, load_catalog, translate
from werewolf.models import AIActionUnavailable, GameUsage, ModelPlayer, OpenAICompatibleClient
from werewolf.players import FakePlayer, HumanPlayer, Player


DEFAULT_CONFIG = Path(__file__).with_name("config.yaml")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Play a six- or nine-player game of Werewolf.")
    parser.add_argument("--seed", type=int, help="Random seed (generated if omitted).")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to the YAML configuration.")
    parser.add_argument("--log-dir", type=Path, default=Path("logs"), help="Directory for JSONL game logs.")
    parser.add_argument("--language", choices=("zh", "en"), help="Override game_language for this game.")
    parser.add_argument("--strict-ai", action="store_true", help="Stop if an AI action cannot be completed.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--human-seat", type=int, help="Your seat (default: 1)."
    )
    mode.add_argument("--dry-run", action="store_true", help="Use fake players at every configured seat.")
    mode.add_argument("--live", action="store_true", help="Use the configured seats and call paid APIs.")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        language = args.language or config.game_language
        load_catalog(language)
        keys = load_keys(args.config.with_name(".env"), config) if args.live else {}
    except (ConfigError, LocaleError) as error:
        parser.error(str(error))

    seat_count = len(config.seats)
    if args.human_seat is not None and not 1 <= args.human_seat <= seat_count:
        parser.error(f"The human seat must be between 1 and {seat_count} for this configuration.")
    if args.live:
        seats = config.seats
        mode_name = "live"
    elif args.dry_run:
        seats = (SeatConfig("fake"),) * seat_count
        mode_name = "dry_run"
    else:
        human_index = (args.human_seat or 1) - 1
        seats = tuple(SeatConfig("human" if i == human_index else "fake") for i in range(seat_count))
        mode_name = "local"

    seed = args.seed if args.seed is not None else secrets.randbits(32)
    try:
        with GameJournal(args.log_dir, tuple(keys.values())) as journal:
            return play_game(config, seats, keys, journal, seed, language, mode_name, strict_ai=args.strict_ai)
    except OSError:
        print("Could not write the game log.", file=sys.stderr)
        return 1


def play_game(config: GameConfig, seats: tuple[SeatConfig, ...], keys: dict[str, str],
              journal: GameJournal, seed: int, language: str, mode: str, *, strict_ai: bool = False) -> int:
    def text(template: str, **values) -> str:
        return translate(language, template, **values)

    usage = GameUsage(config.max_calls_per_game)
    seat_names = SEAT_LAYOUTS[len(seats)]
    journal.write(
        "game_start", seed=seed, mode=mode, game_language=language, config=asdict(config),
        seats={seat: asdict(settings) for seat, settings in zip(seat_names, seats, strict=True)},
        python_version=sys.version.split()[0], strict_ai=strict_ai,
    )
    clients = {
        provider: OpenAICompatibleClient(
            config.providers[provider].base_url, key, config.providers[provider].max_price
        )
        for provider, key in keys.items()
    }
    if mode == "dry_run":
        print(text("Mode: six fake players" if len(seats) == 6 else "Mode: nine fake players"))
    if mode == "live":
        print(text("Mode: live model game"))
    players: dict[str, Player] = {}
    human = None
    for seat, settings in zip(seat_names, seats, strict=True):
        rng = random.Random(f"{seed}:{seat}")
        if settings.type == "ai":
            max_tokens = min(config.max_tokens, settings.max_tokens or config.max_tokens)
            players[seat] = ModelPlayer(
                clients[settings.provider], settings.model, settings.temperature,
                language, max_tokens, usage, journal, rng, reasoning_enabled=settings.reasoning_enabled,
                allow_fallback=not strict_ai, seat_count=len(seats),
            )
        elif settings.type == "human":
            human = HumanPlayer(language, journal.redact_text)
            players[seat] = human
            print(text("Your seat: {seat}", seat=seat))
        else:
            players[seat] = FakePlayer(rng, language)

    events = EventLog(lambda event: journal.write("game_event", event=asdict(event)))
    game = Game(players, seed, language=language, events=events)
    try:
        result = game.run()
    except (EOFError, KeyboardInterrupt):
        journal.write("game_interrupted", usage=usage.snapshot())
        print("\n" + text("Game ended before completion."))
        code = 130
    except AIActionUnavailable as error:
        journal.write("game_interrupted", reason=error.reason, seat=error.seat, action=error.action,
                      usage=usage.snapshot())
        print("\n" + text("Game stopped because an AI action was unavailable ({reason}).", reason=error.reason))
        code = 2
    else:
        journal.write("game_result", **asdict(result), usage=usage.snapshot())
        seen = human.seen_public_events if human is not None else 0
        print("\n" + text("Public events:"))
        for event in game.events.public_events()[seen:]:
            print(event.text)
        code = 0

    print(text("Seed: {seed}", seed=seed))
    print(text("API usage: {total} tokens ({calls} calls).", total=usage.total_tokens, calls=usage.calls))
    if usage.calls_without_usage:
        print(text("Calls without reported token totals: {count}.", count=usage.calls_without_usage))
    if usage.calls_with_cost:
        print(text("Provider-reported cost: ${cost:.4f} ({count}/{calls} calls).",
                   cost=usage.reported_cost, count=usage.calls_with_cost, calls=usage.calls))
    print(text("Game log: {path}", path=journal.redact_text(str(journal.path))))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
