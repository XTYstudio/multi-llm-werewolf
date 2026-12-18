import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from dotenv import dotenv_values

from .game import SEAT_LAYOUTS


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    api_key_env: str
    max_price: dict[str, float] | None = None


@dataclass(frozen=True)
class SeatConfig:
    type: str
    provider: str | None = None
    model: str | None = None
    temperature: float | None = None
    reasoning_enabled: bool | None = None
    max_tokens: int | None = None


@dataclass(frozen=True)
class GameConfig:
    game_language: str
    max_tokens: int
    max_calls_per_game: int
    max_games: int
    providers: dict[str, ProviderConfig]
    seats: tuple[SeatConfig, ...]


def _require_keys(value, keys: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        raise ConfigError(f"{label} must have these fields: {', '.join(sorted(keys))}.")
    return value


def _positive_int(value, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ConfigError(f"{label} must be a positive integer.")
    return value


def load_config(path: Path) -> GameConfig:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        raise ConfigError("Could not read the YAML configuration.") from None
    data = _require_keys(
        data, {"game_language", "max_tokens", "max_calls_per_game", "max_games", "providers", "seats"},
        "Configuration",
    )
    if data["game_language"] not in ("zh", "en"):
        raise ConfigError("game_language must be zh or en.")
    if not isinstance(data["providers"], dict):
        raise ConfigError("providers must be a mapping.")

    providers = {}
    for name, provider in data["providers"].items():
        required = {"base_url", "api_key_env"}
        if not isinstance(provider, dict) or not required <= set(provider) <= required | {"max_price"}:
            raise ConfigError("Providers require base_url and api_key_env, with optional max_price.")
        base_url, key_name = provider["base_url"], provider["api_key_env"]
        if not isinstance(name, str) or not isinstance(base_url, str) or not isinstance(key_name, str):
            raise ConfigError("Provider names, URLs, and API key variable names must be strings.")
        try:
            url = urlsplit(base_url)
            valid_url = (
                url.scheme == "https" and url.hostname and url.username is None
                and not url.query and not url.fragment and not any(char.isspace() for char in base_url)
            )
            url.port  # Validate an explicitly configured port.
        except ValueError:
            valid_url = False
        if not valid_url or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", key_name):
            raise ConfigError("Use an HTTPS base URL and an API key variable name for each provider.")
        max_price = provider.get("max_price")
        if max_price is not None:
            max_price = _require_keys(max_price, {"prompt", "completion", "request"}, "max_price")
            if url.hostname != "openrouter.ai" or any(
                type(price) not in (int, float) or not 0 <= price < float("inf") for price in max_price.values()
            ):
                raise ConfigError("max_price requires OpenRouter and finite, non-negative rates.")
        providers[name] = ProviderConfig(base_url.rstrip("/"), key_name, max_price)

    if not isinstance(data["seats"], list) or len(data["seats"]) not in SEAT_LAYOUTS:
        raise ConfigError("seats must list six or nine seats in order.")
    seats = []
    for seat in data["seats"]:
        kind = seat.get("type") if isinstance(seat, dict) else None
        if kind in ("human", "fake"):
            _require_keys(seat, {"type"}, "Human or fake seat")
            seats.append(SeatConfig(kind))
        elif kind == "ai":
            required = {"type", "provider", "model", "temperature"}
            if not required <= set(seat) <= required | {"reasoning_enabled", "max_tokens"}:
                raise ConfigError("AI seats require provider, model, and temperature, with optional reasoning_enabled and max_tokens.")
            provider, model, temperature = seat["provider"], seat["model"], seat["temperature"]
            if not isinstance(provider, str) or provider not in providers:
                raise ConfigError("Every AI seat needs a configured provider.")
            if not isinstance(model, str) or not model.strip():
                raise ConfigError("Every AI seat needs a model name.")
            if temperature is not None and (type(temperature) not in (int, float) or not 0 <= temperature <= 2):
                raise ConfigError("temperature must be null or a number from 0 to 2.")
            reasoning_enabled = seat.get("reasoning_enabled")
            if "reasoning_enabled" in seat and (
                type(reasoning_enabled) is not bool or urlsplit(providers[provider].base_url).hostname != "openrouter.ai"
            ):
                raise ConfigError("reasoning_enabled must be true or false and requires OpenRouter.")
            seat_max_tokens = _positive_int(seat["max_tokens"], "Seat max_tokens") if "max_tokens" in seat else None
            seats.append(SeatConfig(kind, provider, model, temperature, reasoning_enabled, seat_max_tokens))
        else:
            raise ConfigError("Seat type must be human, ai, or fake.")
    if sum(seat.type == "human" for seat in seats) > 1:
        raise ConfigError("A terminal game supports at most one human seat.")

    return GameConfig(
        data["game_language"], _positive_int(data["max_tokens"], "max_tokens"),
        _positive_int(data["max_calls_per_game"], "max_calls_per_game"),
        _positive_int(data["max_games"], "max_games"), providers, tuple(seats),
    )


def load_keys(path: Path, config: GameConfig) -> dict[str, str]:
    if not path.is_file():
        raise ConfigError("Live mode requires a .env file next to the YAML configuration.")
    try:
        with path.open(encoding="utf-8") as file:
            values = dotenv_values(stream=file, interpolate=False)
    except (OSError, UnicodeError):
        raise ConfigError("Could not read .env.") from None

    keys = {}
    for seat in config.seats:
        if seat.provider is None:
            continue
        variable = config.providers[seat.provider].api_key_env
        value = values.get(variable)
        if not value or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", value):
            raise ConfigError(f"Set a valid {variable} in .env.")
        keys[seat.provider] = value
    return keys
