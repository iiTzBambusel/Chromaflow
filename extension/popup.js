import {
  CAPTURE_STATES,
  HEALTH_ENDPOINT,
  HEALTH_STATES,
  MSG_TYPES,
  STORAGE_KEYS,
} from "./shared/config.js";

const extVersionEl = document.getElementById("ext-version");
const statusBadgeEl = document.getElementById("status-badge");
const statusLabelEl = document.getElementById("status-label");
const endpointValueEl = document.getElementById("endpoint-value");
const serviceValueEl = document.getElementById("service-value");
const latencyValueEl = document.getElementById("latency-value");
const checkedAtValueEl = document.getElementById("checked-at-value");
const hintBoxEl = document.getElementById("hint-box");
const refreshBtnEl = document.getElementById("refresh-btn");
const refreshLabelEl = document.getElementById("refresh-label");

const captureBadgeEl = document.getElementById("capture-badge");
const captureLabelEl = document.getElementById("capture-label");
const captureSourceValueEl = document.getElementById("capture-source-value");
const captureSampleRateEl = document.getElementById("capture-sample-rate");
const capturePassthroughEl = document.getElementById("capture-passthrough");
const captureErrorEl = document.getElementById("capture-error");
const captureToggleBtnEl = document.getElementById("capture-toggle-btn");
const captureToggleLabelEl = document.getElementById("capture-toggle-label");

const STATE_LABELS = Object.freeze({
  [HEALTH_STATES.CHECKING]: "Prüfe Verbindung…",
  [HEALTH_STATES.ONLINE]: "Verbunden",
  [HEALTH_STATES.OFFLINE]: "Offline",
  [HEALTH_STATES.ERROR]: "Vertragsfehler",
});

const CAPTURE_STATE_LABELS = Object.freeze({
  [CAPTURE_STATES.IDLE]: "Inaktiv",
  [CAPTURE_STATES.STARTING]: "Startet…",
  [CAPTURE_STATES.CAPTURING]: "Aktiv",
  [CAPTURE_STATES.ERROR]: "Fehler",
});

let activeTabId = null;
let currentCaptureState = CAPTURE_STATES.IDLE;

function formatCheckedAt(isoString) {
  if (typeof isoString !== "string" || !isoString) {
    return "—";
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return new Intl.DateTimeFormat("de-DE", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

function formatCaptureError(rawMessage) {
  const msg = typeof rawMessage === "string" ? rawMessage.trim() : "";
  const lower = msg.toLowerCase();

  if (
    lower.includes("chrome pages cannot be captured") ||
    lower.includes("cannot capture") ||
    lower.includes("chrome://")
  ) {
    return "Interne Browser- oder Erweiterungsseiten können nicht abgegriffen werden. Öffne zuerst einen normalen Tab (z. B. YouTube).";
  }
  if (
    lower.includes("extension has not been invoked") ||
    lower.includes("activetab")
  ) {
    return "Bitte öffne das Chromaflow-Popup direkt über das Toolbar-Icon auf einem aktiven Tab und starte dort das Capture.";
  }
  if (
    lower.includes("active stream") ||
    lower.includes("already being captured")
  ) {
    return "Dieser Tab wird bereits von einem aktiven Capture-Stream erfasst.";
  }
  if (
    lower.includes("permission dismissed") ||
    lower.includes("not allowed") ||
    lower.includes("denied")
  ) {
    return "Tab-Audio-Zugriff wurde abgelehnt oder blockiert.";
  }
  return msg || "Tab-Audio-Capture konnte nicht gestartet werden.";
}

function setCheckingUi(isChecking) {
  refreshBtnEl.disabled = isChecking;
  refreshLabelEl.textContent = isChecking ? "Prüfe…" : "Erneut prüfen";
  if (isChecking) {
    statusBadgeEl.dataset.state = HEALTH_STATES.CHECKING;
    statusLabelEl.textContent = STATE_LABELS[HEALTH_STATES.CHECKING];
  }
}

function renderSnapshot(snapshot) {
  const state = snapshot?.state;
  const resolvedState = STATE_LABELS[state] ? state : HEALTH_STATES.ERROR;

  statusBadgeEl.dataset.state = resolvedState;
  statusLabelEl.textContent = STATE_LABELS[resolvedState] || "Unbekannt";

  serviceValueEl.textContent =
    typeof snapshot?.service === "string" && snapshot.service
      ? snapshot.service
      : "—";

  latencyValueEl.textContent =
    typeof snapshot?.latencyMs === "number" ? `${snapshot.latencyMs} ms` : "—";

  checkedAtValueEl.textContent = formatCheckedAt(snapshot?.checkedAt);

  if (resolvedState === HEALTH_STATES.OFFLINE) {
    const reason =
      typeof snapshot?.error === "string" && snapshot.error
        ? snapshot.error
        : "Backend nicht erreichbar";
    hintBoxEl.textContent = `${reason}. Starte in WSL2: python3 backend/main.py`;
    hintBoxEl.hidden = false;
  } else if (resolvedState === HEALTH_STATES.ERROR) {
    hintBoxEl.textContent =
      typeof snapshot?.error === "string" && snapshot.error
        ? snapshot.error
        : "Unerwartete Antwort vom lokalen Server.";
    hintBoxEl.hidden = false;
  } else {
    hintBoxEl.textContent = "";
    hintBoxEl.hidden = true;
  }
}

function renderCaptureState(snapshot) {
  const state = snapshot?.state;
  const resolvedState = CAPTURE_STATE_LABELS[state]
    ? state
    : CAPTURE_STATES.IDLE;
  currentCaptureState = resolvedState;

  captureBadgeEl.dataset.captureState = resolvedState;
  captureLabelEl.textContent = CAPTURE_STATE_LABELS[resolvedState];

  if (resolvedState === CAPTURE_STATES.CAPTURING) {
    captureSourceValueEl.textContent =
      typeof snapshot?.tabId === "number"
        ? `Tab #${snapshot.tabId}`
        : "Aktiver Tab";
    captureSampleRateEl.textContent =
      typeof snapshot?.sampleRate === "number"
        ? `${(snapshot.sampleRate / 1000).toFixed(1)} kHz${
            snapshot.channelCount ? ` (${snapshot.channelCount} Ch)` : ""
          }`
        : "—";
    capturePassthroughEl.textContent = snapshot?.passthroughActive
      ? "Aktiv (Hörbar)"
      : "—";
  } else if (resolvedState === CAPTURE_STATES.STARTING) {
    captureSourceValueEl.textContent =
      typeof snapshot?.tabId === "number"
        ? `Tab #${snapshot.tabId}`
        : "Aktiver Tab";
    captureSampleRateEl.textContent = "—";
    capturePassthroughEl.textContent = "Wird vorbereitet…";
  } else {
    captureSourceValueEl.textContent = "—";
    captureSampleRateEl.textContent = "—";
    capturePassthroughEl.textContent = "—";
  }

  if (resolvedState === CAPTURE_STATES.ERROR) {
    captureErrorEl.textContent = formatCaptureError(snapshot?.error);
    captureErrorEl.hidden = false;
  } else {
    captureErrorEl.textContent = "";
    captureErrorEl.hidden = true;
  }

  if (resolvedState === CAPTURE_STATES.STARTING) {
    captureToggleBtnEl.disabled = true;
    captureToggleBtnEl.dataset.action = "start";
    captureToggleLabelEl.textContent = "Starte Capture…";
  } else if (resolvedState === CAPTURE_STATES.CAPTURING) {
    captureToggleBtnEl.disabled = false;
    captureToggleBtnEl.dataset.action = "stop";
    captureToggleLabelEl.textContent = "Capture stoppen";
  } else {
    captureToggleBtnEl.disabled = false;
    captureToggleBtnEl.dataset.action = "start";
    captureToggleLabelEl.textContent = "Tab-Audio starten";
  }
}

function requestTabStreamId(tabId) {
  return new Promise((resolve, reject) => {
    const options = typeof tabId === "number" ? { targetTabId: tabId } : {};
    chrome.tabCapture.getMediaStreamId(options, (streamId) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      if (!streamId) {
        reject(
          new Error("Keine Media-Stream-ID von chrome.tabCapture erhalten.")
        );
        return;
      }
      resolve(streamId);
    });
  });
}

async function runStartCapture(streamIdPromise, tabId) {
  renderCaptureState({ state: CAPTURE_STATES.STARTING, tabId });
  try {
    const streamId = await streamIdPromise;
    const snapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.START_CAPTURE,
      streamId,
      tabId,
    });
    renderCaptureState(snapshot);
  } catch (err) {
    renderCaptureState({
      state: CAPTURE_STATES.ERROR,
      tabId,
      error: err?.message || "Tab-Capture konnte nicht gestartet werden.",
    });
  }
}

async function runStopCapture() {
  captureToggleBtnEl.disabled = true;
  try {
    const snapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.STOP_CAPTURE,
    });
    renderCaptureState(snapshot);
  } catch (err) {
    renderCaptureState({
      state: CAPTURE_STATES.ERROR,
      error: err?.message || "Tab-Capture konnte nicht gestoppt werden.",
    });
  }
}

function handleCaptureToggleClick() {
  if (currentCaptureState === CAPTURE_STATES.CAPTURING) {
    void runStopCapture();
    return;
  }

  // Call getMediaStreamId synchronously inside the click event so the user gesture stays valid.
  const streamIdPromise = requestTabStreamId(activeTabId);
  void runStartCapture(streamIdPromise, activeTabId);
}

async function runLiveCheck() {
  setCheckingUi(true);
  try {
    const snapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.CHECK_HEALTH,
    });
    renderSnapshot(snapshot);
  } catch (err) {
    renderSnapshot({
      state: HEALTH_STATES.ERROR,
      error: err?.message || "Service Worker antwortet nicht.",
      checkedAt: new Date().toISOString(),
    });
  } finally {
    setCheckingUi(false);
  }
}

async function init() {
  const manifest = chrome.runtime.getManifest();
  extVersionEl.textContent = `v${manifest.version}`;
  endpointValueEl.textContent = HEALTH_ENDPOINT;

  refreshBtnEl.addEventListener("click", () => {
    void runLiveCheck();
  });
  captureToggleBtnEl.addEventListener("click", handleCaptureToggleClick);

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName === "local" && changes[STORAGE_KEYS.CAPTURE_STATE]?.newValue) {
      renderCaptureState(changes[STORAGE_KEYS.CAPTURE_STATE].newValue);
    }
  });

  try {
    const [tab] = await chrome.tabs.query({
      active: true,
      currentWindow: true,
    });
    if (typeof tab?.id === "number") {
      activeTabId = tab.id;
    }
  } catch {
    // Active tab lookup is best-effort; getMediaStreamId({}) still falls back to current tab.
  }

  try {
    const captureSnapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.GET_CAPTURE_STATE,
    });
    if (captureSnapshot && typeof captureSnapshot.state === "string") {
      renderCaptureState(captureSnapshot);
    }
  } catch {
    renderCaptureState({ state: CAPTURE_STATES.IDLE });
  }

  try {
    const cached = await chrome.runtime.sendMessage({
      type: MSG_TYPES.GET_HEALTH,
    });
    if (cached && typeof cached.state === "string") {
      renderSnapshot(cached);
    }
  } catch {
    // Cache lookup is best-effort before the immediate live check below
  }

  await runLiveCheck();
}

void init();
