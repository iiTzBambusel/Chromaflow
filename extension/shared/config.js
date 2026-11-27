export const BACKEND_BASE_URL = "http://localhost:8000";
export const HEALTH_ENDPOINT = `${BACKEND_BASE_URL}/health`;
export const ANALYZE_ENDPOINT = `${BACKEND_BASE_URL}/api/analyze`;
export const IDENTIFY_ENDPOINT = `${BACKEND_BASE_URL}/api/identify`;
export const MATCHES_ENDPOINT = `${BACKEND_BASE_URL}/api/matches`;
export const COVER_ENDPOINT = `${BACKEND_BASE_URL}/api/cover`;
export const SESSIONS_ENDPOINT = `${BACKEND_BASE_URL}/api/sessions`;
export const EXPECTED_SERVICE_NAME = "chromaflow-backend";
export const HEALTH_TIMEOUT_MS = 3000;
export const ANALYSIS_TIMEOUT_MS = 8000;
export const IDENTIFY_TIMEOUT_MS = 15000;
export const MATCHES_TIMEOUT_MS = 5000;
export const MATCHES_DEFAULT_LIMIT = 8;
export const IDENTIFY_MIN_DURATION_SEC = 4.5;
export const SESSION_DELETE_TIMEOUT_MS = 1500;
export const SLIDING_WINDOW_SEC = 5.0;
export const DISPATCH_INTERVAL_MS = 1500;
export const MIN_CHUNK_DURATION_SEC = 0.5;
export const TARGET_ANALYSIS_SAMPLE_RATE = 22050;
export const RESAMPLE_CONTEXT_PAD_SEC = 0.025;
export const BACKEND_ALLOWED_SAMPLE_RATES = Object.freeze([
  16000, 22050, 32000, 44100, 48000, 96000,
]);
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
export const BACKOFF_BASE_MS = 1000;
export const BACKOFF_MAX_MS = 15000;
export const OFFSCREEN_DOCUMENT_PATH = "offscreen.html";

export const PORT_NAMES = Object.freeze({
  VU_METER: "chromaflow:vu-meter",
});

export const VU_UPDATE_INTERVAL_MS = 50;
export const VU_MIN_DB = -54;
export const VU_MAX_DB = -6;
export const VU_SEGMENT_COUNT = 24;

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

export const ANALYSIS_STATES = Object.freeze({
  IDLE: "idle",
  BUFFERING: "buffering",
  OK: "ok",
  SILENT: "silent",
  RECONNECTING: "reconnecting",
  ERROR: "error",
});

export const TRACK_STATES = Object.freeze({
  IDLE: "idle",
  BUFFERING: "buffering",
  MATCHED: "matched",
  UNMATCHED: "unmatched",
  COOLDOWN: "cooldown",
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
  GET_ANALYSIS_STATE: "chromaflow:get-analysis-state",
  GET_TRACK_STATE: "chromaflow:get-track-state",
  START_CAPTURE: "chromaflow:start-capture",
  STOP_CAPTURE: "chromaflow:stop-capture",
  UPDATE_TAB_TITLE: "chromaflow:update-tab-title",
  IDENTIFY_TRACK: "chromaflow:identify-track",
  CAPTURE_ENDED: "chromaflow:capture-ended",
  ANALYSIS_UPDATE: "chromaflow:analysis-update",
  TRACK_UPDATE: "chromaflow:track-update",
  OFFSCREEN_START_CAPTURE: "chromaflow:offscreen-start-capture",
  OFFSCREEN_STOP_CAPTURE: "chromaflow:offscreen-stop-capture",
  OFFSCREEN_GET_STATUS: "chromaflow:offscreen-get-status",
  OFFSCREEN_UPDATE_TAB_TITLE: "chromaflow:offscreen-update-tab-title",
  OFFSCREEN_IDENTIFY_TRACK: "chromaflow:offscreen-identify-track",
});

export const STORAGE_KEYS = Object.freeze({
  BACKEND_HEALTH: "backendHealth",
  CAPTURE_STATE: "captureState",
  ANALYSIS_STATE: "analysisState",
  TRACK_STATE: "trackState",
});

export const BADGE_STYLE = Object.freeze({
  online: Object.freeze({ text: "OK", color: "#10b981" }),
  offline: Object.freeze({ text: "OFF", color: "#ef4444" }),
  error: Object.freeze({ text: "ERR", color: "#d97706" }),
  capturing: Object.freeze({ text: "LIVE", color: "#d946ef" }),
});
