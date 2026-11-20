export const BACKEND_BASE_URL = "http://localhost:8000";
export const HEALTH_ENDPOINT = `${BACKEND_BASE_URL}/health`;
export const EXPECTED_SERVICE_NAME = "chromaflow-backend";
export const HEALTH_TIMEOUT_MS = 3000;
export const OFFSCREEN_DOCUMENT_PATH = "offscreen.html";

export const HEALTH_STATES = Object.freeze({
  CHECKING: "checking",
  ONLINE: "online",
  OFFLINE: "offline",
  ERROR: "error",
});

export const CAPTURE_STATES = Object.freeze({
  IDLE: "idle",
  STARTING: "starting",
  CAPTURING: "capturing",
  ERROR: "error",
});

export const MSG_TARGETS = Object.freeze({
  BACKGROUND: "background",
  OFFSCREEN: "offscreen",
});

export const MSG_TYPES = Object.freeze({
  GET_HEALTH: "chromaflow:get-health",
  CHECK_HEALTH: "chromaflow:check-health",
  GET_CAPTURE_STATE: "chromaflow:get-capture-state",
  START_CAPTURE: "chromaflow:start-capture",
  STOP_CAPTURE: "chromaflow:stop-capture",
  CAPTURE_ENDED: "chromaflow:capture-ended",
  OFFSCREEN_START_CAPTURE: "chromaflow:offscreen-start-capture",
  OFFSCREEN_STOP_CAPTURE: "chromaflow:offscreen-stop-capture",
  OFFSCREEN_GET_STATUS: "chromaflow:offscreen-get-status",
});

export const STORAGE_KEYS = Object.freeze({
  BACKEND_HEALTH: "backendHealth",
  CAPTURE_STATE: "captureState",
});

export const BADGE_STYLE = Object.freeze({
  online: Object.freeze({ text: "OK", color: "#16a34a" }),
  offline: Object.freeze({ text: "OFF", color: "#dc2626" }),
  error: Object.freeze({ text: "ERR", color: "#d97706" }),
  capturing: Object.freeze({ text: "LIVE", color: "#6366f1" }),
});
