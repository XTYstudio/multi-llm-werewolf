"""Run a balanced six-seat experiment. Paid requests require --live."""
import argparse
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from run_game import DEFAULT_CONFIG, play_game
from werewolf.config import ConfigError, SeatConfig, load_config, load_keys
from werewolf.game import SEATS, deal_roles
from werewolf.journal import GameJournal


def make_schedule(config, games, seed):
    models = [seat for seat in config.seats if seat.type == "ai"]
    if len(config.seats) != 6 or len(models) != 5 or len({m.model for m in models}) != 5:
        raise ValueError("Use a six-seat configuration with five distinct AI models and one human.")
    if not 1 <= games <= config.max_games:
        raise ValueError(f"Choose between 1 and {config.max_games} games.")

    rng = random.Random(seed)
    schedule = []
    while len(schedule) < games:
        # Each five-game block repeats one deal with all five model rotations.
        # Over six blocks every model receives the extra seat at each position once.
        extra_positions = list(range(6))
        rng.shuffle(extra_positions)
        role_deal = list(deal_roles(SEATS, rng).values())
        for extra in extra_positions:
            roles = role_deal.copy()
            roles.remove(role_deal[extra])
            rng.shuffle(roles)
            roles.insert(extra, role_deal[extra])
            rng.shuffle(models)
            positions = [i for i in range(6) if i != extra]
            rng.shuffle(positions)
            # Avoid putting two copies of one model on the wolf team together.
            partner = rng.choice([i for i in positions if roles[i] != roles[extra]])
            for offset in range(5):
                seats = [None] * 6
                for index, position in enumerate(positions):
                    seats[position] = models[(index + offset) % 5]
                seats[extra] = seats[partner]
                # Find a normal game seed that reproduces this exact deal.
                while True:
                    game_seed = rng.getrandbits(64)
                    if list(deal_roles(SEATS, random.Random(game_seed)).values()) == roles:
                        break
                schedule.append((game_seed, tuple(seats)))
                if len(schedule) == games:
                    return schedule


def run(config, games, seed, folder, live, keys, workers=1):
    schedule = make_schedule(config, games, seed)
    mode = "live" if live else "dry_run"
    plan = dict(mode=mode, seed=seed, config=asdict(config), games=[
        dict(seed=number, seats=[seat.model for seat in seats]) for number, seats in schedule
    ])
    manifest = folder / "schedule.json"
    data = json.dumps(plan, indent=2)
    if folder.exists():
        if not manifest.exists() or manifest.read_text() != data:
            raise ValueError("Batch directory does not match this schedule and mode.")
    else:
        folder.mkdir(parents=True, mode=0o700)
        manifest.write_text(data)
    print(f"Batch directory: {folder}", flush=True)
    def run_one(item):
        index, (number, seats) = item
        directory = folder / f"{index:02d}"
        previous = list(directory.glob("game-*.jsonl"))
        if previous:
            if len(previous) != 1:
                raise ValueError(f"Check multiple logs in {directory}.")
            path = previous[0]
        else:
            actual = seats if live else (SeatConfig("fake"),) * 6
            with GameJournal(directory, tuple(keys.values())) as journal:
                path = journal.path
                journal.write("batch_entry", batch_seed=seed, game=index, mode=mode)
                code = play_game(config, actual, keys, journal, number, "en", mode, strict_ai=True)
                if code:
                    print(f"Stopped at game {index}. Review the incomplete log before retrying.")
                    return None
        rows = path.read_text().splitlines()
        result = json.loads(rows[-1]) if rows else {}
        if result.get("type") != "game_result" or result["seed"] != number:
            raise ValueError(f"Check incomplete or mismatched log: {path}. No automatic replay.")
        return result

    winners = Counter()
    cost = 0.0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        items = list(enumerate(schedule, 1))
        active = [pool.submit(run_one, item) for item in items[:workers]]
        pending = iter(items[workers:])
        while active:
            result = active.pop(0).result()
            if result is None:
                return 2
            winners[result["winner"]] += 1
            cost += result["usage"]["reported_cost"]
            print(f"{mode}: {winners.total()}/{games} | {dict(winners)} | reported ${cost:.6f}", flush=True)
            item = next(pending, None)
            if item:
                active.append(pool.submit(run_one, item))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, help="Reuse the same directory to skip completed games.")
    parser.add_argument("--workers", type=int, choices=range(1, 11), default=1)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Use fake players (default).")
    mode.add_argument("--live", action="store_true", help="Call paid models.")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        keys = load_keys(args.config.with_name(".env"), config) if args.live else {}
        folder = args.output or Path("logs") / f"batch-{uuid4().hex}"
        return run(config, args.games, args.seed, folder, args.live, keys, args.workers)
    except (ConfigError, ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
