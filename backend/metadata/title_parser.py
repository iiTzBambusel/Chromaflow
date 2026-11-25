"""Parser and normalizer for browser tab titles from music and video platforms."""

from dataclasses import dataclass
import re
from typing import Optional

_NOTIFICATION_PREFIX_RE = re.compile(r"^\(\d+\)\s*")
_PLAY_SYMBOL_PREFIX_RE = re.compile(r"^[▶►❚❙\s]+")

_PLATFORM_SUFFIX_RE = re.compile(
    r"\s*(?:"
    r"[-–—|•·]\s*(?:YouTube(?:\s+Music)?|SoundCloud|Spotify|Bandcamp|Mixcloud|Twitch|Vimeo|Dailymotion)"
    r"|\bon\s+SoundCloud"
    r")\s*$",
    re.IGNORECASE,
)

_BRACKET_NOISE_RE = re.compile(
    r"\s*[\(\[]"
    r"(?:official\s*(?:music\s*)?(?:video|audio|visualizer|lyric\s*video|hd|4k)"
    r"|music\s*video|lyric\s*video|lyrics?|visualizer|audio\s*only|audio"
    r"|hd|4k|hq|uhd|1080p|720p|explicit|clean|remastered(?:\s+\d{4})?)"
    r"[\)\]]",
    re.IGNORECASE,
)

_TOPIC_SUFFIX_RE = re.compile(r"\s*[-–—]\s*Topic\s*$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_ARTIST_TITLE_SPLIT_RE = re.compile(r"\s+[-–—]\s+")
_BY_SPLIT_RE = re.compile(r"\s+by\s+", re.IGNORECASE)

GENERIC_TAB_TITLES = frozenset(
    {
        "new tab",
        "neuer tab",
        "youtube",
        "youtube music",
        "soundcloud",
        "spotify",
        "bandcamp",
        "mixcloud",
        "twitch",
        "vimeo",
        "home",
        "startseite",
        "untitled",
        "settings",
        "einstellungen",
        "extensions",
        "erweiterungen",
        "about:blank",
        "chromaflow",
    }
)


@dataclass(frozen=True)
class ParsedTabTitle:
    """Structured representation of a cleaned browser tab title."""

    raw_title: str
    cleaned: str
    artist: Optional[str]
    title: Optional[str]
    query: Optional[str]


def _normalize_whitespace(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", value).strip()


def parse_tab_title(raw_title: Optional[str]) -> ParsedTabTitle:
    """Cleans platform suffixes/noise from a browser tab title and extracts artist/title."""
    raw = raw_title if isinstance(raw_title, str) else ""
    text = _normalize_whitespace(raw)
    if not text:
        return ParsedTabTitle(raw_title=raw, cleaned="", artist=None, title=None, query=None)

    text = _NOTIFICATION_PREFIX_RE.sub("", text)
    text = _PLAY_SYMBOL_PREFIX_RE.sub("", text)
    text = _normalize_whitespace(text)

    # Iteratively strip trailing platform suffixes (e.g. "Artist - Track - YouTube")
    for _ in range(3):
        stripped = _PLATFORM_SUFFIX_RE.sub("", text)
        stripped = _TOPIC_SUFFIX_RE.sub("", stripped)
        stripped = _normalize_whitespace(stripped)
        if stripped == text:
            break
        text = stripped

    text = _BRACKET_NOISE_RE.sub("", text)
    text = _normalize_whitespace(text).strip("-–—|•· ")

    if len(text) < 3 or text.lower() in GENERIC_TAB_TITLES:
        return ParsedTabTitle(
            raw_title=raw,
            cleaned=text,
            artist=None,
            title=None,
            query=None,
        )

    artist: Optional[str] = None
    title: Optional[str] = None

    dash_parts = _ARTIST_TITLE_SPLIT_RE.split(text, maxsplit=1)
    if len(dash_parts) == 2 and dash_parts[0].strip() and dash_parts[1].strip():
        artist = _normalize_whitespace(dash_parts[0])
        title = _normalize_whitespace(dash_parts[1])
    else:
        by_parts = _BY_SPLIT_RE.split(text, maxsplit=1)
        if len(by_parts) == 2 and by_parts[0].strip() and by_parts[1].strip():
            title = _normalize_whitespace(by_parts[0])
            artist = _normalize_whitespace(by_parts[1])

    query = f"{artist} {title}" if artist and title else text
    return ParsedTabTitle(
        raw_title=raw,
        cleaned=text,
        artist=artist,
        title=title,
        query=query,
    )
