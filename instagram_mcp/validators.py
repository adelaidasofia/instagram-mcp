"""INPUT rail for instagram-mcp.

Every tool validates its inputs through this module BEFORE any Graph API call,
per the MCP Build Runbook §"INPUT rail" + llm-rails-taxonomy.md §INPUT stage.

Validation is deliberately strict + allocation-free: it raises ValidationError
(mapped to error_class="validation" by audit.classify_error) rather than letting
a malformed id reach graph.facebook.com and bounce back as an opaque OAuthException.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from typing import Any
from urllib.parse import urlparse

# Instagram caption hard limit (Meta-documented).
CAPTION_MAX = 2200
# Instagram allows up to 30 hashtags per post; we cap-validate the count elsewhere.
HASHTAG_MAX_LEN = 100

_GRAPH_ID_RE = re.compile(r"^[0-9A-Za-z_]{1,64}$")
_NUMERIC_ID_RE = re.compile(r"^[0-9]{1,32}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,62}[a-z0-9]$")
_ACCOUNT_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-.]{0,62}$")


class ValidationError(ValueError):
    """Raised when a tool input fails the INPUT rail. Maps to error_class=validation."""


def truncate(text: Any, limit: int = 200) -> str:
    """Shorten a string for the audit io field (never the real payload)."""
    s = str(text)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def validate_ig_user_id(value: str, *, field: str = "ig_user_id") -> str:
    """An Instagram Business/Creator account id is a numeric Graph node id."""
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip()
    if not _NUMERIC_ID_RE.match(v):
        raise ValidationError(f"{field} must be a numeric Instagram account id (got {truncate(v, 40)!r})")
    return v


def validate_graph_id(value: str, *, field: str = "id") -> str:
    """A generic Graph object id (media / comment / container / page)."""
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip()
    if not _GRAPH_ID_RE.match(v):
        raise ValidationError(f"{field} must be a Graph object id (alphanumeric/underscore, <=64; got {truncate(v, 40)!r})")
    return v


def validate_caption(value: str | None, *, field: str = "caption") -> str | None:
    """Instagram caption: <= 2200 chars. None passes through (caption is optional)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    if len(value) > CAPTION_MAX:
        raise ValidationError(f"{field} exceeds Instagram's {CAPTION_MAX}-char limit (got {len(value)})")
    return value


# Unicode categories accepted in a hashtag: letters (Lu, Ll, Lt, Lm, Lo), non-spacing and
# spacing combining marks (Mn, Mc) and decimal digits (Nd). Enclosing marks (Me) and
# non-decimal numbers (No, Nl) are left out, so keycaps, circled digits, superscripts,
# fractions and Roman numerals are rejected.
_HASHTAG_CATEGORIES = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Mc", "Nd"})

# Invisible code points that still fall in an accepted category (Mn or Lo) but are not
# part of a visible word: variation selectors, combining grapheme joiner, Mongolian free
# variation selectors and vowel separator, the Khmer inherent vowels and the Hangul fillers.
_HASHTAG_INVISIBLE_RANGES = (
    (0xFE00, 0xFE0F),
    (0xE0100, 0xE01EF),
    (0x034F, 0x034F),
    (0x180B, 0x180F),
    (0x17B4, 0x17B5),
    (0x115F, 0x1160),
    (0x3164, 0x3164),
    (0xFFA0, 0xFFA0),
)


def _is_hashtag_char(c: str) -> bool:
    """Letters, combining marks and decimal digits in any script, plus underscore.

    Instagram hashtags are not ASCII-only (#kıbrıs, #москва, #東京, #भारत), so the
    check is by Unicode category instead of [0-9A-Za-z_]. Combining marks (Mn, Mc) are
    needed for scripts such as Devanagari or Thai, whose vowel signs are not
    alphanumeric on their own. Punctuation, symbols, emoji, enclosing marks, other or
    letter numbers, whitespace and the invisible code points listed above stay rejected.

    ZWJ and ZWNJ (category Cf) are rejected on purpose. ZWNJ is used inside words in
    some languages (Persian, for example), but a tag that differs from another one only
    by an invisible character is most likely a spoof.
    """
    if c == "_":
        return True
    if unicodedata.category(c) not in _HASHTAG_CATEGORIES:
        return False
    cp = ord(c)
    return not any(lo <= cp <= hi for lo, hi in _HASHTAG_INVISIBLE_RANGES)


def validate_hashtag(value: str, *, field: str = "hashtag") -> str:
    """A hashtag query: leading '#' optional, letters/digits/underscore in any script, <=100 chars.

    The first character must not be a combining mark (M*), which has nothing to attach to.
    """
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = unicodedata.normalize("NFC", value.strip().lstrip("#"))
    if (
        not (1 <= len(v) <= HASHTAG_MAX_LEN)
        or unicodedata.category(v[0]).startswith("M")
        or not all(_is_hashtag_char(c) for c in v)
    ):
        raise ValidationError(
            f"{field} must be letters/digits/underscore (any script), <=100 chars, no spaces (got {truncate(v, 40)!r})"
        )
    return v


def validate_username(value: str, *, field: str = "username") -> str:
    """An Instagram username for business_discovery: 1-30 chars, IG's charset."""
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip().lstrip("@")
    if not re.match(r"^[A-Za-z0-9._]{1,30}$", v):
        raise ValidationError(f"{field} must be a valid Instagram username (<=30, letters/digits/._; got {truncate(v, 40)!r})")
    return v


def validate_slug(value: str, *, field: str = "slug") -> str:
    """A lowercase kebab slug for account labels / saved-config keys."""
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip().lower()
    if not _SLUG_RE.match(v):
        raise ValidationError(f"{field} must be a lowercase kebab slug (3-64 chars; got {truncate(v, 40)!r})")
    return v


def validate_account_label(value: str, *, field: str = "account") -> str:
    """A human-friendly account label key (e.g. 'onde', 'mycelium', 'client-acme')."""
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip()
    if not _ACCOUNT_LABEL_RE.match(v):
        raise ValidationError(f"{field} must be 1-63 chars of letters/digits/._- (got {truncate(v, 40)!r})")
    return v


def validate_public_https_url(value: str, *, field: str = "media_url") -> str:
    """A media URL handed to Instagram for ingestion.

    Instagram (not this MCP) fetches the bytes, so the SSRF blast radius is on
    Meta's side; we still enforce https + reject obvious non-public hosts so a
    malformed/localhost URL fails fast at the INPUT rail instead of as an opaque
    container error. The authoritative SSRF guard for URLs WE fetch lives in
    graph_client.assert_safe_host().
    """
    if value is None or not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip()
    if any(ord(c) < 0x20 or ord(c) == 0x7F or c.isspace() for c in v):
        raise ValidationError(f"{field} must not contain whitespace or control characters")
    if not v.lower().startswith("https://"):
        raise ValidationError(f"{field} must be an https:// URL (Instagram refuses non-https media)")
    try:
        parsed = urlparse(v)
        host = (parsed.hostname or "").lower().rstrip(".")
        parsed.port  # noqa: B018 — raises ValueError on a malformed port
    except ValueError:
        raise ValidationError(f"{field} is not a valid URL") from None
    if not host:
        raise ValidationError(f"{field} has no host")
    if parsed.username is not None or parsed.password is not None:
        # https://good.example@127.0.0.1/ style confusion + credential smuggling.
        raise ValidationError(f"{field} must not contain credentials (user:pass@host)")
    if host in {"localhost", "0.0.0.0", "::1"} or host.endswith((".local", ".localhost", ".internal")):
        raise ValidationError(f"{field} host {host!r} is not publicly reachable; Instagram cannot fetch it")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return v  # a DNS name; resolution happens on Meta's side
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified):
        raise ValidationError(f"{field} host {host!r} is a non-public IP address")
    return v


def validate_limit(value: int | None, *, field: str = "limit", default: int = 25, ceiling: int = 100) -> int:
    """Pagination page size: 1..ceiling, default when None."""
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValidationError(f"{field} must be an integer")
    if value < 1 or value > ceiling:
        raise ValidationError(f"{field} must be between 1 and {ceiling}")
    return value


def validate_enum(value: str | None, allowed: set[str], *, field: str, default: str | None = None) -> str | None:
    """Validate a string against a fixed allow-list (e.g. media_type, metric period)."""
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    v = value.strip().lower()
    if v not in allowed:
        raise ValidationError(f"{field} must be one of {sorted(allowed)} (got {truncate(v, 40)!r})")
    return v
