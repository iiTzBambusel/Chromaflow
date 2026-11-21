/**
 * Pure Camelot Wheel mapping & harmonic mixing helpers for all 24 keys
 * emitted by backend/dsp/key_detector.py. Zero DOM dependencies.
 */

const CANONICAL_CAMELOT_ENTRIES = [
  ["G# Minor", "1A", 1, "A"],
  ["B Major", "1B", 1, "B"],
  ["D# Minor", "2A", 2, "A"],
  ["F# Major", "2B", 2, "B"],
  ["A# Minor", "3A", 3, "A"],
  ["C# Major", "3B", 3, "B"],
  ["F Minor", "4A", 4, "A"],
  ["G# Major", "4B", 4, "B"],
  ["C Minor", "5A", 5, "A"],
  ["D# Major", "5B", 5, "B"],
  ["G Minor", "6A", 6, "A"],
  ["A# Major", "6B", 6, "B"],
  ["D Minor", "7A", 7, "A"],
  ["F Major", "7B", 7, "B"],
  ["A Minor", "8A", 8, "A"],
  ["C Major", "8B", 8, "B"],
  ["E Minor", "9A", 9, "A"],
  ["G Major", "9B", 9, "B"],
  ["B Minor", "10A", 10, "A"],
  ["D Major", "10B", 10, "B"],
  ["F# Minor", "11A", 11, "A"],
  ["A Major", "11B", 11, "B"],
  ["C# Minor", "12A", 12, "A"],
  ["E Major", "12B", 12, "B"],
];

const ENHARMONIC_TONIC_MAP = Object.freeze({
  C: "C",
  "C#": "C#",
  DB: "C#",
  D: "D",
  "D#": "D#",
  EB: "D#",
  E: "E",
  FB: "E",
  "E#": "F",
  F: "F",
  "F#": "F#",
  GB: "F#",
  G: "G",
  "G#": "G#",
  AB: "G#",
  A: "A",
  "A#": "A#",
  BB: "A#",
  B: "B",
  CB: "B",
  "B#": "C",
});

export const CAMELOT_BY_KEY = Object.freeze(
  Object.fromEntries(
    CANONICAL_CAMELOT_ENTRIES.map(([key, code]) => [key, code])
  )
);

export const KEY_BY_CAMELOT = Object.freeze(
  Object.fromEntries(
    CANONICAL_CAMELOT_ENTRIES.map(([key, code]) => [code, key])
  )
);

const DETAILS_BY_KEY = new Map(
  CANONICAL_CAMELOT_ENTRIES.map(([key, code, number, letter]) => [
    key,
    Object.freeze({ code, number, letter, key }),
  ])
);

function normalizeKeyName(rawKey) {
  if (typeof rawKey !== "string") {
    return null;
  }
  const trimmed = rawKey.trim().replace(/\s+/g, " ");
  if (!trimmed) {
    return null;
  }
  const match = /^([A-Ga-g])([#b]?)\s+(Major|Minor|Maj|Min)$/i.exec(trimmed);
  if (!match) {
    return null;
  }
  const rawTonic = `${match[1].toUpperCase()}${match[2] ? match[2].toUpperCase() : ""}`;
  const canonicalTonic = ENHARMONIC_TONIC_MAP[rawTonic];
  if (!canonicalTonic) {
    return null;
  }
  const rawMode = match[3].toLowerCase();
  const canonicalMode = rawMode.startsWith("maj") ? "Major" : "Minor";
  return `${canonicalTonic} ${canonicalMode}`;
}

/**
 * Look up Camelot metadata (`code`, `number`, `letter`, canonical `key`)
 * for a musical key string (including enharmonic flat aliases like `Ab Minor`).
 */
export function keyToCamelot(rawKey) {
  const normalized = normalizeKeyName(rawKey);
  if (!normalized) {
    return null;
  }
  return DETAILS_BY_KEY.get(normalized) ?? null;
}

/**
 * Format key display string as `"A Minor · 8A"`, or preserve non-empty
 * unknown text cleanly for safe `textContent` rendering.
 */
export function formatKeyWithCamelot(rawKey) {
  if (typeof rawKey !== "string") {
    return null;
  }
  const trimmed = rawKey.trim();
  if (!trimmed) {
    return null;
  }
  const info = keyToCamelot(trimmed);
  if (!info) {
    return trimmed;
  }
  return `${info.key} · ${info.code}`;
}

function wrapCamelotNumber(num) {
  return ((num - 1 + 12) % 12) + 1;
}

/**
 * Return harmonically compatible Camelot neighbors: `-1`, `same`, `+1`, `parallel`.
 */
export function getHarmonicMatches(rawKey) {
  const info = keyToCamelot(rawKey);
  if (!info) {
    return [];
  }
  const prevNum = wrapCamelotNumber(info.number - 1);
  const nextNum = wrapCamelotNumber(info.number + 1);
  const parallelLetter = info.letter === "A" ? "B" : "A";

  const specs = [
    { code: `${prevNum}${info.letter}`, relation: "-1" },
    { code: info.code, relation: "same" },
    { code: `${nextNum}${info.letter}`, relation: "+1" },
    { code: `${info.number}${parallelLetter}`, relation: "parallel" },
  ];

  return specs.map(({ code, relation }) => ({
    code,
    key: KEY_BY_CAMELOT[code],
    relation,
  }));
}

/**
 * Compute compatible rounded BPM corridor (`±3%` by default).
 */
export function computeBpmMatchRange(bpm, toleranceRatio = 0.03) {
  if (typeof bpm !== "number" || !Number.isFinite(bpm) || bpm <= 0) {
    return null;
  }
  const safeRatio =
    typeof toleranceRatio === "number" &&
    Number.isFinite(toleranceRatio) &&
    toleranceRatio > 0
      ? toleranceRatio
      : 0.03;
  return {
    center: Math.round(bpm),
    min: Math.round(bpm * (1 - safeRatio)),
    max: Math.round(bpm * (1 + safeRatio)),
    tolerancePercent: Math.round(safeRatio * 100),
  };
}
