"""Read-only SQLite track catalog repository with built-in JSON seed fallback."""

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import re
import sqlite3
from typing import Literal, Optional, Sequence
import unicodedata

from backend.matching.camelot import key_to_camelot

logger = logging.getLogger("chromaflow.matching")

CatalogSource = Literal["sqlite", "seed"]

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_PATH = REPO_ROOT / "data" / "tracks.db"
SEED_CATALOG_PATH = Path(__file__).resolve().parent / "seed_catalog.json"

REQUIRED_SQLITE_COLUMNS = frozenset(
    {"track_id", "title", "artist", "bpm", "key_name", "camelot", "genre", "popularity"}
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_PAREN_SUFFIX_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]\s*")
_DASH_EDITION_RE = re.compile(
    r"\s+-\s+(?:radio|extended|original|club|remix|remaster(?:ed)?|single|album|live|acoustic|edit|version|mix|feat\.?)\b.*$",
    re.IGNORECASE,
)
_PRIMARY_ARTIST_SPLIT_RE = re.compile(
    r"\s*(?:;|,|&|\bfeat\.?\b|\bft\.?\b|\bwith\b|\bx\b)\s*",
    re.IGNORECASE,
)


def normalize_lookup_text(value: Optional[str]) -> str:
    """Normalizes text to lowercase ASCII alphanumeric words for matching."""
    if not isinstance(value, str):
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM_RE.sub(" ", ascii_only.lower()).strip()


def normalize_lookup_title(raw_title: Optional[str]) -> str:
    """Normalizes a track title while stripping common edition/featuring suffixes."""
    if not isinstance(raw_title, str):
        return ""
    cleaned = _PAREN_SUFFIX_RE.sub(" ", raw_title)
    cleaned = _DASH_EDITION_RE.sub("", cleaned)
    norm = normalize_lookup_text(cleaned)
    return norm or normalize_lookup_text(raw_title)


def normalize_lookup_artist(raw_artist: Optional[str]) -> str:
    """Extracts and normalizes the primary artist name for strict track lookups."""
    if not isinstance(raw_artist, str):
        return ""
    head = _PRIMARY_ARTIST_SPLIT_RE.split(raw_artist, maxsplit=1)[0]
    norm = normalize_lookup_text(head)
    return norm or normalize_lookup_text(raw_artist)


def _artist_matches(query_artist_raw: str, cand_artist_raw: str) -> bool:
    q_primary = normalize_lookup_artist(query_artist_raw)
    c_primary = normalize_lookup_artist(cand_artist_raw)
    if not q_primary or not c_primary:
        return False
    if q_primary == c_primary:
        return True

    q_full = normalize_lookup_text(query_artist_raw)
    c_full = normalize_lookup_text(cand_artist_raw)
    if q_primary in c_full or c_primary in q_full:
        return True

    q_tokens = set(q_primary.split())
    c_tokens = set(c_full.split())
    if q_tokens and q_tokens.issubset(c_tokens):
        return True
    return False


@dataclass(frozen=True)
class CatalogTrack:
    """Normalized track record from either the SQLite database or seed catalog."""

    track_id: str
    title: str
    artist: str
    bpm: float
    key: str
    camelot: str
    genre: str
    popularity: int = 50
    spotify_track_id: Optional[str] = None
    cover_url: Optional[str] = None


def _load_seed_tracks(seed_path: Path) -> tuple[CatalogTrack, ...]:
    raw_items = json.loads(seed_path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        raise ValueError(f"Seed catalog at {seed_path} must be a JSON array.")

    tracks: list[CatalogTrack] = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        artist = str(item.get("artist", "")).strip()
        raw_key = item.get("key")
        camelot_info = key_to_camelot(raw_key if isinstance(raw_key, str) else None)
        try:
            bpm = float(item.get("bpm", 0.0))
        except (TypeError, ValueError):
            continue
        if not title or not artist or camelot_info is None or bpm <= 0.0:
            continue

        track_id = str(item.get("id") or f"seed-{idx:04d}").strip()
        genre = str(item.get("genre") or "Electronic").strip() or "Electronic"
        try:
            popularity = max(0, min(100, int(item.get("popularity", 50))))
        except (TypeError, ValueError):
            popularity = 50
        raw_spotify_id = item.get("spotify_track_id")
        spotify_id = (
            raw_spotify_id.strip()
            if isinstance(raw_spotify_id, str) and raw_spotify_id.strip()
            else None
        )
        tracks.append(
            CatalogTrack(
                track_id=track_id,
                title=title,
                artist=artist,
                bpm=bpm,
                key=camelot_info.key,
                camelot=camelot_info.code,
                genre=genre,
                popularity=popularity,
                spotify_track_id=spotify_id,
                cover_url=None,
            )
        )
    return tuple(tracks)


class TrackCatalogRepository:
    """Provides fast indexed queries over data/tracks.db with built-in JSON seed fallback."""

    def __init__(
        self,
        db_path: Optional[Path] = DEFAULT_SQLITE_PATH,
        seed_path: Path = SEED_CATALOG_PATH,
    ) -> None:
        self._db_path = Path(db_path) if db_path is not None else None
        self._seed_path = Path(seed_path)
        self._seed_tracks: tuple[CatalogTrack, ...] = _load_seed_tracks(self._seed_path)
        self._cached_db_mtime_ns: Optional[int] = None
        self._cached_db_valid: bool = False
        self._cached_db_count: int = 0
        self._cached_has_norm_cols: bool = False

    def _connect_readonly(self) -> sqlite3.Connection:
        assert self._db_path is not None
        uri = f"file:{self._db_path.resolve().as_posix()}?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=2.0)

    def _refresh_sqlite_status(self) -> bool:
        if self._db_path is None:
            self._cached_db_mtime_ns = None
            self._cached_db_valid = False
            self._cached_db_count = 0
            self._cached_has_norm_cols = False
            return False

        try:
            stat = self._db_path.stat()
        except OSError:
            self._cached_db_mtime_ns = None
            self._cached_db_valid = False
            self._cached_db_count = 0
            self._cached_has_norm_cols = False
            return False

        if self._cached_db_mtime_ns == stat.st_mtime_ns:
            return self._cached_db_valid

        self._cached_db_mtime_ns = stat.st_mtime_ns
        try:
            with self._connect_readonly() as conn:
                cols = {
                    row[1]
                    for row in conn.execute("PRAGMA table_info(tracks)").fetchall()
                }
                if not REQUIRED_SQLITE_COLUMNS.issubset(cols):
                    logger.warning(
                        "[matching] SQLite catalog %s missing columns; falling back to seed.",
                        self._db_path,
                    )
                    self._cached_db_valid = False
                    self._cached_db_count = 0
                    self._cached_has_norm_cols = False
                    return False

                row = conn.execute("SELECT COUNT(*) FROM tracks").fetchone()
                count = int(row[0]) if row else 0
                self._cached_db_valid = count > 0
                self._cached_db_count = count
                self._cached_has_norm_cols = {"title_norm", "artist_norm"}.issubset(cols)
                return self._cached_db_valid
        except sqlite3.Error as exc:
            logger.warning(
                "[matching] Failed to inspect SQLite catalog %s (%s); using seed.",
                self._db_path,
                exc,
            )
            self._cached_db_valid = False
            self._cached_db_count = 0
            self._cached_has_norm_cols = False
            return False

    def catalog_info(self) -> tuple[CatalogSource, int]:
        """Returns the currently active catalog source ('sqlite' or 'seed') and track count."""
        if self._refresh_sqlite_status():
            return "sqlite", self._cached_db_count
        return "seed", len(self._seed_tracks)

    def _query_seed(
        self,
        camelots: Optional[Sequence[str]],
        bpm_windows: Sequence[tuple[float, float]],
        limit: int,
    ) -> list[CatalogTrack]:
        camelot_set = set(camelots) if camelots else None
        results: list[CatalogTrack] = []
        for track in self._seed_tracks:
            if camelot_set is not None and track.camelot not in camelot_set:
                continue
            if bpm_windows and not any(
                low <= track.bpm <= high for low, high in bpm_windows
            ):
                continue
            results.append(track)
        results.sort(key=lambda t: (-t.popularity, t.track_id))
        return results[:limit]

    def _query_sqlite(
        self,
        camelots: Optional[Sequence[str]],
        bpm_windows: Sequence[tuple[float, float]],
        limit: int,
    ) -> list[CatalogTrack]:
        clauses: list[str] = []
        params: list[object] = []

        if camelots:
            placeholders = ", ".join("?" for _ in camelots)
            clauses.append(f"camelot IN ({placeholders})")
            params.extend(camelots)

        if bpm_windows:
            window_clauses: list[str] = []
            for low, high in bpm_windows:
                window_clauses.append("(bpm BETWEEN ? AND ?)")
                params.append(float(low))
                params.append(float(high))
            clauses.append("(" + " OR ".join(window_clauses) + ")")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT track_id, title, artist, bpm, key_name, camelot, genre, "
            "popularity, spotify_track_id "
            f"FROM tracks {where_sql} "
            "ORDER BY popularity DESC, track_id ASC "
            "LIMIT ?"
        )
        params.append(int(limit))

        with self._connect_readonly() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            CatalogTrack(
                track_id=str(row[0]),
                title=str(row[1]),
                artist=str(row[2]),
                bpm=float(row[3]),
                key=str(row[4]),
                camelot=str(row[5]),
                genre=str(row[6]),
                popularity=int(row[7]),
                spotify_track_id=str(row[8]) if row[8] else None,
                cover_url=None,
            )
            for row in rows
        ]

    def query_candidates(
        self,
        *,
        camelots: Optional[Sequence[str]] = None,
        bpm_windows: Sequence[tuple[float, float]] = (),
        limit: int = 800,
    ) -> tuple[list[CatalogTrack], CatalogSource, int]:
        """Queries matching candidates from SQLite (preferred) or built-in JSON seed."""
        safe_limit = max(1, min(2000, int(limit)))
        if self._refresh_sqlite_status():
            try:
                tracks = self._query_sqlite(camelots, bpm_windows, safe_limit)
                return tracks, "sqlite", self._cached_db_count
            except sqlite3.Error as exc:
                logger.warning(
                    "[matching] SQLite query failed (%s); falling back to seed catalog.",
                    exc,
                )

        tracks = self._query_seed(camelots, bpm_windows, safe_limit)
        return tracks, "seed", len(self._seed_tracks)

    def _pick_best_track_match(
        self,
        candidates: Sequence[CatalogTrack],
        *,
        query_title_raw: str,
        query_artist_raw: str,
    ) -> Optional[CatalogTrack]:
        q_title_norm = normalize_lookup_title(query_title_raw)
        q_title_full = normalize_lookup_text(query_title_raw)
        if not q_title_norm:
            return None

        best: Optional[tuple[int, int, CatalogTrack]] = None
        for track in candidates:
            if not _artist_matches(query_artist_raw, track.artist):
                continue
            c_title_norm = normalize_lookup_title(track.title)
            c_title_full = normalize_lookup_text(track.title)
            if c_title_full == q_title_full:
                tier = 3
            elif c_title_norm == q_title_norm:
                tier = 2
            elif (
                len(q_title_norm) >= 4
                and (
                    c_title_norm.startswith(q_title_norm + " ")
                    or q_title_norm.startswith(c_title_norm + " ")
                )
            ):
                tier = 1
            else:
                continue

            rank = (tier, track.popularity)
            if best is None or rank > (best[0], best[1]):
                best = (tier, track.popularity, track)

        return best[2] if best is not None else None

    def find_track(
        self,
        title: Optional[str],
        artist: Optional[str],
    ) -> Optional[CatalogTrack]:
        """Looks up a recognized track (strict title + artist match) as a stable matching anchor."""
        if not isinstance(title, str) or not isinstance(artist, str):
            return None
        title_clean = title.strip()
        artist_clean = artist.strip()
        if not title_clean or not artist_clean:
            return None

        title_norm = normalize_lookup_title(title_clean)
        if not title_norm:
            return None

        if self._refresh_sqlite_status():
            try:
                with self._connect_readonly() as conn:
                    if self._cached_has_norm_cols:
                        rows = conn.execute(
                            "SELECT track_id, title, artist, bpm, key_name, camelot, genre, "
                            "popularity, spotify_track_id "
                            "FROM tracks WHERE title_norm = ? "
                            "ORDER BY popularity DESC LIMIT 25",
                            (title_norm,),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT track_id, title, artist, bpm, key_name, camelot, genre, "
                            "popularity, spotify_track_id "
                            "FROM tracks WHERE LOWER(title) LIKE ? "
                            "ORDER BY popularity DESC LIMIT 40",
                            (f"{title_norm[:24]}%",),
                        ).fetchall()

                candidates = [
                    CatalogTrack(
                        track_id=str(row[0]),
                        title=str(row[1]),
                        artist=str(row[2]),
                        bpm=float(row[3]),
                        key=str(row[4]),
                        camelot=str(row[5]),
                        genre=str(row[6]),
                        popularity=int(row[7]),
                        spotify_track_id=str(row[8]) if row[8] else None,
                        cover_url=None,
                    )
                    for row in rows
                ]
                matched = self._pick_best_track_match(
                    candidates,
                    query_title_raw=title_clean,
                    query_artist_raw=artist_clean,
                )
                if matched is not None:
                    return matched
            except sqlite3.Error as exc:
                logger.warning("[matching] SQLite track lookup failed (%s).", exc)

        # Also check the built-in seed catalog as fallback when not present in SQLite
        return self._pick_best_track_match(
            self._seed_tracks,
            query_title_raw=title_clean,
            query_artist_raw=artist_clean,
        )
