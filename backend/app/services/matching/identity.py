import re
import unicodedata

WHITESPACE_RE = re.compile(r"\s+")
PUNCT_RE = re.compile(r"[^\w\s./+-]+")


def normalize_variation_value(value: str) -> str:
    """Normalize variation/color values using only NFKC, trim, collapse whitespace, casefold."""
    text = unicodedata.normalize("NFKC", value)
    return WHITESPACE_RE.sub(" ", text).strip().casefold()


def normalize_title(value: str) -> str:
    """Normalize Daraz product title while preserving model numbers, sizes, and units."""
    text = unicodedata.normalize("NFKC", value).casefold()
    text = PUNCT_RE.sub(" ", text)
    return WHITESPACE_RE.sub(" ", text).strip()


def build_daraz_identity_key(title: str, variation_key: str | None) -> str:
    """Build product identity; inventory source is a separate mapping scope dimension."""
    norm_title = normalize_title(title)
    norm_var = (variation_key or "").strip()
    return f"title:{norm_title}|variation:{norm_var}"
