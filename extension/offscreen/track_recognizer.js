import {
  ANALYSIS_STATES,
  BACKEND_BASE_URL,
  IDENTIFY_ENDPOINT,
  IDENTIFY_MIN_DURATION_SEC,
  IDENTIFY_TIMEOUT_MS,
  TRACK_STATES,
} from "../shared/config.js";

const COVER_PATH_RE = /^\/api\/cover\/([a-f0-9]{24})$/;

/**
 * Validates that a cover URL points strictly to the local backend cover proxy
 * and returns a normalized absolute http://localhost:8000/api/cover/<24-hex> URL.
 */
export function validateCoverProxyUrl(
  coverUrl,
  backendBaseUrl = BACKEND_BASE_URL
) {
  if (typeof coverUrl !== "string") {
    return null;
  }
  const trimmed = coverUrl.trim();
  if (!trimmed) {
    return null;
  }

  const normalizedBase = backendBaseUrl.replace(/\/+$/, "");
  const pathMatch = COVER_PATH_RE.exec(trimmed);
  if (pathMatch) {
    return `${normalizedBase}/api/cover/${pathMatch[1]}`;
  }

  if (trimmed.startsWith(`${normalizedBase}/api/cover/`)) {
    const suffix = trimmed.slice(normalizedBase.length);
    const fullMatch = COVER_PATH_RE.exec(suffix);
    if (fullMatch) {
      return `${normalizedBase}/api/cover/${fullMatch[1]}`;
    }
  }

  return null;
}

function normalizeTitle(rawTitle) {
  if (typeof rawTitle !== "string") {
    return null;
  }
  const cleaned = rawTitle.replace(/\s+/g, " ").trim();
  return cleaned ? cleaned.slice(0, 300) : null;
}

/**
 * Create a decoupled track recognition controller bound to an active streaming session.
 */
export function createTrackRecognizer({
  sessionId,
  tabTitle = null,
  endpoint = IDENTIFY_ENDPOINT,
  backendBaseUrl = BACKEND_BASE_URL,
  timeoutMs = IDENTIFY_TIMEOUT_MS,
  minDurationSec = IDENTIFY_MIN_DURATION_SEC,
  titleChangeDelayMs = 5500,
  fetchImpl = globalThis.fetch.bind(globalThis),
  onUpdate = null,
} = {}) {
  if (typeof sessionId !== "string" || !sessionId.trim()) {
    throw new TypeError("sessionId is required for createTrackRecognizer.");
  }

  let stopped = false;
  let inFlight = false;
  let inFlightController = null;
  let retryTimerId = null;
  let currentTabTitle = normalizeTitle(tabTitle);
  let lastAttemptRegimeEpoch = 0;
  let lastIdentifyAtMs = 0;
  let lastKnownDurationSec = 0;
  let pendingTitleFlushUntilMs = 0;
  const regimeTriggerMinIntervalMs = 10000;
  let lastSnapshot = {
    state: TRACK_STATES.IDLE,
    source: null,
    title: null,
    artist: null,
    genre: null,
    coverUrl: null,
    isProvisional: false,
    canUpgrade: true,
    scanAttempts: 0,
    maxScanAttempts: 3,
    nextRetrySec: null,
    scanning: false,
    cached: false,
    error: null,
    updatedAt: new Date().toISOString(),
  };

  function clearRetryTimer() {
    if (retryTimerId !== null) {
      clearTimeout(retryTimerId);
      retryTimerId = null;
    }
  }

  function emitUpdate(snapshot) {
    lastSnapshot = snapshot;
    if (typeof onUpdate === "function") {
      try {
        onUpdate(snapshot);
      } catch {
        // Isolate observer callback errors from recognizer loop
      }
    }
  }

  function scheduleRetry(delayMs) {
    clearRetryTimer();
    if (stopped || !Number.isFinite(delayMs) || delayMs <= 0) {
      return;
    }
    retryTimerId = setTimeout(() => {
      retryTimerId = null;
      void runIdentify({ force: false });
    }, delayMs);
  }

  async function runIdentify({ force = false } = {}) {
    if (stopped) {
      return lastSnapshot;
    }
    if (inFlight) {
      if (!force) {
        return lastSnapshot;
      }
      if (inFlightController) {
        try {
          inFlightController.abort();
        } catch {
          // Ignore abort errors when superseding an in-flight request
        }
      }
    }

    clearRetryTimer();
    inFlight = true;
    const reqController = new AbortController();
    inFlightController = reqController;
    const signal = AbortSignal.any([
      reqController.signal,
      AbortSignal.timeout(timeoutMs),
    ]);

    emitUpdate({
      ...lastSnapshot,
      scanning: true,
      error: null,
      updatedAt: new Date().toISOString(),
    });

    try {
      const response = await fetchImpl(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          tab_title: currentTabTitle,
          force: Boolean(force),
        }),
        cache: "no-store",
        signal,
      });

      if (stopped || inFlightController !== reqController) {
        return lastSnapshot;
      }

      if (!response.ok) {
        emitUpdate({
          ...lastSnapshot,
          scanning: false,
          error: `Track-Erkennung fehlgeschlagen (HTTP ${response.status}).`,
          updatedAt: new Date().toISOString(),
        });
        return lastSnapshot;
      }

      const data = await response.json();
      if (stopped || inFlightController !== reqController || !data || typeof data !== "object") {
        return lastSnapshot;
      }

      lastIdentifyAtMs = Date.now();
      const validCoverUrl = validateCoverProxyUrl(
        data.cover_url,
        backendBaseUrl
      );
      const isCooldownWithMatch =
        data.status === TRACK_STATES.COOLDOWN &&
        ((typeof data.title === "string" && data.title.trim().length > 0) ||
          (lastSnapshot.state === TRACK_STATES.MATCHED &&
            typeof lastSnapshot.title === "string" &&
            lastSnapshot.title.trim().length > 0));

      const nextSnapshot = isCooldownWithMatch
        ? {
            ...lastSnapshot,
            state: TRACK_STATES.MATCHED,
            source:
              typeof data.source === "string"
                ? data.source
                : lastSnapshot.source,
            title:
              typeof data.title === "string" ? data.title : lastSnapshot.title,
            artist:
              typeof data.artist === "string"
                ? data.artist
                : lastSnapshot.artist,
            genre:
              typeof data.genre === "string" ? data.genre : lastSnapshot.genre,
            coverUrl: validCoverUrl ?? lastSnapshot.coverUrl,
            isProvisional: Boolean(data.is_provisional),
            canUpgrade: Boolean(data.can_upgrade),
            scanAttempts:
              typeof data.scan_attempts === "number"
                ? data.scan_attempts
                : lastSnapshot.scanAttempts,
            maxScanAttempts:
              typeof data.max_scan_attempts === "number"
                ? data.max_scan_attempts
                : lastSnapshot.maxScanAttempts,
            nextRetrySec:
              typeof data.next_retry_sec === "number"
                ? data.next_retry_sec
                : null,
            scanning: false,
            cached: true,
            error: null,
            updatedAt: new Date().toISOString(),
          }
        : {
            state:
              typeof data.status === "string"
                ? data.status
                : TRACK_STATES.UNMATCHED,
            source: typeof data.source === "string" ? data.source : null,
            title: typeof data.title === "string" ? data.title : null,
            artist: typeof data.artist === "string" ? data.artist : null,
            genre: typeof data.genre === "string" ? data.genre : null,
            coverUrl: validCoverUrl,
            isProvisional: Boolean(data.is_provisional),
            canUpgrade: Boolean(data.can_upgrade),
            scanAttempts:
              typeof data.scan_attempts === "number" ? data.scan_attempts : 0,
            maxScanAttempts:
              typeof data.max_scan_attempts === "number"
                ? data.max_scan_attempts
                : 3,
            nextRetrySec:
              typeof data.next_retry_sec === "number"
                ? data.next_retry_sec
                : null,
            scanning: false,
            cached: Boolean(data.cached),
            error: null,
            updatedAt: new Date().toISOString(),
          };

      emitUpdate(nextSnapshot);

      if (
        !stopped &&
        (nextSnapshot.canUpgrade || nextSnapshot.source === "fingerprint") &&
        typeof nextSnapshot.nextRetrySec === "number" &&
        nextSnapshot.nextRetrySec > 0
      ) {
        scheduleRetry(nextSnapshot.nextRetrySec * 1000);
      }
      return nextSnapshot;
    } catch (err) {
      if (!stopped && inFlightController === reqController) {
        console.warn("[Chromaflow] track identify failed:", err);
        emitUpdate({
          ...lastSnapshot,
          scanning: false,
          error:
            err?.name === "TimeoutError" || err?.name === "AbortError"
              ? "Track-Erkennung Zeitüberschreitung."
              : "Track-Erkennung fehlgeschlagen.",
          updatedAt: new Date().toISOString(),
        });
      }
      return lastSnapshot;
    } finally {
      if (inFlightController === reqController) {
        inFlightController = null;
        inFlight = false;
      }
    }
  }

  function notifyAnalysis({ status, duration, regimeEpoch } = {}) {
    if (stopped) {
      return;
    }
    if (typeof duration === "number" && Number.isFinite(duration)) {
      lastKnownDurationSec = duration;
    }

    if (status === ANALYSIS_STATES.SILENT) {
      clearRetryTimer();
      if (typeof regimeEpoch === "number" && Number.isFinite(regimeEpoch)) {
        lastAttemptRegimeEpoch = regimeEpoch;
      }
      if (lastSnapshot.state !== TRACK_STATES.IDLE) {
        emitUpdate({
          state: TRACK_STATES.IDLE,
          source: null,
          title: null,
          artist: null,
          genre: null,
          coverUrl: null,
          isProvisional: false,
          canUpgrade: true,
          scanAttempts: 0,
          maxScanAttempts: 3,
          nextRetrySec: null,
          scanning: false,
          cached: false,
          error: null,
          updatedAt: new Date().toISOString(),
        });
      }
      return;
    }

    const readyForIdentify =
      (status === ANALYSIS_STATES.OK || status === ANALYSIS_STATES.BUFFERING) &&
      lastKnownDurationSec >= minDurationSec;
    if (!readyForIdentify) {
      return;
    }

    if (
      typeof regimeEpoch === "number" &&
      Number.isFinite(regimeEpoch) &&
      regimeEpoch > lastAttemptRegimeEpoch
    ) {
      lastAttemptRegimeEpoch = regimeEpoch;
      const nowMs = Date.now();
      if (nowMs < pendingTitleFlushUntilMs) {
        return;
      }
      const elapsedMs = nowMs - lastIdentifyAtMs;
      if (!inFlight && elapsedMs >= regimeTriggerMinIntervalMs) {
        clearRetryTimer();
        void runIdentify({ force: false });
      } else {
        const deferMs = Math.max(4000, regimeTriggerMinIntervalMs - elapsedMs);
        scheduleRetry(deferMs);
      }
      return;
    }

    if (
      !inFlight &&
      retryTimerId === null &&
      (lastSnapshot.state === TRACK_STATES.IDLE ||
        lastSnapshot.state === TRACK_STATES.BUFFERING ||
        lastSnapshot.canUpgrade)
    ) {
      void runIdentify({ force: false });
    }
  }

  function setTabTitle(newTitle) {
    const normalized = normalizeTitle(newTitle);
    if (normalized === currentTabTitle) {
      return;
    }
    const hadPreviousTitle = currentTabTitle !== null;
    currentTabTitle = normalized;
    if (stopped || !normalized) {
      return;
    }

    if (hadPreviousTitle) {
      clearRetryTimer();
      if (inFlightController) {
        try {
          inFlightController.abort();
        } catch {
          // Ignore abort errors on title transition
        }
        inFlightController = null;
      }
      inFlight = false;
      emitUpdate({
        state: TRACK_STATES.BUFFERING,
        source: null,
        title: null,
        artist: null,
        genre: null,
        coverUrl: null,
        isProvisional: false,
        canUpgrade: true,
        scanAttempts: 0,
        maxScanAttempts: 3,
        nextRetrySec: null,
        scanning: false,
        cached: false,
        error: null,
        updatedAt: new Date().toISOString(),
      });
      const flushDelayMs = Math.max(0, Number(titleChangeDelayMs) || 0);
      pendingTitleFlushUntilMs = Date.now() + flushDelayMs;
      if (flushDelayMs > 0) {
        scheduleRetry(flushDelayMs);
      } else {
        void runIdentify({ force: false });
      }
      return;
    }

    if (
      !inFlight &&
      lastKnownDurationSec >= minDurationSec &&
      (!lastSnapshot.title || lastSnapshot.isProvisional)
    ) {
      clearRetryTimer();
      void runIdentify({ force: false });
    }
  }

  async function identifyNow({ force = true } = {}) {
    return runIdentify({ force });
  }

  function stop() {
    stopped = true;
    clearRetryTimer();
    if (inFlightController) {
      try {
        inFlightController.abort();
      } catch {
        // Ignore abort errors on teardown
      }
      inFlightController = null;
    }
  }

  return {
    notifyAnalysis,
    setTabTitle,
    identifyNow,
    stop,
    getState: () => ({
      stopped,
      inFlight,
      tabTitle: currentTabTitle,
      lastSnapshot,
    }),
  };
}
