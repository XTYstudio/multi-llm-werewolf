from run_game import main


def test_dry_run_is_repeatable_and_has_only_public_events(capsys, monkeypatch, tmp_path):
    def unexpected_input(_prompt: str) -> str:
        raise AssertionError("The all-fake mode must not request input.")

    monkeypatch.setattr("builtins.input", unexpected_input)
    args = ["--dry-run", "--seed", "42", "--language", "en", "--log-dir", str(tmp_path)]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert main(args) == 0

    assert capsys.readouterr().out.splitlines()[:-1] == first.splitlines()[:-1]
    assert len(list(tmp_path.glob("*.jsonl"))) == 2
    assert "Mode: six fake players" in first
    assert "Result: " in first
    assert "Your role is" not in first
    assert "Let's compare our nominations." not in first
    assert "Inspection:" not in first
    assert "Potions remaining:" not in first


def test_human_seat_uses_filtered_history_and_accepts_keyboard_choices(capsys, monkeypatch, tmp_path):
    def simulated_input(prompt: str) -> str:
        if prompt.startswith("Choose"):
            return "1"
        return "I am listening."

    monkeypatch.setattr("builtins.input", simulated_input)
    assert main(["--human-seat", "1", "--seed", "42", "--language", "en", "--log-dir", str(tmp_path)]) == 0
    output = capsys.readouterr().out

    assert "Your seat: Player 1" in output
    assert "[Private] Your role is Villager." in output
    assert "I am listening." in output
    assert "Your role is Werewolf." not in output
    assert "Let's compare our nominations." not in output
    assert "Inspection:" not in output
    assert "Potions remaining:" not in output
    assert "Result: " in output
    assert "Seed: 42\nAPI usage: 0 tokens (0 calls)." in output


def test_human_seer_sees_the_result_immediately_and_witch_info_stays_private(capsys, monkeypatch, tmp_path):
    def simulated_input(prompt: str) -> str:
        return "2" if prompt.startswith("Choose") else "I am listening."

    monkeypatch.setattr("builtins.input", simulated_input)
    assert main(["--human-seat", "4", "--seed", "42", "--language", "en", "--log-dir", str(tmp_path)]) == 0
    output = capsys.readouterr().out

    assert "[Private] Your role is Seer." in output
    assert output.index("[Private] Inspection: Player 2 is a werewolf.") < output.index("Day 1 begins.")
    assert "Potions remaining:" not in output
    assert "The wolves targeted" not in output


def test_default_game_records_the_english_relay_of_a_human_speech(capsys, monkeypatch, tmp_path):
    translated = "I would like to hear why Player 5 voted that way."
    speeches = iter(("\u6d4b\u8bd5", translated))

    def simulated_input(prompt: str) -> str:
        return "1" if prompt.startswith("Choose") else next(speeches, translated)

    monkeypatch.setattr("builtins.input", simulated_input)
    assert main(["--human-seat", "1", "--seed", "42", "--log-dir", str(tmp_path)]) == 0
    assert "Enter your message in English for this game." in capsys.readouterr().out
    journal = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert translated in journal
    assert "\u6d4b\u8bd5" not in journal
