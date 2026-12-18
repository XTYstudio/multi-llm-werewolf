"""Build English summary tables from the 30-game English batch journal."""
import argparse
import csv
import json
import random
import re
from collections import defaultdict
from pathlib import Path
from statistics import quantiles

from werewolf.events import Role
from werewolf.game import SEATS

ROLES = (Role.WEREWOLF, Role.VILLAGER, Role.SEER, Role.WITCH)
MODELS = {
    "openai/gpt-5.4-mini": "GPT-5.4 Mini",
    "anthropic/claude-haiku-5.5": "Claude Haiku 5.5",
    "google/gemini-3.1-flash-lite": "Gemini 3.1 Flash Lite",
    "deepseek/deepseek-v4.1-flash-1214": "DeepSeek V4.1 Flash",
    "moonshotai/kimi-k2.6": "Kimi K2.6",
}
BLOCKS = 6
GAMES_PER_BLOCK = 5


def read_game(path, planned, number):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    batch, start, result = rows[0], rows[1], rows[-1]
    models = {seat: start["seats"][seat]["model"] for seat in SEATS}
    if (batch["type"] != "batch_entry" or batch["game"] != number
            or start["mode"] != "live" or start["game_language"] != "en"
            or result["type"] != "game_result"
            or result["seed"] != start["seed"] or start["seed"] != planned["seed"]
            or list(models.values()) != planned["seats"]
            or any(row["type"] == "fallback" for row in rows)):
        raise ValueError(f"Unexpected match log: {path}")

    roles = {}
    exits = {}
    votes = []
    day = 0
    for row in rows:
        if row["type"] != "game_event":
            continue
        event = row["event"]
        kind, text = event["kind"], event["text"]
        if kind == "role":
            roles[event["audience"]] = Role(text.removeprefix("Your role is ").removesuffix("."))
        elif kind == "day":
            day = int(re.fullmatch(r"Day (\d+) begins\.", text)[1])
        elif kind == "night_death" and text != "Nobody died overnight.":
            for seat in text.removesuffix(" died overnight.").split(", "):
                if seat not in SEATS or seat in exits:
                    raise ValueError(f"Invalid overnight death: {text}")
                exits[seat] = day
        elif kind == "vote_outcome" and text.endswith(" was voted out."):
            seat = text.removesuffix(" was voted out.")
            if seat not in SEATS or seat in exits:
                raise ValueError(f"Invalid elimination: {text}")
            exits[seat] = day
        elif kind == "votes":
            ballot = dict(pair.split(" -> ") for pair in text.removeprefix("Votes: ").removesuffix(".").split(", "))
            living = set(SEATS) - exits.keys()
            if set(ballot) != living or set(ballot.values()) - living - {"Abstain"}:
                raise ValueError(f"Invalid ballot: {text}")
            votes.extend(ballot.items())

    if set(roles) != set(SEATS) or day != result["days"]:
        raise ValueError(f"Missing roles or final day: {path}")
    observations = []
    for seat, role in roles.items():
        model = models[seat]
        team = "Werewolves" if role == Role.WEREWOLF else "Village"
        observations.append(("win", model, role, int(result["winner"] == team), 1))
        if role == Role.WEREWOLF:
            observations.append(("survival", model, "", exits.get(seat, day), 1))
            observations.append(("alive_at_finish", model, "", int(seat not in exits), 1))
    for seat, target in votes:
        if roles[seat] != Role.WEREWOLF:
            hit = int(roles.get(target) == Role.WEREWOLF)
            observations.append(("vote", models[seat], "", hit, int(target != "Abstain")))
            observations.append(("all_ballots", models[seat], "", hit, 1))
    return observations


def summarize(trials, draws):
    numerator = sum(item[0] for item in trials)
    denominator = sum(item[1] for item in trials)
    if not denominator:
        return numerator, denominator, "", "", ""
    estimates = []
    for sample in draws:
        sample_denominator = sum(trials[index][1] for index in sample)
        if sample_denominator:
            estimates.append(sum(trials[index][0] for index in sample) / sample_denominator)
    limits = quantiles(estimates, n=40, method="inclusive") if len(estimates) >= 2 else None
    return (numerator, denominator, numerator / denominator,
            limits[0] if limits else "", limits[-1] if limits else "")


def analyze(batch, output):
    schedule = json.loads((batch / "schedule.json").read_text(encoding="utf-8"))
    if schedule["mode"] != "live" or len(schedule["games"]) != BLOCKS * GAMES_PER_BLOCK:
        raise ValueError("Expected a completed 30-game live batch.")
    totals = defaultdict(lambda: [[0, 0] for _ in range(BLOCKS)])
    for number, planned in enumerate(schedule["games"], 1):
        path, = (batch / f"{number:02}").glob("game-*.jsonl")
        block = (number - 1) // GAMES_PER_BLOCK
        for metric, model, role, numerator, denominator in read_game(path, planned, number):
            pair = totals[metric, model, role][block]
            pair[0] += numerator
            pair[1] += denominator

    rng = random.Random(42)
    draws = [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(20_000)]
    output.mkdir(parents=True, exist_ok=True)
    tables = [
        ("role-win-rates.csv", ["Model", "Role", "Wins", "Seats", "Win Rate", "95% CI Low", "95% CI High"]),
        ("village-voting.csv", ["Model", "Wolf Votes", "Non-abstaining Ballots", "Hit Rate",
                                "95% CI Low", "95% CI High", "All Ballots", "Abstentions",
                                "Hit Rate Including Abstentions", "95% CI Low Including Abstentions",
                                "95% CI High Including Abstentions"]),
        ("wolf-survival.csv", ["Model", "Total Observed Days", "Wolf Seats", "Mean Observed Day",
                               "95% CI Low", "95% CI High", "Alive at Game End"]),
    ]
    wins, voting, survival = [], [], []
    for model, label in MODELS.items():
        for role in ROLES:
            wins.append((label, role, *summarize(totals["win", model, role], draws)))
        vote = summarize(totals["vote", model, ""], draws)
        _, ballots, rate, low, high = summarize(totals["all_ballots", model, ""], draws)
        voting.append((label, *vote, ballots, ballots - vote[1], rate, low, high))
        alive = sum(pair[0] for pair in totals["alive_at_finish", model, ""])
        survival.append((label, *summarize(totals["survival", model, ""], draws), alive))

    for (filename, header), data in zip(tables, (wins, voting, survival), strict=True):
        with (output / filename).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows([[round(value, 6) if isinstance(value, float) else value for value in row]
                              for row in data])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="Directory containing the schedule and match journals.")
    parser.add_argument("--output", type=Path, default=Path("analysis"))
    args = parser.parse_args()
    analyze(args.batch, args.output)
