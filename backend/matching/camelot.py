"""Canonical Camelot Wheel mapping and harmonic relation helpers for matching."""

from dataclasses import dataclass
import re
from typing import Literal, Optional

CamelotRelation = Literal["same", "-1", "+1", "parallel", "energy_boost", "any"]

CANONICAL_CAMELOT_ENTRIES: tuple[tuple[str, str, int, str], ...] = (
    ("G# Minor", "1A", 1, "A"),
    ("B Major", "1B", 1, "B"),
    ("D# Minor", "2A", 2, "A"),
    ("F# Major", "2B", 2, "B"),
    ("A# Minor", "3A", 3, "A"),
    ("C# Major", "3B", 3, "B"),
    ("F Minor", "4A", 4, "A"),
    ("G# Major", "4B", 4, "B"),
    ("C Minor", "5A", 5, "A"),
    ("D# Major", "5B", 5, "B"),
    ("G Minor", "6A", 6, "A"),
    ("A# Major", "6B", 6, "B"),
    ("D Minor", "7A", 7, "A"),
    ("F Major", "7B", 7, "B"),
    ("A Minor", "8A", 8, "A"),
    ("C Major", "8B", 8, "B"),
    ("E Minor", "9A", 9, "A"),
    ("G Major", "9B", 9, "B"),
    ("B Minor", "10A", 10, "A"),
    ("D Major", "10B", 10, "B"),
    ("F# Minor", "11A", 11, "A"),
    ("A Major", "11B", 11, "B"),
    ("C# Minor", "12A", 12, "A"),
    ("E Major", "12B", 12, "B"),
)

# Spotify / standard MIDI pitch-class order (0 = C, ..., 11 = B)
PITCH_CLASS_TONICS: tuple[str, ...] = (
    "C",
    "C#",
    "D",
    "D#",
    "E",
    "F",
    "F#",
    "G",
    "G#",
    "A",
    "A#",
    "B",
)

_ENHARMONIC_TONIC_MAP: dict[str, str] = {
    "C": "C",
    "C#": "C#",
    "DB": "C#",
    "D": "D",
    "D#": "D#",
    "EB": "D#",
    "E": "E",
    "FB": "E",
    "E#": "F",
    "F": "F",
    "F#": "F#",
    "GB": "F#",
    "G": "G",
    "G#": "G#",
    "AB": "G#",
    "A": "A",
    "A#": "A#",
    "BB": "A#",
    "B": "B",
    "CB": "B",
    "B#": "C",
}

_KEY_TEXT_RE = re.compile(r"^([A-Ga-g])([#b]?)\s*(Major|Minor|Maj|Min|m)?$", re.IGNORECASE)
_CAMELOT_CODE_RE = re.compile(r"^(1[0-2]|[1-9])([AB])$", re.IGNORECASE)


@dataclass(frozen=True)
class CamelotInfo:
    """Normalized musical key and its Camelot Wheel coordinates."""

    key: str
    code: str
    number: int
    letter: str


DETAILS_BY_KEY: dict[str, CamelotInfo] = {
    key: CamelotInfo(key=key, code=code, number=number, letter=letter)
    for key, code, number, letter in CANONICAL_CAMELOT_ENTRIES
}

DETAILS_BY_CODE: dict[str, CamelotInfo] = {
    code: info for info in DETAILS_BY_KEY.values() for code in (info.code,)
}

CAMELOT_BY_KEY: dict[str, str] = {key: info.code for key, info in DETAILS_BY_KEY.items()}
KEY_BY_CAMELOT: dict[str, str] = {code: info.key for code, info in DETAILS_BY_CODE.items()}


def _wrap_camelot_number(number: int) -> int:
    return ((number - 1) % 12) + 1


def pitch_mode_to_key(pitch_class: int, mode: int) -> Optional[str]:
    """Converts pitch class (0=C..11=B) and mode (0=Minor, 1=Major) to canonical key name."""
    if not isinstance(pitch_class, int) or not isinstance(mode, int):
        return None
    if pitch_class < 0 or pitch_class > 11 or mode not in (0, 1):
        return None
    tonic = PITCH_CLASS_TONICS[pitch_class]
    quality = "Major" if mode == 1 else "Minor"
    return f"{tonic} {quality}"


def normalize_key_name(raw_key: Optional[str]) -> Optional[str]:
    """Normalizes musical key strings (including enharmonic flats or Camelot codes)."""
    if not isinstance(raw_key, str):
        return None
    cleaned = " ".join(raw_key.strip().split())
    if not cleaned:
        return None

    camelot_match = _CAMELOT_CODE_RE.fullmatch(cleaned)
    if camelot_match:
        code = f"{int(camelot_match.group(1))}{camelot_match.group(2).upper()}"
        return KEY_BY_CAMELOT.get(code)

    match = _KEY_TEXT_RE.fullmatch(cleaned)
    if not match:
        return None

    raw_tonic = f"{match.group(1).upper()}{match.group(2).upper()}"
    canonical_tonic = _ENHARMONIC_TONIC_MAP.get(raw_tonic)
    if not canonical_tonic:
        return None

    raw_mode = (match.group(3) or "Major").lower()
    canonical_mode = "Minor" if raw_mode in {"minor", "min", "m"} else "Major"
    return f"{canonical_tonic} {canonical_mode}"


def key_to_camelot(raw_key: Optional[str]) -> Optional[CamelotInfo]:
    """Looks up CamelotInfo for a key name or Camelot code, returning None if invalid."""
    normalized = normalize_key_name(raw_key)
    if normalized is None:
        return None
    return DETAILS_BY_KEY.get(normalized)


def get_compatible_camelots(
    raw_key: Optional[str],
    *,
    include_energy_boost: bool = True,
) -> dict[str, CamelotRelation]:
    """Returns a mapping of compatible Camelot codes to their harmonic relation."""
    info = key_to_camelot(raw_key)
    if info is None:
        return {}

    prev_num = _wrap_camelot_number(info.number - 1)
    next_num = _wrap_camelot_number(info.number + 1)
    parallel_letter = "B" if info.letter == "A" else "A"

    compatible: dict[str, CamelotRelation] = {
        f"{prev_num}{info.letter}": "-1",
        info.code: "same",
        f"{next_num}{info.letter}": "+1",
        f"{info.number}{parallel_letter}": "parallel",
    }
    if include_energy_boost:
        boost_num = _wrap_camelot_number(info.number + 2)
        compatible[f"{boost_num}{info.letter}"] = "energy_boost"
    return compatible


def get_core_camelot_list(raw_key: Optional[str]) -> list[str]:
    """Returns the 4 primary harmonic mixing Camelot codes: -1, same, +1, parallel."""
    info = key_to_camelot(raw_key)
    if info is None:
        return []
    prev_num = _wrap_camelot_number(info.number - 1)
    next_num = _wrap_camelot_number(info.number + 1)
    parallel_letter = "B" if info.letter == "A" else "A"
    return [
        f"{prev_num}{info.letter}",
        info.code,
        f"{next_num}{info.letter}",
        f"{info.number}{parallel_letter}",
    ]
