/**
 * On-demand HTTP client for POST /api/matches with query deduplication,
 * AbortController cancellation, and strict platform URL validation.
 */

import {
  MATCHES_DEFAULT_LIMIT,
  MATCHES_ENDPOINT,
  MATCHES_TIMEOUT_MS,
} from "./config.js";
import { validatePlatformUrl } from "./platform_links.js";

function normalizeString(value) {
  if (typeof value !== "string") {
    return null;
  }
  const cleaned = value.replace(/\s+/g, " ").trim();
  return cleaned || null;
}

/**
 * Builds a stable deduplication key so tiny sub-BPM jitter does not trigger redundant fetches.
 */
export function buildMatchQueryKey({
  bpm = null,
  key = null,
  genre = null,
  excludeTitle = null,
  excludeArtist = null,
} = {}) {
  const roundedBpm =
    typeof bpm === "number" && Number.isFinite(bpm) && bpm > 0
      ? String(Math.round(bpm))
      : "";
  const normKey = normalizeString(key)?.toLowerCase() ?? "";
  const normTitle = normalizeString(excludeTitle)?.toLowerCase() ?? "";
  const normArtist = normalizeString(excludeArtist)?.toLowerCase() ?? "";
  if (!roundedBpm && !normKey && !(normTitle && normArtist)) {
    return null;
  }
  const normGenre = normalizeString(genre)?.toLowerCase() ?? "";
  return `${roundedBpm}|${normKey}|${normGenre}|${normTitle}|${normArtist}`;
}

function sanitizeMatchItem(rawItem) {
  if (!rawItem || typeof rawItem !== "object") {
    return null;
  }
  const title = normalizeString(rawItem.title);
  const artist = normalizeString(rawItem.artist);
  if (!title || !artist) {
    return null;
  }

  const bpm =
    typeof rawItem.bpm === "number" && Number.isFinite(rawItem.bpm) && rawItem.bpm > 0
      ? rawItem.bpm
      : null;
  const camelot = normalizeString(rawItem.camelot) ?? "—";
  const key = normalizeString(rawItem.key) ?? "—";
  const genre = normalizeString(rawItem.genre) ?? "Electronic";
  const rawLinks = rawItem.links && typeof rawItem.links === "object" ? rawItem.links : {};

  const links = {
    spotify: validatePlatformUrl(rawLinks.spotify, "spotify"),
    youtube: validatePlatformUrl(rawLinks.youtube, "youtube"),
    soundcloud: validatePlatformUrl(rawLinks.soundcloud, "soundcloud"),
  };

  return {
    id: normalizeString(rawItem.id) ?? `${artist}:${title}`,
    title,
    artist,
    bpm,
    key,
    camelot,
    genre,
    score:
      typeof rawItem.score === "number" && Number.isFinite(rawItem.score)
        ? Math.max(0, Math.min(1, rawItem.score))
        : 0,
    camelotRelation: normalizeString(rawItem.camelot_relation) ?? "any",
    bpmDelta:
      typeof rawItem.bpm_delta === "number" && Number.isFinite(rawItem.bpm_delta)
        ? rawItem.bpm_delta
        : 0,
    coverUrl: normalizeString(rawItem.cover_url),
    links,
  };
}

export function createMatchClient({
  endpoint = MATCHES_ENDPOINT,
  timeoutMs = MATCHES_TIMEOUT_MS,
  defaultLimit = MATCHES_DEFAULT_LIMIT,
  fetchImpl = globalThis.fetch.bind(globalThis),
} = {}) {
  let activeController = null;
  let requestSeq = 0;

  function abort() {
    if (activeController) {
      try {
        activeController.abort();
      } catch {
        // Ignore already-aborted controller
      }
      activeController = null;
    }
  }

  async function fetchMatches({
    bpm = null,
    key = null,
    genre = null,
    excludeTitle = null,
    excludeArtist = null,
    excludeIds = [],
    bpmTolerance = 0.03,
    limit = defaultLimit,
    variationSeed = 0,
  } = {}) {
    abort();
    const mySeq = ++requestSeq;
    const controller = new AbortController();
    activeController = controller;
    const signal = AbortSignal.any([
      controller.signal,
      AbortSignal.timeout(timeoutMs),
    ]);

    const payload = {
      bpm: typeof bpm === "number" && Number.isFinite(bpm) && bpm > 0 ? bpm : null,
      key: normalizeString(key),
      genre: normalizeString(genre),
      exclude_title: normalizeString(excludeTitle),
      exclude_artist: normalizeString(excludeArtist),
      exclude_ids: Array.isArray(excludeIds)
        ? excludeIds.filter((id) => typeof id === "string" && id.trim()).slice(0, 64)
        : [],
      bpm_tolerance: bpmTolerance,
      limit,
      variation_seed: Math.max(0, Math.floor(Number(variationSeed) || 0)),
    };

    try {
      const response = await fetchImpl(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        cache: "no-store",
        signal,
      });

      if (mySeq !== requestSeq) {
        return { ok: false, stale: true };
      }

      if (!response.ok) {
        return {
          ok: false,
          stale: false,
          httpStatus: response.status,
          error: `Track-Matches fehlgeschlagen (HTTP ${response.status}).`,
        };
      }

      const data = await response.json();
      if (mySeq !== requestSeq) {
        return { ok: false, stale: true };
      }
      if (!data || typeof data !== "object") {
        return {
          ok: false,
          stale: false,
          error: "Ungültige Match-Antwort vom Backend.",
        };
      }

      const matches = Array.isArray(data.matches)
        ? data.matches.map(sanitizeMatchItem).filter(Boolean)
        : [];

      return {
        ok: true,
        stale: false,
        status: typeof data.status === "string" ? data.status : "empty",
        anchorSource:
          data.anchor_source === "catalog_track"
            ? "catalog_track"
            : "live_analysis",
        anchorBpm:
          typeof data.query_bpm === "number" && Number.isFinite(data.query_bpm)
            ? data.query_bpm
            : null,
        anchorKey: normalizeString(data.query_key),
        anchorCamelot: normalizeString(data.query_camelot),
        anchorGenre: normalizeString(data.anchor_genre),
        compatibleCamelots: Array.isArray(data.compatible_camelots)
          ? data.compatible_camelots.filter((c) => typeof c === "string")
          : [],
        catalogSource:
          data.catalog_source === "sqlite" ? "sqlite" : "seed",
        catalogSize:
          typeof data.catalog_size === "number" && Number.isFinite(data.catalog_size)
            ? data.catalog_size
            : 0,
        totalCandidates:
          typeof data.total_candidates === "number" &&
          Number.isFinite(data.total_candidates)
            ? data.total_candidates
            : matches.length,
        matches,
        error: null,
      };
    } catch (err) {
      if (mySeq !== requestSeq) {
        return { ok: false, stale: true };
      }
      return {
        ok: false,
        stale: false,
        error:
          err?.name === "TimeoutError" || err?.name === "AbortError"
            ? "Track-Matches Zeitüberschreitung."
            : "Track-Matches konnten nicht geladen werden.",
      };
    } finally {
      if (activeController === controller) {
        activeController = null;
      }
    }
  }

  return {
    fetchMatches,
    abort,
  };
}
