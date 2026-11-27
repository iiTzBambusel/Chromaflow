"""Allowlist-hardened platform link builder for Spotify, YouTube, and SoundCloud."""

import re
from typing import Optional
from urllib.parse import quote, urlencode, urlsplit

ALLOWED_PLATFORM_HOSTS = frozenset(
    {
        "open.spotify.com",
        "www.youtube.com",
        "soundcloud.com",
    }
)

SPOTIFY_TRACK_ID_RE = re.compile(r"^[A-Za-z0-9]{22}$")
MAX_PLATFORM_URL_LENGTH = 512


def validate_platform_url(url: Optional[str]) -> Optional[str]:
    """Validates an external music platform URL against a strict HTTPS host allowlist."""
    if not isinstance(url, str):
        return None
    candidate = url.strip()
    if not candidate or len(candidate) > MAX_PLATFORM_URL_LENGTH:
        return None

    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None

    if parsed.scheme.lower() != "https":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.port not in (None, 443):
        return None

    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in ALLOWED_PLATFORM_HOSTS:
        return None

    return candidate


def _clean_query_text(artist: str, title: str) -> str:
    # Keep only the primary artist before ';' or ',' to improve cross-platform search precision
    primary_artist = re.split(r"[;,]", artist, maxsplit=1)[0].strip() if isinstance(artist, str) else ""
    clean_title = " ".join(title.split()).strip() if isinstance(title, str) else ""
    combined = " ".join(part for part in (primary_artist, clean_title) if part).strip()
    return combined[:180] if combined else "music"


def build_platform_links(
    title: str,
    artist: str,
    spotify_track_id: Optional[str] = None,
) -> dict[str, str]:
    """Builds validated HTTPS platform URLs for Spotify, YouTube, and SoundCloud."""
    query = _clean_query_text(artist, title)

    if isinstance(spotify_track_id, str) and SPOTIFY_TRACK_ID_RE.fullmatch(
        spotify_track_id.strip()
    ):
        spotify_url = f"https://open.spotify.com/track/{spotify_track_id.strip()}"
    else:
        spotify_url = f"https://open.spotify.com/search/{quote(query, safe='')}"

    youtube_url = f"https://www.youtube.com/results?{urlencode({'search_query': query})}"
    soundcloud_url = f"https://soundcloud.com/search/sounds?{urlencode({'q': query})}"

    links = {
        "spotify": spotify_url,
        "youtube": youtube_url,
        "soundcloud": soundcloud_url,
    }
    for platform, raw_url in links.items():
        if validate_platform_url(raw_url) is None:
            raise ValueError(f"Generated unsafe URL for platform '{platform}': {raw_url!r}")
    return links
