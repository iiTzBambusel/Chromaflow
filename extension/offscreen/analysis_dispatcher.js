import {
  ANALYSIS_STATES,
  ANALYSIS_TIMEOUT_MS,
  ANALYZE_ENDPOINT,
  BACKEND_ALLOWED_SAMPLE_RATES,
  BACKOFF_BASE_MS,
  BACKOFF_MAX_MS,
  DISPATCH_INTERVAL_MS,
  MAX_UPLOAD_BYTES,
  MIN_CHUNK_DURATION_SEC,
  RESAMPLE_CONTEXT_PAD_SEC,
  SESSION_DELETE_TIMEOUT_MS,
  SESSIONS_ENDPOINT,
  TARGET_ANALYSIS_SAMPLE_RATE,
} from "../shared/config.js";
import {
  computeResampleAlignment,
  encodeWavPcm16,
  resampleMonoPcm,
} from "./pcm_buffer.js";

const VALID_ANALYZE_STATUSES = new Set([
  ANALYSIS_STATES.OK,
  ANALYSIS_STATES.BUFFERING,
  ANALYSIS_STATES.SILENT,
]);

export function parseRetryAfterMs(headerValue) {
  if (typeof headerValue !== "string") {
    return null;
  }
  const trimmed = headerValue.trim();
  if (!trimmed) {
    return null;
  }

  if (/^\d+(?:\.\d+)?$/.test(trimmed)) {
    const seconds = Number(trimmed);
    if (Number.isFinite(seconds)) {
      return Math.max(1000, Math.min(30000, Math.round(seconds * 1000)));
    }
  }

  const parsedMs = Date.parse(trimmed);
  if (Number.isFinite(parsedMs)) {
    const deltaMs = parsedMs - Date.now();
    return Math.max(1000, Math.min(30000, Math.round(deltaMs)));
  }

  return null;
}

export function computeBackoffMs(
  retryAttempt,
  {
    baseMs = BACKOFF_BASE_MS,
    maxMs = BACKOFF_MAX_MS,
    retryAfterMs = null,
  } = {}
) {
  const expDelay = Math.min(
    maxMs,
    baseMs * 2 ** Math.max(0, retryAttempt - 1)
  );
  if (typeof retryAfterMs === "number" && Number.isFinite(retryAfterMs)) {
    return Math.max(expDelay, Math.min(30000, retryAfterMs));
  }
  return expDelay;
}

export function validateAnalyzePayload(data) {
  if (!data || typeof data !== "object") {
    return false;
  }
  if (!VALID_ANALYZE_STATUSES.has(data.status)) {
    return false;
  }
  if (
    typeof data.confidence !== "number" ||
    !Number.isFinite(data.confidence) ||
    typeof data.duration !== "number" ||
    !Number.isFinite(data.duration) ||
    typeof data.sample_rate !== "number" ||
    !Number.isFinite(data.sample_rate)
  ) {
    return false;
  }
  if (
    data.bpm !== null &&
    (typeof data.bpm !== "number" || !Number.isFinite(data.bpm))
  ) {
    return false;
  }
  if (data.key !== null && typeof data.key !== "string") {
    return false;
  }
  return true;
}

export function classifyDispatchFailure({
  httpStatus = null,
  detail = null,
  retryAfterMs = null,
  error = null,
} = {}) {
  const detailSuffix =
    typeof detail === "string" && detail.trim() ? `: ${detail.trim()}` : "";

  if (httpStatus === 400) {
    return {
      retryable: false,
      state: ANALYSIS_STATES.ERROR,
      httpStatus: 400,
      retryAfterMs: null,
      message: `Ungültige Audio-Anfrage vom Backend abgelehnt (HTTP 400${detailSuffix}).`,
    };
  }
  if (httpStatus === 403) {
    return {
      retryable: false,
      state: ANALYSIS_STATES.ERROR,
      httpStatus: 403,
      retryAfterMs: null,
      message:
        "Zugriff vom Backend blockiert (HTTP 403 – Origin oder Token nicht autorisiert).",
    };
  }
  if (httpStatus === 413) {
    return {
      retryable: false,
      state: ANALYSIS_STATES.ERROR,
      httpStatus: 413,
      retryAfterMs: null,
      message:
        "Audio-Chunk überschreitet das Upload-Limit des Backends (HTTP 413).",
    };
  }
  if (httpStatus === 503) {
    return {
      retryable: true,
      state: ANALYSIS_STATES.RECONNECTING,
      httpStatus: 503,
      retryAfterMs,
      message:
        "Backend vorübergehend nicht verfügbar (HTTP 503) – automatischer Reconnect läuft…",
    };
  }
  if (httpStatus === 429) {
    return {
      retryable: true,
      state: ANALYSIS_STATES.RECONNECTING,
      httpStatus: 429,
      retryAfterMs,
      message:
        "Backend-Rate-Limit erreicht (HTTP 429) – automatischer Reconnect läuft…",
    };
  }
  if (typeof httpStatus === "number" && httpStatus >= 500 && httpStatus < 600) {
    return {
      retryable: true,
      state: ANALYSIS_STATES.RECONNECTING,
      httpStatus,
      retryAfterMs,
      message: `Backend-Serverfehler (HTTP ${httpStatus}) – automatischer Reconnect läuft…`,
    };
  }
  if (typeof httpStatus === "number" && httpStatus >= 400 && httpStatus < 500) {
    return {
      retryable: false,
      state: ANALYSIS_STATES.ERROR,
      httpStatus,
      retryAfterMs: null,
      message: `Anfrage vom Backend abgelehnt (HTTP ${httpStatus}${detailSuffix}).`,
    };
  }
  if (error?.name === "AbortError") {
    return {
      retryable: true,
      state: ANALYSIS_STATES.RECONNECTING,
      httpStatus: null,
      retryAfterMs: null,
      message: "Zeitüberschreitung bei der Backend-Analyse – verbinde erneut…",
    };
  }

  return {
    retryable: true,
    state: ANALYSIS_STATES.RECONNECTING,
    httpStatus: null,
    retryAfterMs: null,
    message: "Backend nicht erreichbar – automatischer Reconnect läuft…",
  };
}

/**
 * Create a single-flight streaming dispatcher that resamples pending PCM windows,
 * encodes 16-bit WAV chunks, sends them under a random UUID session, and handles
 * fatal (400/403/413) vs. transient (503/offline) failures with exponential backoff.
 */
export function createAnalysisDispatcher({
  sampleRate,
  buffer,
  endpoint = ANALYZE_ENDPOINT,
  sessionsEndpoint = SESSIONS_ENDPOINT,
  dispatchIntervalMs = DISPATCH_INTERVAL_MS,
  minChunkDurationSec = MIN_CHUNK_DURATION_SEC,
  requestTimeoutMs = ANALYSIS_TIMEOUT_MS,
  sessionDeleteTimeoutMs = SESSION_DELETE_TIMEOUT_MS,
  maxUploadBytes = MAX_UPLOAD_BYTES,
  targetSampleRate = TARGET_ANALYSIS_SAMPLE_RATE,
  backoffBaseMs = BACKOFF_BASE_MS,
  backoffMaxMs = BACKOFF_MAX_MS,
  fetchImpl = globalThis.fetch.bind(globalThis),
  onUpdate = null,
}) {
  if (!buffer || typeof buffer.extractPending !== "function") {
    throw new TypeError("buffer with extractPending() is required.");
  }

  const sessionId = crypto.randomUUID();
  const roundedSampleRate = Math.round(sampleRate);
  const roundedTargetRate = Math.round(targetSampleRate);
  const needsResampling = !(
    roundedSampleRate <= roundedTargetRate &&
    BACKEND_ALLOWED_SAMPLE_RATES.includes(roundedSampleRate)
  );
  const resampleAlignment = needsResampling
    ? computeResampleAlignment(roundedSampleRate, roundedTargetRate)
    : { stepSrc: 1, stepDst: 1, exact: true };
  let stopped = false;
  let started = false;
  let needsReset = true;
  let hasAttemptedRequest = false;
  let retryCount = 0;
  let chunksSent = 0;
  let timerId = null;
  let inFlightController = null;
  let stopPromise = null;
  let lastGoodResult = null;
  let lastSnapshot = null;

  function clearScheduledTimer() {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
  }

  function emitUpdate(snapshot) {
    lastSnapshot = snapshot;
    if (typeof onUpdate === "function") {
      try {
        onUpdate(snapshot);
      } catch {
        // Isolate observer callback errors from dispatcher loop
      }
    }
  }

  function scheduleNext(delayMs) {
    clearScheduledTimer();
    if (stopped) {
      return;
    }
    timerId = setTimeout(() => {
      timerId = null;
      void runCycle();
    }, delayMs);
  }

  function handleFailure(classification) {
    if (stopped) {
      return;
    }

    needsReset = true;

    if (classification.retryable) {
      retryCount += 1;
      const delayMs = computeBackoffMs(retryCount, {
        baseMs: backoffBaseMs,
        maxMs: backoffMaxMs,
        retryAfterMs: classification.retryAfterMs,
      });

      emitUpdate({
        state: ANALYSIS_STATES.RECONNECTING,
        bpm: lastGoodResult?.bpm ?? null,
        key: lastGoodResult?.key ?? null,
        confidence: lastGoodResult?.confidence ?? null,
        keyConfidence: lastGoodResult?.keyConfidence ?? null,
        bpmConfidence: lastGoodResult?.bpmConfidence ?? null,
        duration: lastGoodResult?.duration ?? null,
        sampleRate: lastGoodResult?.sampleRate ?? null,
        bufferedSec: buffer.durationSec,
        chunksSent,
        retryCount,
        nextRetryMs: delayMs,
        httpStatus: classification.httpStatus,
        error: classification.message,
        updatedAt: new Date().toISOString(),
      });

      scheduleNext(delayMs);
      return;
    }

    stopped = true;
    clearScheduledTimer();
    emitUpdate({
      state: ANALYSIS_STATES.ERROR,
      bpm: null,
      key: null,
      confidence: null,
      keyConfidence: null,
      bpmConfidence: null,
      duration: null,
      sampleRate: null,
      bufferedSec: buffer.durationSec,
      chunksSent,
      retryCount,
      nextRetryMs: null,
      httpStatus: classification.httpStatus,
      error: classification.message,
      updatedAt: new Date().toISOString(),
    });
  }

  async function runCycle() {
    if (stopped) {
      return;
    }

    const extracted = buffer.extractPending({
      forceFullWindow: needsReset,
      minDurationSec: minChunkDurationSec,
      contextPadSec: needsResampling ? RESAMPLE_CONTEXT_PAD_SEC : 0,
      alignQuantum: needsResampling ? resampleAlignment.stepSrc : 1,
    });

    if (!extracted) {
      scheduleNext(Math.min(dispatchIntervalMs, 300));
      return;
    }

    let wavBytes;
    try {
      const resampled = await resampleMonoPcm(
        extracted.samples,
        sampleRate,
        targetSampleRate,
        {
          trimStartSamples: extracted.leftPadSamples || 0,
          trimEndSamples: extracted.rightPadSamples || 0,
        }
      );
      if (stopped) {
        return;
      }
      wavBytes = encodeWavPcm16(resampled.samples, resampled.sampleRate);
    } catch (err) {
      handleFailure({
        retryable: false,
        state: ANALYSIS_STATES.ERROR,
        httpStatus: null,
        retryAfterMs: null,
        message:
          err?.message || "Audio-Resampling oder WAV-Kodierung fehlgeschlagen.",
      });
      return;
    }

    if (wavBytes.byteLength > maxUploadBytes) {
      handleFailure(classifyDispatchFailure({ httpStatus: 413 }));
      return;
    }

    const url = new URL(endpoint);
    url.searchParams.set("session_id", sessionId);
    url.searchParams.set(
      "reset",
      String(needsReset || extracted.isFullWindow)
    );

    const reqController = new AbortController();
    inFlightController = reqController;
    const timeoutId = setTimeout(
      () => reqController.abort(),
      requestTimeoutMs
    );
    hasAttemptedRequest = true;

    let response;
    try {
      response = await fetchImpl(url.toString(), {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wavBytes,
        cache: "no-store",
        signal: reqController.signal,
      });
    } catch (err) {
      clearTimeout(timeoutId);
      if (inFlightController === reqController) {
        inFlightController = null;
      }
      if (stopped) {
        return;
      }
      handleFailure(classifyDispatchFailure({ error: err }));
      return;
    }

    if (stopped) {
      clearTimeout(timeoutId);
      if (inFlightController === reqController) {
        inFlightController = null;
      }
      return;
    }

    if (!response.ok) {
      let detail = null;
      try {
        const errJson = await response.json();
        if (typeof errJson?.detail === "string") {
          detail = errJson.detail;
        }
      } catch {
        // Error body may not be JSON
      } finally {
        clearTimeout(timeoutId);
        if (inFlightController === reqController) {
          inFlightController = null;
        }
      }
      if (stopped) {
        return;
      }

      const retryAfterMs = parseRetryAfterMs(
        response.headers?.get?.("retry-after")
      );
      handleFailure(
        classifyDispatchFailure({
          httpStatus: response.status,
          detail,
          retryAfterMs,
        })
      );
      return;
    }

    let data = null;
    try {
      data = await response.json();
    } catch {
      clearTimeout(timeoutId);
      if (inFlightController === reqController) {
        inFlightController = null;
      }
      if (stopped) {
        return;
      }
      handleFailure({
        retryable: true,
        state: ANALYSIS_STATES.RECONNECTING,
        httpStatus: response.status,
        retryAfterMs: null,
        message: "Ungültige JSON-Antwort vom lokalen Backend.",
      });
      return;
    }

    clearTimeout(timeoutId);
    if (inFlightController === reqController) {
      inFlightController = null;
    }
    if (stopped) {
      return;
    }

    if (!validateAnalyzePayload(data)) {
      handleFailure({
        retryable: true,
        state: ANALYSIS_STATES.RECONNECTING,
        httpStatus: response.status,
        retryAfterMs: null,
        message: "Ungültige Analyse-Antwort vom lokalen Backend.",
      });
      return;
    }

    buffer.acknowledge(extracted.targetAck);
    needsReset = false;
    retryCount = 0;
    chunksSent += 1;

    const snapshot = {
      state: data.status,
      bpm: data.bpm,
      key: data.key,
      confidence: data.confidence,
      keyConfidence:
        typeof data.key_confidence === "number" ? data.key_confidence : 0,
      bpmConfidence:
        typeof data.bpm_confidence === "number" ? data.bpm_confidence : 0,
      duration: data.duration,
      sampleRate: data.sample_rate,
      regimeEpoch:
        typeof data.regime_epoch === "number" &&
        Number.isFinite(data.regime_epoch)
          ? data.regime_epoch
          : 0,
      bufferedSec: buffer.durationSec,
      chunksSent,
      retryCount: 0,
      nextRetryMs: null,
      httpStatus: response.status,
      error: null,
      updatedAt: new Date().toISOString(),
    };

    if (
      data.status === ANALYSIS_STATES.OK ||
      data.status === ANALYSIS_STATES.BUFFERING
    ) {
      lastGoodResult = {
        bpm: snapshot.bpm,
        key: snapshot.key,
        confidence: snapshot.confidence,
        keyConfidence: snapshot.keyConfidence,
        bpmConfidence: snapshot.bpmConfidence,
        duration: snapshot.duration,
        sampleRate: snapshot.sampleRate,
        regimeEpoch: snapshot.regimeEpoch,
      };
    } else if (data.status === ANALYSIS_STATES.SILENT) {
      lastGoodResult = null;
    }

    emitUpdate(snapshot);
    scheduleNext(dispatchIntervalMs);
  }

  function start() {
    if (started || stopped) {
      return;
    }
    started = true;
    scheduleNext(dispatchIntervalMs);
  }

  async function stop() {
    if (stopPromise) {
      return stopPromise;
    }

    stopped = true;
    clearScheduledTimer();
    if (inFlightController) {
      try {
        inFlightController.abort();
      } catch {
        // Ignore abort errors
      }
      inFlightController = null;
    }

    stopPromise = (async () => {
      if (!hasAttemptedRequest || !sessionsEndpoint) {
        return;
      }
      const deleteUrl = `${sessionsEndpoint.replace(/\/+$/, "")}/${encodeURIComponent(sessionId)}`;
      const deleteController = new AbortController();
      const timeoutId = setTimeout(
        () => deleteController.abort(),
        sessionDeleteTimeoutMs
      );
      try {
        await fetchImpl(deleteUrl, {
          method: "DELETE",
          cache: "no-store",
          signal: deleteController.signal,
        });
      } catch {
        // Best-effort cleanup; backend TTL also evicts idle sessions
      } finally {
        clearTimeout(timeoutId);
      }
    })();

    return stopPromise;
  }

  return {
    sessionId,
    start,
    stop,
    getState: () => ({
      stopped,
      retryCount,
      chunksSent,
      needsReset,
      lastSnapshot,
    }),
  };
}
