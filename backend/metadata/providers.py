"""Audio fingerprinting (Shazam) and catalog lookup/enrichment (iTunes) providers."""

import asyncio
from dataclasses import dataclass
import logging
import re
from typing import Any, Awaitable, Callable, Literal, Optional
import unicodedata

from aiohttp_retry import ExponentialRetry
import httpx
import numpy as np
from shazamio import HTTPClient, Shazam

from backend.metadata.title_parser import ParsedTabTitle, parse_tab_title
from backend.synth import to_wav_bytes

logger = logging.getLogger("chromaflow.metadata")

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
DEFAULT_SHAZAM_TIMEOUT_SEC = 12.0
DEFAULT_SHAZAM_MAX_SKEW = 0.04
DEFAULT_ITUNES_TIMEOUT_SEC = 6.0
MAX_SHAZAM_WINDOW_SEC = 6.0

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "of",
        "feat",
        "ft",
        "featuring",
        "vs",
        "x",
        "remix",
        "edit",
        "mix",
        "version",
        "original",
        "radio",
        "club",
        "extended",
        "official",
        "audio",
        "video",
    }
)


@dataclass(frozen=True)
class TrackMatch:
    """Normalized track metadata returned by a recognition provider."""

    title: str
    artist: str
    genre: Optional[str] = None
    cover_url: Optional[str] = None
    source: Literal["fingerprint", "tab_title"] = "fingerprint"


def _normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return ascii_text.lower()


def _tokenize(value: Optional[str]) -> set[str]:
    if not value:
        return set()
    tokens = set(_TOKEN_RE.findall(_normalize_text(value)))
    meaningful = tokens - _STOPWORDS
    return meaningful if meaningful else tokens


def _token_overlap(query_tokens: set[str], candidate_tokens: set[str]) -> float:
    if not query_tokens or not candidate_tokens:
        return 0.0
    intersection = query_tokens & candidate_tokens
    return len(intersection) / float(len(query_tokens))


def _upgrade_itunes_artwork(url: Optional[str]) -> Optional[str]:
    if not isinstance(url, str) or not url.strip():
        return None
    upgraded = re.sub(r"/\d+x\d+bb\.(jpg|png)$", r"/300x300bb.\1", url.strip())
    return upgraded


def _normalize_artwork_url(url: Optional[str]) -> Optional[str]:
    if not isinstance(url, str) or not url.strip():
        return None
    trimmed = url.strip()
    return re.sub(r"/\d{4,}x\d{4,}(bb|cc)\.(jpg|png)$", r"/400x400\1.\2", trimmed)


async def _default_shazam_recognize(wav_bytes: bytes) -> dict[str, Any]:
    retry_options = ExponentialRetry(
        attempts=2,
        start_timeout=0.5,
        max_timeout=2.0,
        statuses={500, 502, 503, 504},
    )
    async with HTTPClient(retry_options=retry_options) as http_client:
        async with Shazam(http_client=http_client) as shazam:
            return await shazam.recognize(wav_bytes, max_skew=DEFAULT_SHAZAM_MAX_SKEW)


class ShazamProvider:
    """Acoustic fingerprint recognition via shazamio / shazamio-core."""

    def __init__(
        self,
        recognize_fn: Optional[Callable[[bytes], Awaitable[dict[str, Any]]]] = None,
        timeout_sec: float = DEFAULT_SHAZAM_TIMEOUT_SEC,
    ) -> None:
        self._recognize_fn = recognize_fn or _default_shazam_recognize
        self.timeout_sec = float(timeout_sec)

    async def recognize(
        self,
        samples: np.ndarray,
        sample_rate: int,
    ) -> Optional[TrackMatch]:
        """Recognizes a track from mono Float32 samples using acoustic fingerprinting."""
        if samples.size == 0 or sample_rate <= 0:
            return None

        max_samples = int(round(MAX_SHAZAM_WINDOW_SEC * sample_rate))
        window = samples[-max_samples:] if samples.size > max_samples else samples
        wav_bytes = to_wav_bytes(window, sample_rate=sample_rate, num_channels=1)

        try:
            answer = await asyncio.wait_for(
                self._recognize_fn(wav_bytes),
                timeout=self.timeout_sec,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "[shazam] timeout after %.1fs (samples=%d, sr=%d)",
                self.timeout_sec,
                window.size,
                sample_rate,
            )
            return None
        except Exception as exc:
            logger.warning("[shazam] recognize failed: %s", exc)
            return None

        if not isinstance(answer, dict):
            return None

        track = answer.get("track")
        if not isinstance(track, dict):
            logger.info(
                "[shazam] no match (dur=%.1fs, sr=%d, matches=%d)",
                window.size / float(sample_rate),
                sample_rate,
                len(answer.get("matches", []) or []),
            )
            return None

        title = track.get("title")
        artist = track.get("subtitle")
        if not isinstance(title, str) or not title.strip():
            return None
        if not isinstance(artist, str) or not artist.strip():
            return None

        genres = track.get("genres")
        genre: Optional[str] = None
        if isinstance(genres, dict):
            primary = genres.get("primary")
            if isinstance(primary, str) and primary.strip():
                genre = primary.strip()

        images = track.get("images")
        raw_cover: Optional[str] = None
        if isinstance(images, dict):
            candidate = images.get("coverart") or images.get("coverarthq")
            if isinstance(candidate, str) and candidate.strip():
                raw_cover = candidate
        if not raw_cover:
            share = track.get("share")
            if isinstance(share, dict):
                candidate = share.get("image")
                if isinstance(candidate, str) and candidate.strip():
                    raw_cover = candidate
        cover_url = _normalize_artwork_url(raw_cover)

        logger.info(
            "[shazam] matched title=%r artist=%r genre=%r",
            title.strip(),
            artist.strip(),
            genre,
        )
        return TrackMatch(
            title=title.strip(),
            artist=artist.strip(),
            genre=genre,
            cover_url=cover_url,
            source="fingerprint",
        )


class ItunesCatalogProvider:
    """Catalog lookup and metadata enrichment using the public iTunes Search API."""

    def __init__(
        self,
        timeout_sec: float = DEFAULT_ITUNES_TIMEOUT_SEC,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.timeout_sec = float(timeout_sec)
        self._transport = transport

    async def _search(self, term: str, limit: int = 5) -> list[dict[str, Any]]:
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_sec,
                transport=self._transport,
            ) as client:
                resp = await client.get(
                    ITUNES_SEARCH_URL,
                    params={
                        "term": term,
                        "media": "music",
                        "entity": "song",
                        "limit": limit,
                    },
                )
            if resp.status_code != 200:
                return []
            payload = resp.json()
            results = payload.get("results")
            return results if isinstance(results, list) else []
        except Exception as exc:
            logger.warning("[itunes] search failed for term=%r: %s", term, exc)
            return []

    def _score_candidate(
        self,
        parsed: ParsedTabTitle,
        item: dict[str, Any],
    ) -> float:
        cand_title = item.get("trackName")
        cand_artist = item.get("artistName")
        if not isinstance(cand_title, str) or not cand_title.strip():
            return 0.0
        if not isinstance(cand_artist, str) or not cand_artist.strip():
            return 0.0

        cand_title_tokens = _tokenize(cand_title)
        cand_artist_tokens = _tokenize(cand_artist)
        cand_all_tokens = cand_title_tokens | cand_artist_tokens

        if parsed.artist and parsed.title:
            q_artist_tokens = _tokenize(parsed.artist)
            q_title_tokens = _tokenize(parsed.title)
            has_artist_hit = bool(q_artist_tokens & cand_artist_tokens)
            has_title_hit = bool(q_title_tokens & cand_title_tokens)
            if not has_artist_hit or not has_title_hit:
                return 0.0
            artist_score = _token_overlap(q_artist_tokens, cand_all_tokens)
            title_score = _token_overlap(q_title_tokens, cand_all_tokens)
            combined_query_tokens = q_artist_tokens | q_title_tokens
            combined_score = _token_overlap(combined_query_tokens, cand_all_tokens)
            if artist_score < 0.5 or title_score < 0.5 or combined_score < 0.65:
                return 0.0
            return 0.45 * artist_score + 0.45 * title_score + 0.10 * combined_score

        q_tokens = _tokenize(parsed.query)
        if not q_tokens:
            return 0.0
        overlap_count = len(q_tokens & cand_all_tokens)
        overall_score = _token_overlap(q_tokens, cand_all_tokens)
        exact_title = _normalize_text(parsed.cleaned) == _normalize_text(cand_title)
        if exact_title:
            return 1.0
        if overall_score < 0.70 or overlap_count < 2:
            return 0.0
        return overall_score

    async def lookup_by_tab_title(
        self,
        raw_title: Optional[str],
    ) -> Optional[TrackMatch]:
        """Looks up track metadata from a cleaned browser tab title with strict false-positive guard."""
        parsed = parse_tab_title(raw_title)
        if not parsed.query:
            return None

        results = await self._search(parsed.query, limit=5)
        best_score = 0.0
        best_item: Optional[dict[str, Any]] = None
        for item in results:
            if not isinstance(item, dict):
                continue
            score = self._score_candidate(parsed, item)
            if score > best_score:
                best_score = score
                best_item = item

        if best_item is None or best_score <= 0.0:
            logger.info("[itunes] no confident match for query=%r (candidates=%d)", parsed.query, len(results))
            return None

        genre = best_item.get("primaryGenreName")
        cover_url = _upgrade_itunes_artwork(best_item.get("artworkUrl100"))
        logger.info(
            "[itunes] matched query=%r -> title=%r artist=%r score=%.2f",
            parsed.query,
            best_item["trackName"],
            best_item["artistName"],
            best_score,
        )
        return TrackMatch(
            title=str(best_item["trackName"]).strip(),
            artist=str(best_item["artistName"]).strip(),
            genre=genre.strip() if isinstance(genre, str) and genre.strip() else None,
            cover_url=cover_url,
            source="tab_title",
        )

    async def enrich_match(self, match: TrackMatch) -> TrackMatch:
        """Fills missing genre or cover_url on an existing fingerprint match via iTunes."""
        if match.genre and match.cover_url:
            return match

        query = f"{match.artist} {match.title}".strip()
        results = await self._search(query, limit=3)
        if not results:
            return match

        synthetic_parsed = ParsedTabTitle(
            raw_title=query,
            cleaned=query,
            artist=match.artist,
            title=match.title,
            query=query,
        )
        best_item: Optional[dict[str, Any]] = None
        best_score = 0.0
        for item in results:
            if not isinstance(item, dict):
                continue
            score = self._score_candidate(synthetic_parsed, item)
            if score > best_score:
                best_score = score
                best_item = item

        if best_item is None:
            return match

        enriched_genre = match.genre
        if not enriched_genre:
            raw_genre = best_item.get("primaryGenreName")
            if isinstance(raw_genre, str) and raw_genre.strip():
                enriched_genre = raw_genre.strip()

        enriched_cover = match.cover_url
        if not enriched_cover:
            enriched_cover = _upgrade_itunes_artwork(best_item.get("artworkUrl100"))

        return TrackMatch(
            title=match.title,
            artist=match.artist,
            genre=enriched_genre,
            cover_url=enriched_cover,
            source=match.source,
        )
