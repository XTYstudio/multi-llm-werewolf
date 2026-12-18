import json
import random
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
import yaml

import run_game
from werewolf.journal import GameJournal
from werewolf.models import GameUsage, ModelPlayer, OpenAICompatibleClient
from werewolf.players import ABSTAIN, PASS, Action, ActionRequest


KEY = "fake-test-key-4189"
BASE_URL = "https://openrouter.ai/api/v1"


def reply(model, content):
    return {
        "model": f"{model}-mock-version", "provider": "mock-host", "system_fingerprint": "fp-mock",
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20, "cost": 0.00001},
    }


class MockOpener:
    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def open(self, request, timeout):
        assert request.full_url == f"{BASE_URL}/chat/completions"
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == f"Bearer {KEY}"
        assert timeout == 30
        payload = json.loads(request.data)
        self.requests.append(payload)
        data = self.handler(payload)
        response = BytesIO(json.dumps(data, ensure_ascii=False).encode())
        response.status = 200
        return response


def entries(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_parse_retries_malformed_and_illegal_answers_then_accepts_valid_json(tmp_path):
    answers = iter(("not JSON", '{"reasoning":"brief", "vote":"Player 9"}',
                    '```json\n{"reasoning":"final rationale", "vote":"Player 3"}\n```'))
    opener = MockOpener(lambda payload: reply(payload["model"], next(answers)))
    with GameJournal(tmp_path, (KEY,)) as journal:
        usage = GameUsage(8)
        player = ModelPlayer(OpenAICompatibleClient(BASE_URL, KEY, opener=opener), "sample", 0.7,
                             "en", 384, usage, journal, random.Random(1))
        answer = player.act(ActionRequest(Action.VOTE, "Player 1", (), ("Player 3", ABSTAIN)))

    assert answer == "Player 3"
    assert usage.total_tokens == 60
    assert len(opener.requests) == 3
    assert "previous attempt failed" in opener.requests[1]["messages"][0]["content"]
    records = [record for record in entries(journal.path) if record["type"] == "api_response"]
    assert [record["error"] for record in records] == ["invalid_json", "invalid_action", None]
    assert records[-1]["reasoning_summary"] == "final rationale"
    assert records[-1]["model_reported"] == "sample-mock-version"


def test_format_errors_retry_twice_then_abstain(tmp_path):
    opener = MockOpener(lambda payload: reply(payload["model"], "broken"))
    with GameJournal(tmp_path, (KEY,)) as journal:
        usage = GameUsage(30)
        player = ModelPlayer(OpenAICompatibleClient(BASE_URL, KEY, opener=opener), "sample", 0.7,
                             "en", 384, usage, journal, random.Random(1))
        assert player.act(ActionRequest(Action.VOTE, "Player 1", (), ("Player 2", ABSTAIN))) == ABSTAIN

    assert len(opener.requests) == 3
    assert entries(journal.path)[-1]["reason"] == "invalid_json"


def test_english_game_keeps_chinese_model_speech_out_of_the_transcript(tmp_path):
    answers = iter(("\u6d4b\u8bd5", "I think Player 2 is suspicious."))
    opener = MockOpener(lambda payload: reply(payload["model"], json.dumps({
        "reasoning": "A short summary", "speech": next(answers),
    })))
    with GameJournal(tmp_path, (KEY,)) as journal:
        player = ModelPlayer(OpenAICompatibleClient(BASE_URL, KEY, opener=opener), "sample", 0.7,
                             "en", 384, GameUsage(3), journal, random.Random(1))
        speech = player.act(ActionRequest(Action.SPEECH, "Player 1", ()))

    assert speech == "I think Player 2 is suspicious."
    responses = [record for record in entries(journal.path) if record["type"] == "api_response"]
    assert [record["error"] for record in responses] == ["wrong_speech_language", None]


def test_output_cutoffs_are_logged_and_fallback_speech_is_marked_as_a_host_notice(tmp_path):
    def cutoff(payload):
        response = reply(payload["model"], None)
        response["choices"][0]["finish_reason"] = "length"
        response["usage"]["completion_tokens_details"] = {"reasoning_tokens": 2048}
        return response

    opener = MockOpener(cutoff)
    with GameJournal(tmp_path, (KEY,)) as journal:
        player = ModelPlayer(OpenAICompatibleClient(BASE_URL, KEY, opener=opener), "sample", 0.7,
                             "en", 2048, GameUsage(3), journal, random.Random(1))
        assert player.act(ActionRequest(Action.SPEECH, "Player 6", ())) == "[Host: No valid speech was received.]"

    records = entries(journal.path)
    assert [record["error"] for record in records if record["type"] == "api_response"] == ["output_limit"] * 3
    assert records[-1]["reason"] == "output_limit"


def test_reasoning_only_cutoff_with_reasoning_disabled_does_not_repeat_the_request(tmp_path):
    def cutoff(payload):
        response = reply(payload["model"], None)
        response["choices"][0]["finish_reason"] = "length"
        response["usage"].update(completion_tokens=512, completion_tokens_details={"reasoning_tokens": 512})
        return response

    opener = MockOpener(cutoff)
    with GameJournal(tmp_path, (KEY,)) as journal:
        usage = GameUsage(6)
        player = ModelPlayer(OpenAICompatibleClient(BASE_URL, KEY, opener=opener), "sample", 0.7,
                             "en", 512, usage, journal, random.Random(1), reasoning_enabled=False)
        assert player.act(ActionRequest(Action.VOTE, "Player 6", (), ("Player 1", ABSTAIN))) == ABSTAIN

    assert usage.calls == len(opener.requests) == 1
    assert entries(journal.path)[-2]["retry_skipped"] == "reasoning_consumed_output"


def test_transport_records_http_body_and_network_failure_without_credentials(tmp_path):
    errors = iter((HTTPError(f"{BASE_URL}/chat/completions", 429, "rate limited", {},
                             BytesIO(json.dumps({"error": f"echo {KEY}"}).encode())),
                   URLError(f"echo {KEY}")))

    def reject(_payload):
        raise next(errors)

    opener = MockOpener(reject)
    with GameJournal(tmp_path, (KEY,)) as journal:
        usage = GameUsage(2)
        player = ModelPlayer(OpenAICompatibleClient(BASE_URL, KEY, opener=opener), "sample", 0.7,
                             "en", 384, usage, journal, random.Random(1))
        assert player.act(ActionRequest(Action.WOLF_NOMINATION, "Player 1", (), ("Player 3",))) == "Player 3"

    assert usage.calls_without_usage == 2
    records = [record for record in entries(journal.path) if record["type"] == "api_response"]
    assert records[0]["status"] == 429
    assert records[0]["body"] == {"error": "echo [REDACTED]"}
    assert records[1]["status"] is None
    assert records[1]["error"] == "URLError"
    assert KEY not in journal.path.read_text()


def stub_provider(payload):
    prompt = json.loads(payload["messages"][1]["content"])
    options = prompt["legal_options"]
    field, value = "speech", f"Mock public speech {KEY}"
    if prompt["action"] == Action.VOTE:
        field, value = "vote", ABSTAIN
    elif prompt["action"] == Action.WITCH_POTION:
        field, value = "potion", PASS
    elif options:
        field, value = "target", options[0]
    return reply(payload["model"], json.dumps({field: value, "reasoning": f"PRIVATE_REASON {KEY}"}))


def make_config(tmp_path, original, change=None):
    config = yaml.safe_load(run_game.DEFAULT_CONFIG.with_name(original).read_text())
    if change is not None:
        change(config)
    path = tmp_path / original
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def simulate_client(monkeypatch, opener):
    def client(base_url, key, max_price):
        return OpenAICompatibleClient(base_url, key, max_price, opener=opener)

    monkeypatch.setattr(run_game, "OpenAICompatibleClient", client)


def test_full_game_with_five_simulated_models_preserves_information_boundaries(tmp_path, monkeypatch, capsys):
    path = make_config(tmp_path, "config.yaml", lambda config: config["seats"].__setitem__(0, {"type": "fake"}))
    (tmp_path / ".env").write_text(f"OPENROUTER_API_KEY={KEY}\n")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unused-shell-key")
    opener = MockOpener(stub_provider)
    simulate_client(monkeypatch, opener)
    assert run_game.main(["--live", "--config", str(path), "--seed", "42", "--log-dir", str(tmp_path)]) == 0

    log = next(tmp_path.glob("*.jsonl"))
    assert KEY not in log.read_text()
    output = capsys.readouterr().out
    assert KEY not in output and "PRIVATE_REASON" not in output
    assert "Result:" in output
    records = entries(log)
    final = records[-1]
    assert final["type"] == "game_result"
    assert records[0]["seed"] == 42
    assert final["usage"]["total_tokens"] == 20 * len(opener.requests)
    models = {record["body"]["model"] for record in records if record["type"] == "api_request"}
    assert models == {seat["model"] for seat in records[0]["seats"].values() if seat["type"] == "ai"}
    events = []
    for record in records:
        if record["type"] == "game_event":
            events.append(record["event"])
        if record["type"] != "api_request":
            continue
        payload = record["body"]
        assert payload["temperature"] == 0.7
        if payload["model"] == "moonshotai/kimi-k2.6":
            assert payload["max_tokens"] == 512
            assert payload["reasoning"] == {"enabled": False}
            assert payload["provider"] == {"require_parameters": True}
        else:
            assert payload["max_tokens"] == records[0]["config"]["max_tokens"]
            assert "reasoning" not in payload
        messages = json.dumps(payload["messages"], ensure_ascii=False)
        assert "PRIVATE_REASON" not in messages
        assert all(model not in messages for model in models)
        visible = json.loads(payload["messages"][1]["content"])["visible_history"]
        seat = record["seat"]
        wolves = ("Player 2", "Player 5")  # Seed 42
        expected = [event["text"] for event in events if event["visibility"] == "public"
                    or (event["visibility"] == "player" and event["audience"] == seat)
                    or (event["visibility"] == "faction" and seat in wolves)]
        assert visible == expected


def test_call_budget_is_shared_and_dry_run_never_reads_credentials(tmp_path, monkeypatch, capsys):
    def change(config):
        config["max_calls_per_game"] = 2
        config["seats"][0] = {"type": "fake"}

    path = make_config(tmp_path, "config.yaml", change)

    def forbidden(*args):
        pytest.fail("Dry run must never load a key or create an API client")

    with monkeypatch.context() as local:
        local.setattr(run_game, "OpenAICompatibleClient", forbidden)
        local.setattr(run_game, "load_keys", forbidden)
        assert run_game.main(["--dry-run", "--config", str(path), "--log-dir", str(tmp_path)]) == 0
    assert "API usage: 0 tokens (0 calls)." in capsys.readouterr().out

    (tmp_path / ".env").write_text(f"OPENROUTER_API_KEY={KEY}\n")
    opener = MockOpener(lambda payload: reply(payload["model"], "broken"))
    simulate_client(monkeypatch, opener)
    assert run_game.main(["--live", "--config", str(path), "--seed", "42", "--log-dir", str(tmp_path)]) == 0
    assert len(opener.requests) == 2
    logs = [entries(path) for path in tmp_path.glob("*.jsonl")]
    records = next(records for records in logs if records[0]["mode"] == "live")
    assert {record["seat"] for record in records if record["type"] == "fallback"} >= {"Player 2", "Player 5"}
    assert records[-1]["usage"]["calls"] == 2


def test_single_model_trial_uses_the_configured_price_filter(tmp_path, monkeypatch):
    path = make_config(tmp_path, "config.trial.yaml")
    (tmp_path / ".env").write_text(f"OPENROUTER_API_KEY={KEY}\n")
    opener = MockOpener(stub_provider)
    simulate_client(monkeypatch, opener)
    assert run_game.main(["--live", "--config", str(path), "--seed", "42", "--log-dir", str(tmp_path)]) == 0
    assert 0 < len(opener.requests) <= 12
    for payload in opener.requests:
        assert payload["model"] == "deepseek/deepseek-v4.1-flash-1214"
        assert payload["provider"] == {
            "require_parameters": True, "max_price": {"prompt": 0.3, "completion": 1.2, "request": 0},
        }


def test_live_requires_dotenv_even_when_a_shell_variable_exists(tmp_path, monkeypatch, capsys):
    path = make_config(tmp_path, "config.trial.yaml")
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    opener = MockOpener(stub_provider)
    simulate_client(monkeypatch, opener)

    with pytest.raises(SystemExit) as error:
        run_game.main(["--live", "--config", str(path), "--log-dir", str(tmp_path)])

    assert error.value.code == 2
    stderr = capsys.readouterr().err
    assert "requires a .env file" in stderr and KEY not in stderr
    assert not opener.requests


def test_strict_live_game_stops_without_fabricating_an_action(tmp_path, monkeypatch, capsys):
    path = make_config(tmp_path, "config.trial.yaml")
    (tmp_path / ".env").write_text(f"OPENROUTER_API_KEY={KEY}\n")
    opener = MockOpener(lambda payload: reply(payload["model"], "broken"))
    simulate_client(monkeypatch, opener)
    args = ["--live", "--strict-ai", "--config", str(path), "--seed", "42", "--log-dir", str(tmp_path)]
    assert run_game.main(args) == 2
    assert len(opener.requests) == 3
    records = entries(next(tmp_path.glob("*.jsonl")))
    assert records[0]["strict_ai"] is True
    assert not any(record["type"] in {"fallback", "game_result"} for record in records)
    assert records[-1]["type"] == "game_interrupted"
    assert records[-1]["reason"] == "invalid_json"
    assert "an AI action was unavailable" in capsys.readouterr().out


def test_nine_seat_config_uses_the_fox_rules_in_mock_model_requests(tmp_path, monkeypatch):
    def change(config):
        config["seats"][0] = {"type": "fake"}

    path = make_config(tmp_path, "config.nine.yaml", change)
    (tmp_path / ".env").write_text(f"OPENROUTER_API_KEY={KEY}\n")
    opener = MockOpener(stub_provider)
    simulate_client(monkeypatch, opener)
    assert run_game.main(["--live", "--strict-ai", "--config", str(path), "--seed", "42",
                          "--log-dir", str(tmp_path)]) == 0
    assert len({payload["model"] for payload in opener.requests}) == 5
    for payload in opener.requests:
        instructions = payload["messages"][0]["content"]
        assert "The Fox is a third faction" in instructions
        assert "Player 1 through Player 9" in instructions
        assert "temperature" not in payload
