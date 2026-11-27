#!/usr/bin/env python3
"""Import a large harmonic track catalog CSV into an indexed local SQLite database.

Default source: public Hugging Face Spotify Tracks Dataset (~114k tracks, 125 genres)
without requiring any API keys or accounts. Also supports importing any local CSV
via `--csv /path/to/file.csv`.
"""

import argparse
import csv
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from typing import Iterable, Optional
import unicodedata

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.matching.camelot import key_to_camelot, pitch_mode_to_key
from backend.matching.catalog import (
    DEFAULT_SQLITE_PATH,
    normalize_lookup_artist,
    normalize_lookup_title,
)
from backend.matching.links import SPOTIFY_TRACK_ID_RE

DEFAULT_DATASET_URLS: tuple[str, ...] = (
    "https://huggingface.co/datasets/maharshipandya/spotify-tracks-dataset/resolve/main/dataset.csv",
    "https://huggingface.co/datasets/deekshirao/spotify-tracks-dataset/resolve/main/dataset.csv",
)

MIN_VALID_BPM = 40.0
MAX_VALID_BPM = 240.0
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024  # 100 MiB safety cap
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_sig(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM_RE.sub(" ", ascii_only.lower()).strip()


def _format_artist(raw_artist: str) -> str:
    parts = [part.strip() for part in raw_artist.split(";") if part.strip()]
    joined = ", ".join(parts) if parts else raw_artist.strip()
    return " ".join(joined.split())[:160]


def _format_genre(raw_genre: str) -> str:
    cleaned = " ".join(raw_genre.replace("_", " ").replace("-", " ").split()).strip()
    if not cleaned:
        return "Electronic"
    special = {
        "edm": "EDM",
        "r n b": "R&B",
        "rnb": "R&B",
        "idm": "IDM",
        "mpb": "MPB",
        "k pop": "K-Pop",
        "j pop": "J-Pop",
        "hip hop": "Hip-Hop",
        "drum and bass": "Drum & Bass",
    }
    lower = cleaned.lower()
    if lower in special:
        return special[lower]
    return cleaned.title()[:64]


def _parse_row(row: dict[str, str]) -> Optional[tuple[str, str, str, float, str, str, str, int, Optional[str]]]:
    """Parses and validates a CSV row into a normalized SQLite tuple."""
    raw_title = (row.get("track_name") or row.get("title") or "").strip()
    raw_artist = (row.get("artists") or row.get("artist") or "").strip()
    if not raw_title or not raw_artist:
        return None

    title = " ".join(raw_title.split())[:180]
    artist = _format_artist(raw_artist)
    if not title or not artist:
        return None

    raw_bpm = (row.get("tempo") or row.get("bpm") or "").strip()
    try:
        bpm = round(float(raw_bpm), 2)
    except ValueError:
        return None
    if bpm < MIN_VALID_BPM or bpm > MAX_VALID_BPM:
        return None

    # Support either Spotify integer (key=0..11, mode=0|1) or textual key ("A Minor" / "8A")
    raw_key = (row.get("key") or row.get("key_name") or "").strip()
    raw_mode = (row.get("mode") or "").strip()
    canonical_key: Optional[str] = None
    if raw_key:
        try:
            pitch_class = int(float(raw_key))
            mode_val = int(float(raw_mode)) if raw_mode != "" else -1
            canonical_key = pitch_mode_to_key(pitch_class, mode_val)
        except ValueError:
            camelot_lookup = key_to_camelot(raw_key)
            canonical_key = camelot_lookup.key if camelot_lookup else None

    camelot_info = key_to_camelot(canonical_key)
    if camelot_info is None:
        return None

    raw_genre = (row.get("track_genre") or row.get("genre") or "Electronic").strip()
    genre = _format_genre(raw_genre)

    raw_pop = (row.get("popularity") or "50").strip()
    try:
        popularity = max(0, min(100, int(round(float(raw_pop)))))
    except ValueError:
        popularity = 50

    raw_track_id = (row.get("track_id") or row.get("id") or "").strip()
    spotify_track_id = (
        raw_track_id if SPOTIFY_TRACK_ID_RE.fullmatch(raw_track_id) else None
    )
    stable_id = raw_track_id if raw_track_id else f"csv-{_normalize_sig(artist)[:20]}-{_normalize_sig(title)[:24]}"

    return (
        stable_id,
        title,
        artist,
        bpm,
        camelot_info.key,
        camelot_info.code,
        genre,
        popularity,
        spotify_track_id,
    )


def build_sqlite_from_csv(
    csv_path: Path,
    output_path: Path,
    *,
    min_popularity: int = 0,
) -> tuple[int, int]:
    """Reads csv_path, deduplicates tracks, and atomically writes an indexed SQLite DB.

    Returns (rows_read, tracks_written).
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db_path = output_path.with_suffix(output_path.suffix + ".tmp")
    if tmp_db_path.exists():
        tmp_db_path.unlink()

    dedup_by_sig: dict[
        tuple[str, str],
        tuple[str, str, str, float, str, str, str, int, Optional[str]],
    ] = {}
    seen_ids: set[str] = set()
    rows_read = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rows_read += 1
            parsed = _parse_row(row)
            if parsed is None:
                continue
            if parsed[7] < min_popularity:
                continue

            sig = (_normalize_sig(parsed[1]), _normalize_sig(parsed[2].split(",", 1)[0]))
            if not sig[0] or not sig[1]:
                continue

            existing = dedup_by_sig.get(sig)
            if existing is None or parsed[7] > existing[7]:
                dedup_by_sig[sig] = parsed

    # Ensure unique primary key track_id and precompute normalized lookup columns
    final_rows: list[tuple[str, str, str, str, str, float, str, str, str, int, Optional[str]]] = []
    for idx, record in enumerate(dedup_by_sig.values()):
        track_id = record[0]
        if track_id in seen_ids:
            track_id = f"{track_id}-{idx}"
        seen_ids.add(track_id)
        title_norm = normalize_lookup_title(record[1])
        artist_norm = normalize_lookup_artist(record[2])
        final_rows.append(
            (
                track_id,
                record[1],
                record[2],
                title_norm,
                artist_norm,
                record[3],
                record[4],
                record[5],
                record[6],
                record[7],
                record[8],
            )
        )

    conn = sqlite3.connect(str(tmp_db_path))
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute(
            """
            CREATE TABLE tracks (
                track_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                artist TEXT NOT NULL,
                title_norm TEXT NOT NULL,
                artist_norm TEXT NOT NULL,
                bpm REAL NOT NULL,
                key_name TEXT NOT NULL,
                camelot TEXT NOT NULL,
                genre TEXT NOT NULL,
                popularity INTEGER NOT NULL,
                spotify_track_id TEXT
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO tracks (
                track_id, title, artist, title_norm, artist_norm,
                bpm, key_name, camelot, genre, popularity, spotify_track_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            final_rows,
        )
        conn.execute(
            "CREATE INDEX idx_tracks_camelot_bpm_pop ON tracks (camelot, bpm, popularity DESC)"
        )
        conn.execute(
            "CREATE INDEX idx_tracks_bpm_pop ON tracks (bpm, popularity DESC)"
        )
        conn.execute(
            "CREATE INDEX idx_tracks_title_norm ON tracks (title_norm, popularity DESC)"
        )
        conn.execute("ANALYZE")
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_db_path, output_path)
    return rows_read, len(final_rows)


def download_dataset_csv(
    dest_path: Path,
    urls: Iterable[str] = DEFAULT_DATASET_URLS,
    timeout_sec: float = 60.0,
) -> str:
    """Streams the public track dataset CSV from the first reachable HTTPS mirror."""
    import httpx

    last_error: Optional[Exception] = None
    for url in urls:
        try:
            with httpx.Client(timeout=timeout_sec, follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    if resp.status_code != 200:
                        raise RuntimeError(f"HTTP {resp.status_code} from {url}")
                    total = 0
                    with dest_path.open("wb") as out:
                        for chunk in resp.iter_bytes(chunk_size=65536):
                            total += len(chunk)
                            if total > MAX_DOWNLOAD_BYTES:
                                raise RuntimeError(
                                    f"Dataset exceeded {MAX_DOWNLOAD_BYTES} bytes safety limit."
                                )
                            out.write(chunk)
            return url
        except Exception as exc:
            last_error = exc
            if dest_path.exists():
                dest_path.unlink()
            print(f"⚠ Mirror failed ({url}): {exc}", file=sys.stderr)

    raise RuntimeError(f"Failed to download track dataset from all mirrors: {last_error}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build Chromaflow's indexed local SQLite track database (data/tracks.db)."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Optional local CSV file to import instead of downloading from Hugging Face.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SQLITE_PATH,
        help=f"Target SQLite database path (default: {DEFAULT_SQLITE_PATH}).",
    )
    parser.add_argument(
        "--min-popularity",
        type=int,
        default=0,
        help="Optional minimum popularity threshold 0..100 (default: 0).",
    )
    args = parser.parse_args(argv)

    if args.csv is not None:
        if not args.csv.is_file():
            print(f"✖ CSV file not found: {args.csv}", file=sys.stderr)
            return 1
        print(f"Importing local CSV: {args.csv}")
        rows_read, tracks_written = build_sqlite_from_csv(
            args.csv,
            args.output,
            min_popularity=max(0, min(100, args.min_popularity)),
        )
    else:
        with tempfile.TemporaryDirectory(prefix="chromaflow-import-") as tmp_dir:
            tmp_csv = Path(tmp_dir) / "dataset.csv"
            print("Downloading Spotify Tracks Dataset (~20 MB) from Hugging Face...")
            used_url = download_dataset_csv(tmp_csv)
            print(f"✔ Downloaded from {used_url}")
            rows_read, tracks_written = build_sqlite_from_csv(
                tmp_csv,
                args.output,
                min_popularity=max(0, min(100, args.min_popularity)),
            )

    size_mb = args.output.stat().st_size / (1024 * 1024)
    print(
        f"✔ Imported {tracks_written:,} unique tracks (from {rows_read:,} CSV rows) "
        f"into {args.output} ({size_mb:.2f} MiB)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
