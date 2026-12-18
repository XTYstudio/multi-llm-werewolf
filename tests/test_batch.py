import json
import random
from collections import Counter

import pytest

from run_batch import DEFAULT_CONFIG, SEATS, deal_roles, load_config, main, make_schedule


def test_rotation():
    config = load_config(DEFAULT_CONFIG)
    schedule = make_schedule(config, 30, 42)
    assert schedule == make_schedule(config, 30, 42)
    assert len({seed for seed, _ in schedule}) == 30
    counts = Counter()
    positions = Counter()
    for seed, players in schedule:
        roles = deal_roles(SEATS, random.Random(seed))
        assert set(players) == set(config.seats[1:])
        for seat, model in zip(SEATS, players):
            counts[model, roles[seat]] += 1
            positions[model, seat] += 1
        assert len({model for seat, model in zip(SEATS, players) if roles[seat] == "Werewolf"}) == 2
    for model in config.seats[1:]:
        assert [counts[model, r] for r in ("Werewolf", "Villager", "Seer", "Witch")] == [12, 12, 6, 6]
        assert all(positions[model, seat] == 6 for seat in SEATS)


def test_safe_default_and_resume(tmp_path, monkeypatch):
    monkeypatch.setattr("run_batch.load_keys", lambda *args: pytest.fail("Unexpected key access"))
    args = ["--output", str(tmp_path / "batch"), "--games", "2"]
    assert main(args) == 0
    files = list(tmp_path.rglob("*.jsonl"))
    assert len(files) == 2
    for path in files:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert rows[-1]["usage"]["calls"] == 0
        assert all(s["type"] == "fake" for s in rows[1]["seats"].values())
    assert main(args) == 0
    assert set(tmp_path.rglob("*.jsonl")) == set(files)
    files[0].write_text("")
    with pytest.raises(SystemExit):
        main(args)
    with pytest.raises(SystemExit):
        main(args + ["--seed", "123"])


@pytest.mark.parametrize("games", [0, 31])
def test_batch_limit(games):
    with pytest.raises(ValueError):
        make_schedule(load_config(DEFAULT_CONFIG), games, 1)
