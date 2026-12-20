import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

WHITESPACE_PATTERN = re.compile(r"\s+")
PUNCTUATION_REPLACEMENTS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2011": "-",
        "\u00a0": " ",
    }
)
VARIATION_SPLIT_PATTERN = re.compile(r"[\n;|]+")
COLOR_KEYS = {
    "color",
    "colour",
    "color family",
    "colour family",
    "colors",
    "colours",
}


def normalize_header(value: Any) -> str:
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text).translate(PUNCTUATION_REPLACEMENTS)
    return WHITESPACE_PATTERN.sub(" ", text).strip().casefold()


def normalize_text(value: Any) -> str:
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text).translate(PUNCTUATION_REPLACEMENTS)
    text = re.sub(r"(?<=\w)[\"'](?=\w)", "", text)
    return WHITESPACE_PATTERN.sub(" ", text).strip().casefold()


def normalize_color(value: Any) -> str:
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text).translate(PUNCTUATION_REPLACEMENTS)
    return WHITESPACE_PATTERN.sub(" ", text).strip().casefold()


def identity_fingerprint(source_key: str, item_name: str, variation_text: str | None) -> str:
    payload = "\x1f".join(
        [source_key, normalize_text(item_name), normalize_text(variation_text or "")]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ParsedVariation:
    name: str | None
    value: str
    name_normalized: str | None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "name": self.name,
            "name_normalized": self.name_normalized,
            "value": self.value,
        }


@dataclass(frozen=True)
class ParsedVariationData:
    attributes: tuple[ParsedVariation, ...]
    color_values_raw: tuple[str, ...]
    color_values_normalized: tuple[str, ...]


def parse_variation_text(value: Any) -> ParsedVariationData:
    text = "" if value is None else str(value).strip()
    if not text:
        return ParsedVariationData((), (), ())

    attributes: list[ParsedVariation] = []
    colors_raw: list[str] = []
    colors_normalized: list[str] = []

    for segment in VARIATION_SPLIT_PATTERN.split(text):
        part = segment.strip()
        if not part:
            continue
        separator = ":" if ":" in part else "=" if "=" in part else None
        if separator is None:
            attributes.append(ParsedVariation(name=None, value=part, name_normalized=None))
            continue
        name, raw_value = part.split(separator, 1)
        name = name.strip()
        raw_value = raw_value.strip()
        if not name or not raw_value:
            attributes.append(ParsedVariation(name=None, value=part, name_normalized=None))
            continue
        normalized_name = normalize_header(name)
        attributes.append(
            ParsedVariation(
                name=name,
                value=raw_value,
                name_normalized=normalized_name,
            )
        )
        if normalized_name in COLOR_KEYS:
            normalized_color = normalize_color(raw_value)
            if normalized_color and normalized_color not in colors_normalized:
                colors_raw.append(raw_value)
                colors_normalized.append(normalized_color)

    return ParsedVariationData(
        tuple(attributes),
        tuple(colors_raw),
        tuple(colors_normalized),
    )
