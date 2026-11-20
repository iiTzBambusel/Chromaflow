export const BACKEND_BASE_URL = "http://localhost:8000";
export const HEALTH_ENDPOINT = `${BACKEND_BASE_URL}/health`;
export const EXPECTED_SERVICE_NAME = "chromaflow-backend";
export const HEALTH_TIMEOUT_MS = 3000;

export const HEALTH_STATES = Object.freeze({
  CHECKING: "checking",
  ONLINE: "online",
  OFFLINE: "offline",
  ERROR: "error",
});

export const MSG_TYPES = Object.freeze({
  GET_HEALTH: "chromaflow:get-health",
  CHECK_HEALTH: "chromaflow:check-health",
});

export const STORAGE_KEYS = Object.freeze({
  BACKEND_HEALTH: "backendHealth",
});

export const BADGE_STYLE = Object.freeze({
  online: Object.freeze({ text: "OK", color: "#16a34a" }),
  offline: Object.freeze({ text: "OFF", color: "#dc2626" }),
  error: Object.freeze({ text: "ERR", color: "#d97706" }),
});
