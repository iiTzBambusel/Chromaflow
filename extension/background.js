import {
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
} from "./shared/config.js";

let creatingOffscreenPromise = null;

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
  sampleRate = null,
  channelCount = null,
  passthroughActive = false,
  startedAt = null,
  error = null,
} = {}) {
  return {
    state,
    tabId,
    sampleRate,
    channelCount,
    passthroughActive,
    startedAt,
    error,
    updatedAt: new Date().toISOString(),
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

async function reconcileCaptureState() {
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
      return activeSnapshot;
    }
  } catch {
    // Offscreen document did not respond cleanly; fall back to cleanup below
  }

  await closeOffscreenDocumentIfOpen();
  const idleSnapshot = buildCaptureSnapshot({ state: CAPTURE_STATES.IDLE });
  await persistCaptureState(idleSnapshot);
  return idleSnapshot;
}

async function startCapture({ streamId, tabId = null }) {
  const normalizedTabId = typeof tabId === "number" ? tabId : null;
  if (typeof streamId !== "string" || !streamId.trim()) {
    const errSnapshot = buildCaptureSnapshot({
      state: CAPTURE_STATES.ERROR,
      tabId: normalizedTabId,
      error: "Fehlende Tab-Capture-Stream-ID.",
    });
    await persistCaptureState(errSnapshot);
    return errSnapshot;
  }

  await persistCaptureState(
    buildCaptureSnapshot({
      state: CAPTURE_STATES.STARTING,
      tabId: normalizedTabId,
    })
  );

  try {
    await ensureOffscreenDocument();
    const response = await chrome.runtime.sendMessage({
      target: MSG_TARGETS.OFFSCREEN,
      type: MSG_TYPES.OFFSCREEN_START_CAPTURE,
      streamId,
      tabId: normalizedTabId,
    });

    if (response?.ok) {
      const activeSnapshot = buildCaptureSnapshot({
        state: CAPTURE_STATES.CAPTURING,
        tabId: response.tabId ?? normalizedTabId,
        sampleRate: response.sampleRate ?? null,
        channelCount: response.channelCount ?? null,
        passthroughActive: Boolean(response.passthroughActive),
        startedAt: new Date().toISOString(),
        error: null,
      });
      await persistCaptureState(activeSnapshot);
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
    return errSnapshot;
  } catch (err) {
    await closeOffscreenDocumentIfOpen();
    const errSnapshot = buildCaptureSnapshot({
      state: CAPTURE_STATES.ERROR,
      tabId: normalizedTabId,
      error: err?.message || "Offscreen-Capture fehlgeschlagen.",
    });
    await persistCaptureState(errSnapshot);
    return errSnapshot;
  }
}

async function stopCapture() {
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
  return idleSnapshot;
}

async function handleCaptureEnded() {
  await closeOffscreenDocumentIfOpen();
  const idleSnapshot = buildCaptureSnapshot({ state: CAPTURE_STATES.IDLE });
  await persistCaptureState(idleSnapshot);
  return { ok: true, captureState: idleSnapshot };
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
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);
  const startedAt = performance.now();
  let snapshot;

  try {
    const response = await fetch(HEALTH_ENDPOINT, {
      method: "GET",
      cache: "no-store",
      signal: controller.signal,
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
    const isTimeout = err?.name === "AbortError";
    snapshot = buildHealthSnapshot({
      state: HEALTH_STATES.OFFLINE,
      error: isTimeout
        ? `Zeitüberschreitung nach ${HEALTH_TIMEOUT_MS} ms`
        : "Backend unter http://localhost:8000 nicht erreichbar",
    });
  } finally {
    clearTimeout(timeoutId);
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

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (
    areaName === "local" &&
    (changes[STORAGE_KEYS.CAPTURE_STATE] ||
      changes[STORAGE_KEYS.BACKEND_HEALTH])
  ) {
    void syncBadge();
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) {
    return false;
  }

  if (message?.target === MSG_TARGETS.OFFSCREEN) {
    return false;
  }

  if (message?.type === MSG_TYPES.GET_HEALTH) {
    getCachedOrLiveHealth()
      .then(sendResponse)
      .catch((err) =>
        sendResponse(
          buildHealthSnapshot({
            state: HEALTH_STATES.ERROR,
            error: err?.message || "Interner Fehler im Service Worker",
          })
        )
      );
    return true;
  }

  if (message?.type === MSG_TYPES.CHECK_HEALTH) {
    checkBackendHealth()
      .then(sendResponse)
      .catch((err) =>
        sendResponse(
          buildHealthSnapshot({
            state: HEALTH_STATES.ERROR,
            error: err?.message || "Interner Fehler im Service Worker",
          })
        )
      );
    return true;
  }

  if (message?.type === MSG_TYPES.GET_CAPTURE_STATE) {
    reconcileCaptureState()
      .then(sendResponse)
      .catch((err) =>
        sendResponse(
          buildCaptureSnapshot({
            state: CAPTURE_STATES.ERROR,
            error: err?.message || "Capture-Status konnte nicht geprüft werden.",
          })
        )
      );
    return true;
  }

  if (message?.type === MSG_TYPES.START_CAPTURE) {
    startCapture({ streamId: message.streamId, tabId: message.tabId })
      .then(sendResponse)
      .catch((err) =>
        sendResponse(
          buildCaptureSnapshot({
            state: CAPTURE_STATES.ERROR,
            tabId: typeof message.tabId === "number" ? message.tabId : null,
            error: err?.message || "Tab-Capture konnte nicht gestartet werden.",
          })
        )
      );
    return true;
  }

  if (message?.type === MSG_TYPES.STOP_CAPTURE) {
    stopCapture()
      .then(sendResponse)
      .catch((err) =>
        sendResponse(
          buildCaptureSnapshot({
            state: CAPTURE_STATES.ERROR,
            error: err?.message || "Tab-Capture konnte nicht gestoppt werden.",
          })
        )
      );
    return true;
  }

  if (message?.type === MSG_TYPES.CAPTURE_ENDED) {
    handleCaptureEnded()
      .then(sendResponse)
      .catch((err) =>
        sendResponse({
          ok: false,
          error:
            err?.message ||
            "Capture-Beendigung konnte nicht verarbeitet werden.",
        })
      );
    return true;
  }

  return false;
});
