import {
  BADGE_STYLE,
  EXPECTED_SERVICE_NAME,
  HEALTH_ENDPOINT,
  HEALTH_STATES,
  HEALTH_TIMEOUT_MS,
  MSG_TYPES,
  STORAGE_KEYS,
} from "./shared/config.js";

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

async function persistHealth(snapshot) {
  await chrome.storage.local.set({
    [STORAGE_KEYS.BACKEND_HEALTH]: snapshot,
  });
  await updateBadge(snapshot.state);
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
    await updateBadge(cached.state);
    return cached;
  }
  return checkBackendHealth();
}

chrome.runtime.onInstalled.addListener(() => {
  void checkBackendHealth();
});

chrome.runtime.onStartup.addListener(() => {
  void checkBackendHealth();
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) {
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

  return false;
});
