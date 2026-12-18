import json
import unicodedata
from functools import cache
from pathlib import Path


class LocaleError(ValueError):
    pass


@cache
def load_catalog(language: str) -> dict[str, str]:
    if language == "en":
        return {}
    path = Path(__file__).resolve().parents[1] / ".locales" / f"{language}.json"
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise LocaleError(f"Could not load the local translation file .locales/{language}.json.") from None
    if not isinstance(catalog, dict) or not all(isinstance(text, str) for text in catalog.values()):
        raise LocaleError("Local translations must map English templates to strings.")
    return catalog


def contains_han(text: str) -> bool:
    return any(
        unicodedata.name(character, "").startswith(("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH"))
        for character in text
    )


def translate(language: str, template: str, **values) -> str:
    text = load_catalog(language).get(template, template)
    return text.format(**values)


def option_label(language: str, option: str) -> str:
    verb, _, target = option.partition(" ")
    if verb in ("Save", "Poison"):
        return translate(language, f"{verb} {{target}}", target=target)
    return translate(language, option)
