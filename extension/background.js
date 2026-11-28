import {
  ANALYSIS_STATES,
  BADGE_STYLE,
  CAPTURE_STATES,
  EXPECTED_SERVICE_NAME,
  HEALTH_ENDPOINT,
  HEALTH_STATES,
  HEALTH_TIMEOUT_MS,
  MSG_TARGETS,
  MSG_TYPES,
  OFFSCREEN_DOCUMENT_PATH,
  STORAGE_KEYS,
  TRACK_STATES,
} from "./shared/config.js";

let creatingOffscreenPromise = null;
let captureOpQueue = Promise.resolve();
const VALID_ANALYSIS_STATES = new Set(Object.values(ANALYSIS_STATES));
const VALID_TRACK_STATES = new Set(Object.values(TRACK_STATES));

function enqueueCaptureOp(task) {
  const nextOp = captureOpQueue.then(task, task);
  captureOpQueue = nextOp.catch(() => {});
  return nextOp;
}

function sanitizeTabTitle(rawTitle) {
  if (typeof rawTitle !== "string") {
    return null;
  }
  const cleaned = rawTitle.replace(/\s+/g, " ").trim();
  return cleaned ? cleaned.slice(0, 300) : null;
}

function buildHealthSnapshot({
  state,
  service = null,
  httpStatus = null,
  latencyMs = null,
  error = null,
}) {
  return {
    state,
    service,
    httpStatus,
    latencyMs,
    error,
    checkedAt: new Date().toISOString(),
  };
}

function buildCaptureSnapshot({
  state = CAPTURE_STATES.IDLE,
  tabId = null,
  tabTitle = null,
  sampleRate = null,
  channelCount = null,
  passthroughActive = false,
  startedAt = null,
  error = null,
} = {}) {
  return {
    state,
    tabId,
    tabTitle: sanitizeTabTitle(tabTitle),
    sampleRate,
    channelCount,
    passthroughActive,
    startedAt,
    error,
    updatedAt: new Date().toISOString(),
  };
}

function buildAnalysisSnapshot({
  state = ANALYSIS_STATES.IDLE,
  bpm = null,
  key = null,
  confidence = null,
  keyConfidence = null,
  bpmConfidence = null,
  duration = null,
  sampleRate = null,
  bufferedSec = null,
  chunksSent = 0,
  retryCount = 0,
  nextRetryMs = null,
  httpStatus = null,
  error = null,
  updatedAt = null,
} = {}) {
  const resolvedState = VALID_ANALYSIS_STATES.has(state)
    ? state
    : ANALYSIS_STATES.IDLE;
  return {
    state: resolvedState,
    bpm: typeof bpm === "number" && Number.isFinite(bpm) ? bpm : null,
    key: typeof key === "string" && key ? key : null,
    confidence:
      typeof confidence === "number" && Number.isFinite(confidence)
        ? confidence
        : null,
    keyConfidence:
      typeof keyConfidence === "number" && Number.isFinite(keyConfidence)
        ? keyConfidence
        : null,
    bpmConfidence:
      typeof bpmConfidence === "number" && Number.isFinite(bpmConfidence)
        ? bpmConfidence
        : null,
    duration:
      typeof duration === "number" && Number.isFinite(duration)
        ? duration
        : null,
    sampleRate:
      typeof sampleRate === "number" && Number.isFinite(sampleRate)
        ? sampleRate
        : null,
    bufferedSec:
      typeof bufferedSec === "number" && Number.isFinite(bufferedSec)
        ? bufferedSec
        : null,
    chunksSent:
      typeof chunksSent === "number" && Number.isFinite(chunksSent)
        ? chunksSent
        : 0,
    retryCount:
      typeof retryCount === "number" && Number.isFinite(retryCount)
        ? retryCount
        : 0,
    nextRetryMs:
      typeof nextRetryMs === "number" && Number.isFinite(nextRetryMs)
        ? nextRetryMs
        : null,
    httpStatus:
      typeof httpStatus === "number" && Number.isFinite(httpStatus)
        ? httpStatus
        : null,
    error: typeof error === "string" && error ? error : null,
    updatedAt:
      typeof updatedAt === "string" && updatedAt
        ? updatedAt
        : new Date().toISOString(),
  };
}

function buildTrackSnapshot({
  state = TRACK_STATES.IDLE,
  source = null,
  title = null,
  artist = null,
  genre = null,
  coverUrl = null,
  isProvisional = false,
  canUpgrade = false,
  scanAttempts = 0,
  maxScanAttempts = 3,
  nextRetrySec = null,
  scanning = false,
  cached = false,
  error = null,
  updatedAt = null,
} = {}) {
  const resolvedState = VALID_TRACK_STATES.has(state)
    ? state
    : TRACK_STATES.IDLE;
  return {
    state: resolvedState,
    source: source === "fingerprint" || source === "tab_title" ? source : null,
    title: typeof title === "string" && title.trim() ? title.trim() : null,
    artist: typeof artist === "string" && artist.trim() ? artist.trim() : null,
    genre: typeof genre === "string" && genre.trim() ? genre.trim() : null,
    coverUrl:
      typeof coverUrl === "string" && coverUrl.trim() ? coverUrl.trim() : null,
    isProvisional: Boolean(isProvisional),
    canUpgrade: Boolean(canUpgrade),
    scanAttempts:
      typeof scanAttempts === "number" && Number.isFinite(scanAttempts)
        ? scanAttempts
        : 0,
    maxScanAttempts:
      typeof maxScanAttempts === "number" &&
      Number.isFinite(maxScanAttempts) &&
      maxScanAttempts >= 1
        ? maxScanAttempts
        : 3,
    nextRetrySec:
      typeof nextRetrySec === "number" && Number.isFinite(nextRetrySec)
        ? nextRetrySec
        : null,
    scanning: Boolean(scanning),
    cached: Boolean(cached),
    error: typeof error === "string" && error ? error : null,
    updatedAt:
      typeof updatedAt === "string" && updatedAt
        ? updatedAt
        : new Date().toISOString(),
  };
}

async function updateBadge(state) {
  const style = BADGE_STYLE[state];
  if (!style) {
    await chrome.action.setBadgeText({ text: "" });
    return;
  }

  await chrome.action.setBadgeText({ text: style.text });
  await chrome.action.setBadgeBackgroundColor({ color: style.color });
  if (typeof chrome.action.setBadgeTextColor === "function") {
    await chrome.action.setBadgeTextColor({ color: "#ffffff" });
  }
}

async function syncBadge() {
  const stored = await chrome.storage.local.get([
    STORAGE_KEYS.CAPTURE_STATE,
    STORAGE_KEYS.BACKEND_HEALTH,
  ]);
  const captureState = stored?.[STORAGE_KEYS.CAPTURE_STATE]?.state;
  if (captureState === CAPTURE_STATES.CAPTURING) {
    await updateBadge(CAPTURE_STATES.CAPTURING);
    return;
  }
  const healthState = stored?.[STORAGE_KEYS.BACKEND_HEALTH]?.state;
  await updateBadge(healthState);
}

async function persistHealth(snapshot) {
  await chrome.storage.local.set({
    [STORAGE_KEYS.BACKEND_HEALTH]: snapshot,
  });
  await syncBadge();
}

async function persistCaptureState(snapshot) {
  await chrome.storage.local.set({
    [STORAGE_KEYS.CAPTURE_STATE]: snapshot,
  });
  await syncBadge();
}

async function persistAnalysisState(snapshot) {
  await chrome.storage.local.set({
    [STORAGE_KEYS.ANALYSIS_STATE]: snapshot,
  });
}

async function persistTrackState(snapshot) {
  await chrome.storage.local.set({
    [STORAGE_KEYS.TRACK_STATE]: snapshot,
  });
}

async function hasOffscreenDocument() {
  const offscreenUrl = chrome.runtime.getURL(OFFSCREEN_DOCUMENT_PATH);
  const contexts = await chrome.runtime.getContexts({
    contextTypes: ["OFFSCREEN_DOCUMENT"],
    documentUrls: [offscreenUrl],
  });
  return contexts.length > 0;
}

async function ensureOffscreenDocument() {
  if (await hasOffscreenDocument()) {
    return;
  }

  if (creatingOffscreenPromise) {
    await creatingOffscreenPromise;
    return;
  }

  const reason = chrome.offscreen?.Reason?.USER_MEDIA ?? "USER_MEDIA";
  creatingOffscreenPromise = chrome.offscreen.createDocument({
    url: OFFSCREEN_DOCUMENT_PATH,
    reasons: [reason],
    justification:
      "Tab-Audio via Web Audio API im Offscreen Document empfangen und hörbar durchschleifen.",
  });

  try {
    await creatingOffscreenPromise;
  } finally {
    creatingOffscreenPromise = null;
  }
}

async function closeOffscreenDocumentIfOpen() {
  if (creatingOffscreenPromise) {
    try {
      await creatingOffscreenPromise;
    } catch {
      // Ignore creation errors while tearing down
    }
  }

  if (!(await hasOffscreenDocument())) {
    return;
  }

  try {
    await chrome.offscreen.closeDocument();
  } catch {
    // Document may already have been closed concurrently
  }
}

async function reconcileCaptureStateImpl() {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.CAPTURE_STATE);
  const storedState = stored?.[STORAGE_KEYS.CAPTURE_STATE];
  const offscreenOpen = await hasOffscreenDocument();

  if (!offscreenOpen) {
    if (
      !storedState ||
      storedState.state === CAPTURE_STATES.CAPTURING ||
      storedState.state === CAPTURE_STATES.STARTING
    ) {
      const idleSnapshot = buildCaptureSnapshot({ state: CAPTURE_STATES.IDLE });
      await persistCaptureState(idleSnapshot);
      await persistAnalysisState(
        buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
      );
      await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
      return idleSnapshot;
    }
    await syncBadge();
    return storedState;
  }

  try {
    const status = await chrome.runtime.sendMessage({
      target: MSG_TARGETS.OFFSCREEN,
      type: MSG_TYPES.OFFSCREEN_GET_STATUS,
    });
    if (status?.ok && status.capturing) {
      const activeSnapshot = buildCaptureSnapshot({
        state: CAPTURE_STATES.CAPTURING,
        tabId: status.tabId ?? storedState?.tabId ?? null,
        tabTitle: status.tabTitle ?? storedState?.tabTitle ?? null,
        sampleRate: status.sampleRate ?? null,
        channelCount: status.channelCount ?? null,
        passthroughActive: Boolean(status.passthroughActive),
        startedAt:
          storedState?.state === CAPTURE_STATES.CAPTURING &&
          storedState?.startedAt
            ? storedState.startedAt
            : new Date().toISOString(),
      });
      await persistCaptureState(activeSnapshot);
      if (status.lastAnalysis && typeof status.lastAnalysis === "object") {
        await persistAnalysisState(buildAnalysisSnapshot(status.lastAnalysis));
      }
      if (status.lastTrack && typeof status.lastTrack === "object") {
        await persistTrackState(buildTrackSnapshot(status.lastTrack));
      }
      return activeSnapshot;
    }
  } catch {
    // Offscreen document did not respond cleanly; fall back to cleanup below
  }

  await closeOffscreenDocumentIfOpen();
  const idleSnapshot = buildCaptureSnapshot({ state: CAPTURE_STATES.IDLE });
  await persistCaptureState(idleSnapshot);
  await persistAnalysisState(
    buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
  );
  await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
  return idleSnapshot;
}

async function startCaptureImpl({ streamId, tabId = null, tabTitle = null }) {
  const storedBefore = await chrome.storage.local.get(STORAGE_KEYS.CAPTURE_STATE);
  const currentBefore = storedBefore?.[STORAGE_KEYS.CAPTURE_STATE];
  if (currentBefore?.state === CAPTURE_STATES.STARTING) {
    return currentBefore;
  }

  const normalizedTabId = typeof tabId === "number" ? tabId : null;
  let normalizedTabTitle = sanitizeTabTitle(tabTitle);
  if (!normalizedTabTitle && normalizedTabId !== null) {
    try {
      const tab = await chrome.tabs.get(normalizedTabId);
      normalizedTabTitle = sanitizeTabTitle(tab?.title);
    } catch {
      // Best-effort lookup under activeTab
    }
  }
  if (typeof streamId !== "string" || !streamId.trim()) {
    const errSnapshot = buildCaptureSnapshot({
      state: CAPTURE_STATES.ERROR,
      tabId: normalizedTabId,
      error: "Fehlende Tab-Capture-Stream-ID.",
    });
    await persistCaptureState(errSnapshot);
    await persistAnalysisState(
      buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
    );
    await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
    return errSnapshot;
  }

  await persistCaptureState(
    buildCaptureSnapshot({
      state: CAPTURE_STATES.STARTING,
      tabId: normalizedTabId,
      tabTitle: normalizedTabTitle,
    })
  );

  try {
    await ensureOffscreenDocument();
    const response = await chrome.runtime.sendMessage({
      target: MSG_TARGETS.OFFSCREEN,
      type: MSG_TYPES.OFFSCREEN_START_CAPTURE,
      streamId,
      tabId: normalizedTabId,
      tabTitle: normalizedTabTitle,
    });

    if (response?.ok) {
      const activeSnapshot = buildCaptureSnapshot({
        state: CAPTURE_STATES.CAPTURING,
        tabId: response.tabId ?? normalizedTabId,
        tabTitle: response.tabTitle ?? normalizedTabTitle,
        sampleRate: response.sampleRate ?? null,
        channelCount: response.channelCount ?? null,
        passthroughActive: Boolean(response.passthroughActive),
        startedAt: new Date().toISOString(),
        error: null,
      });
      await persistCaptureState(activeSnapshot);
      await persistAnalysisState(
        buildAnalysisSnapshot({ state: ANALYSIS_STATES.BUFFERING })
      );
      await persistTrackState(
        buildTrackSnapshot({ state: TRACK_STATES.BUFFERING, canUpgrade: true })
      );
      return activeSnapshot;
    }

    await closeOffscreenDocumentIfOpen();
    const errSnapshot = buildCaptureSnapshot({
      state: CAPTURE_STATES.ERROR,
      tabId: normalizedTabId,
      error:
        response?.error || "Offscreen-Capture konnte nicht gestartet werden.",
    });
    await persistCaptureState(errSnapshot);
    await persistAnalysisState(
      buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
    );
    await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
    return errSnapshot;
  } catch (err) {
    await closeOffscreenDocumentIfOpen();
    const errSnapshot = buildCaptureSnapshot({
      state: CAPTURE_STATES.ERROR,
      tabId: normalizedTabId,
      error: err?.message || "Offscreen-Capture fehlgeschlagen.",
    });
    await persistCaptureState(errSnapshot);
    await persistAnalysisState(
      buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
    );
    await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
    return errSnapshot;
  }
}

async function stopCaptureImpl() {
  if (await hasOffscreenDocument()) {
    try {
      await chrome.runtime.sendMessage({
        target: MSG_TARGETS.OFFSCREEN,
        type: MSG_TYPES.OFFSCREEN_STOP_CAPTURE,
      });
    } catch {
      // Offscreen document may already have closed
    }
  }

  await closeOffscreenDocumentIfOpen();
  const idleSnapshot = buildCaptureSnapshot({ state: CAPTURE_STATES.IDLE });
  await persistCaptureState(idleSnapshot);
  await persistAnalysisState(
    buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
  );
  await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
  return idleSnapshot;
}

async function handleCaptureEndedImpl() {
  await closeOffscreenDocumentIfOpen();
  const idleSnapshot = buildCaptureSnapshot({ state: CAPTURE_STATES.IDLE });
  await persistCaptureState(idleSnapshot);
  await persistAnalysisState(
    buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE })
  );
  await persistTrackState(buildTrackSnapshot({ state: TRACK_STATES.IDLE }));
  return { ok: true, captureState: idleSnapshot };
}

const reconcileCaptureState = () => enqueueCaptureOp(reconcileCaptureStateImpl);
const startCapture = (params) => enqueueCaptureOp(() => startCaptureImpl(params));
const stopCapture = () => enqueueCaptureOp(stopCaptureImpl);
const handleCaptureEnded = () => enqueueCaptureOp(handleCaptureEndedImpl);

async function handleAnalysisUpdate({ tabId = null, snapshot = null } = {}) {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.CAPTURE_STATE);
  const captureState = stored?.[STORAGE_KEYS.CAPTURE_STATE];
  if (captureState?.state !== CAPTURE_STATES.CAPTURING) {
    return { ok: true, ignored: true };
  }
  if (
    typeof tabId === "number" &&
    typeof captureState?.tabId === "number" &&
    captureState.tabId !== tabId
  ) {
    return { ok: true, ignored: true };
  }

  const normalized = buildAnalysisSnapshot(snapshot || {});
  await persistAnalysisState(normalized);
  return { ok: true, analysisState: normalized };
}

async function getAnalysisState() {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.ANALYSIS_STATE);
  const cached = stored?.[STORAGE_KEYS.ANALYSIS_STATE];
  if (cached && typeof cached.state === "string") {
    return buildAnalysisSnapshot(cached);
  }
  return buildAnalysisSnapshot({ state: ANALYSIS_STATES.IDLE });
}

async function handleTrackUpdate({ tabId = null, snapshot = null } = {}) {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.CAPTURE_STATE);
  const captureState = stored?.[STORAGE_KEYS.CAPTURE_STATE];
  if (captureState?.state !== CAPTURE_STATES.CAPTURING) {
    return { ok: true, ignored: true };
  }
  if (
    typeof tabId === "number" &&
    typeof captureState?.tabId === "number" &&
    captureState.tabId !== tabId
  ) {
    return { ok: true, ignored: true };
  }

  const normalized = buildTrackSnapshot(snapshot || {});
  await persistTrackState(normalized);
  return { ok: true, trackState: normalized };
}

async function getTrackState() {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.TRACK_STATE);
  const cached = stored?.[STORAGE_KEYS.TRACK_STATE];
  if (cached && typeof cached.state === "string") {
    return buildTrackSnapshot(cached);
  }
  return buildTrackSnapshot({ state: TRACK_STATES.IDLE });
}

async function handleUpdateTabTitle({ tabId = null, tabTitle = null } = {}) {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.CAPTURE_STATE);
  const captureState = stored?.[STORAGE_KEYS.CAPTURE_STATE];
  if (captureState?.state !== CAPTURE_STATES.CAPTURING) {
    return { ok: true, ignored: true };
  }
  if (
    typeof tabId === "number" &&
    typeof captureState?.tabId === "number" &&
    captureState.tabId !== tabId
  ) {
    return { ok: true, ignored: true };
  }

  const sanitized = sanitizeTabTitle(tabTitle);
  const nextTabId =
    captureState.tabId ?? (typeof tabId === "number" ? tabId : null);
  if (
    sanitized === (captureState.tabTitle ?? null) &&
    nextTabId === (captureState.tabId ?? null)
  ) {
    return { ok: true, unchanged: true };
  }

  const updated = buildCaptureSnapshot({
    ...captureState,
    tabId: nextTabId,
    tabTitle: sanitized,
  });
  await persistCaptureState(updated);

  if (await hasOffscreenDocument()) {
    try {
      await chrome.runtime.sendMessage({
        target: MSG_TARGETS.OFFSCREEN,
        type: MSG_TYPES.OFFSCREEN_UPDATE_TAB_TITLE,
        tabTitle: sanitized,
      });
    } catch {
      // Offscreen may have closed concurrently
    }
  }
  return { ok: true, captureState: updated };
}

async function handleIdentifyTrack({ force = true } = {}) {
  if (!(await hasOffscreenDocument())) {
    return { ok: false, error: "Kein aktives Tab-Capture." };
  }
  const response = await chrome.runtime.sendMessage({
    target: MSG_TARGETS.OFFSCREEN,
    type: MSG_TYPES.OFFSCREEN_IDENTIFY_TRACK,
    force: Boolean(force),
  });
  if (
    response?.ok &&
    response.snapshot &&
    typeof response.snapshot === "object"
  ) {
    const normalized = buildTrackSnapshot(response.snapshot);
    await persistTrackState(normalized);
    return { ok: true, snapshot: normalized };
  }
  return response;
}

async function handleTabRemoved(removedTabId) {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.CAPTURE_STATE);
  const current = stored?.[STORAGE_KEYS.CAPTURE_STATE];
  if (
    current?.state === CAPTURE_STATES.CAPTURING &&
    current?.tabId === removedTabId
  ) {
    await stopCapture();
  }
}

async function checkBackendHealth() {
  const startedAt = performance.now();
  let snapshot;

  try {
    const response = await fetch(HEALTH_ENDPOINT, {
      method: "GET",
      cache: "no-store",
      signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS),
    });
    const latencyMs = Math.max(0, Math.round(performance.now() - startedAt));

    if (!response.ok) {
      snapshot = buildHealthSnapshot({
        state: HEALTH_STATES.ERROR,
        httpStatus: response.status,
        latencyMs,
        error: `Unerwarteter HTTP-Status ${response.status}`,
      });
    } else {
      let data = null;
      let parseFailed = false;
      try {
        data = await response.json();
      } catch {
        parseFailed = true;
      }

      if (parseFailed) {
        snapshot = buildHealthSnapshot({
          state: HEALTH_STATES.ERROR,
          httpStatus: response.status,
          latencyMs,
          error: "Ungültige JSON-Antwort vom Backend",
        });
      } else if (
        data?.status === "ok" &&
        data?.service === EXPECTED_SERVICE_NAME
      ) {
        snapshot = buildHealthSnapshot({
          state: HEALTH_STATES.ONLINE,
          service: data.service,
          httpStatus: response.status,
          latencyMs,
          error: null,
        });
      } else {
        snapshot = buildHealthSnapshot({
          state: HEALTH_STATES.ERROR,
          service: typeof data?.service === "string" ? data.service : null,
          httpStatus: response.status,
          latencyMs,
          error: "Unerwarteter Dienst auf Port 8000 (kein chromaflow-backend)",
        });
      }
    }
  } catch (err) {
    const isTimeout = err?.name === "TimeoutError" || err?.name === "AbortError";
    snapshot = buildHealthSnapshot({
      state: HEALTH_STATES.OFFLINE,
      error: isTimeout
        ? `Zeitüberschreitung nach ${HEALTH_TIMEOUT_MS} ms`
        : "Backend unter http://localhost:8000 nicht erreichbar",
    });
  }

  await persistHealth(snapshot);
  return snapshot;
}

async function getCachedOrLiveHealth() {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.BACKEND_HEALTH);
  const cached = stored?.[STORAGE_KEYS.BACKEND_HEALTH];
  if (cached && typeof cached.state === "string") {
    await syncBadge();
    return cached;
  }
  return checkBackendHealth();
}

chrome.runtime.onInstalled.addListener(() => {
  void reconcileCaptureState();
  void checkBackendHealth();
});

chrome.runtime.onStartup.addListener(() => {
  void reconcileCaptureState();
  void checkBackendHealth();
});

chrome.tabs.onRemoved.addListener((tabId) => {
  void handleTabRemoved(tabId);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const nextTitle =
    typeof changeInfo?.title === "string" && changeInfo.title.trim()
      ? changeInfo.title
      : changeInfo?.status === "complete" &&
          typeof tab?.title === "string" &&
          tab.title.trim()
        ? tab.title
        : null;
  if (nextTitle) {
    void handleUpdateTabTitle({ tabId, tabTitle: nextTitle });
  }
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (
    areaName === "local" &&
    (changes[STORAGE_KEYS.CAPTURE_STATE] ||
      changes[STORAGE_KEYS.BACKEND_HEALTH])
  ) {
    void syncBadge();
  }
});

function respondAsync(sendResponse, task, onError) {
  void (async () => {
    try {
      sendResponse(await task());
    } catch (err) {
      sendResponse(onError(err));
    }
  })();
  return true;
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) {
    return false;
  }

  if (message?.target === MSG_TARGETS.OFFSCREEN) {
    return false;
  }

  if (message?.type === MSG_TYPES.GET_HEALTH) {
    return respondAsync(
      sendResponse,
      () => getCachedOrLiveHealth(),
      (err) =>
        buildHealthSnapshot({
          state: HEALTH_STATES.ERROR,
          error: err?.message || "Interner Fehler im Service Worker",
        })
    );
  }

  if (message?.type === MSG_TYPES.CHECK_HEALTH) {
    return respondAsync(
      sendResponse,
      () => checkBackendHealth(),
      (err) =>
        buildHealthSnapshot({
          state: HEALTH_STATES.ERROR,
          error: err?.message || "Interner Fehler im Service Worker",
        })
    );
  }

  if (message?.type === MSG_TYPES.GET_CAPTURE_STATE) {
    return respondAsync(
      sendResponse,
      () => reconcileCaptureState(),
      (err) =>
        buildCaptureSnapshot({
          state: CAPTURE_STATES.ERROR,
          error: err?.message || "Capture-Status konnte nicht geprüft werden.",
        })
    );
  }

  if (message?.type === MSG_TYPES.START_CAPTURE) {
    return respondAsync(
      sendResponse,
      () =>
        startCapture({
          streamId: message.streamId,
          tabId: message.tabId,
          tabTitle: message.tabTitle,
        }),
      (err) =>
        buildCaptureSnapshot({
          state: CAPTURE_STATES.ERROR,
          tabId: typeof message.tabId === "number" ? message.tabId : null,
          error: err?.message || "Tab-Capture konnte nicht gestartet werden.",
        })
    );
  }

  if (message?.type === MSG_TYPES.STOP_CAPTURE) {
    return respondAsync(
      sendResponse,
      () => stopCapture(),
      (err) =>
        buildCaptureSnapshot({
          state: CAPTURE_STATES.ERROR,
          error: err?.message || "Tab-Capture konnte nicht gestoppt werden.",
        })
    );
  }

  if (message?.type === MSG_TYPES.CAPTURE_ENDED) {
    return respondAsync(
      sendResponse,
      () => handleCaptureEnded(),
      (err) => ({
        ok: false,
        error:
          err?.message ||
          "Capture-Beendigung konnte nicht verarbeitet werden.",
      })
    );
  }

  if (message?.type === MSG_TYPES.ANALYSIS_UPDATE) {
    return respondAsync(
      sendResponse,
      () =>
        handleAnalysisUpdate({
          tabId: message.tabId,
          snapshot: message.snapshot,
        }),
      (err) => ({
        ok: false,
        error:
          err?.message || "Analyse-Status konnte nicht aktualisiert werden.",
      })
    );
  }

  if (message?.type === MSG_TYPES.GET_ANALYSIS_STATE) {
    return respondAsync(
      sendResponse,
      () => getAnalysisState(),
      (err) =>
        buildAnalysisSnapshot({
          state: ANALYSIS_STATES.ERROR,
          error: err?.message || "Analyse-Status konnte nicht geladen werden.",
        })
    );
  }

  if (message?.type === MSG_TYPES.TRACK_UPDATE) {
    return respondAsync(
      sendResponse,
      () =>
        handleTrackUpdate({
          tabId: message.tabId,
          snapshot: message.snapshot,
        }),
      (err) => ({
        ok: false,
        error: err?.message || "Track-Status konnte nicht aktualisiert werden.",
      })
    );
  }

  if (message?.type === MSG_TYPES.GET_TRACK_STATE) {
    return respondAsync(
      sendResponse,
      () => getTrackState(),
      (err) =>
        buildTrackSnapshot({
          state: TRACK_STATES.ERROR,
          error: err?.message || "Track-Status konnte nicht geladen werden.",
        })
    );
  }

  if (message?.type === MSG_TYPES.UPDATE_TAB_TITLE) {
    return respondAsync(
      sendResponse,
      () =>
        handleUpdateTabTitle({
          tabId: message.tabId,
          tabTitle: message.tabTitle,
        }),
      (err) => ({
        ok: false,
        error: err?.message || "Tab-Titel konnte nicht aktualisiert werden.",
      })
    );
  }

  if (message?.type === MSG_TYPES.IDENTIFY_TRACK) {
    return respondAsync(
      sendResponse,
      () => handleIdentifyTrack({ force: message.force }),
      (err) => ({
        ok: false,
        error: err?.message || "Track-Erkennung fehlgeschlagen.",
      })
    );
  }

  return false;
});
