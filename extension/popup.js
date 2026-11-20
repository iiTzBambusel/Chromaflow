import { HEALTH_ENDPOINT, HEALTH_STATES, MSG_TYPES } from "./shared/config.js";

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

const STATE_LABELS = Object.freeze({
  [HEALTH_STATES.CHECKING]: "Prüfe Verbindung…",
  [HEALTH_STATES.ONLINE]: "Verbunden",
  [HEALTH_STATES.OFFLINE]: "Offline",
  [HEALTH_STATES.ERROR]: "Vertragsfehler",
});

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
