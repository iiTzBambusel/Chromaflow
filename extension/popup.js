import {
  ANALYSIS_STATES,
  BACKEND_BASE_URL,
  CAPTURE_STATES,
  HEALTH_ENDPOINT,
  HEALTH_STATES,
  MSG_TYPES,
  PORT_NAMES,
  STORAGE_KEYS,
  TRACK_STATES,
  VU_MAX_DB,
  VU_MIN_DB,
  VU_SEGMENT_COUNT,
} from "./shared/config.js";
import {
  computeBpmMatchRange,
  formatKeyWithCamelot,
  getHarmonicMatches,
} from "./shared/camelot.js";
import {
  createDbDisplaySmoother,
  createPeakHoldState,
  dbToLitSegments,
  getSegmentZone,
} from "./shared/vu_meter.js";

const extVersionEl = document.getElementById("ext-version");
const statusBadgeEl = document.getElementById("status-badge");
const statusLabelEl = document.getElementById("status-label");
const headerLatencyEl = document.getElementById("header-latency");
const refreshBtnEl = document.getElementById("refresh-btn");

const diagnosticsDrawerEl = document.getElementById("diagnostics-drawer");
const endpointValueEl = document.getElementById("endpoint-value");
const serviceValueEl = document.getElementById("service-value");
const latencyValueEl = document.getElementById("latency-value");
const checkedAtValueEl = document.getElementById("checked-at-value");
const diagTabTitleValueEl = document.getElementById("diag-tab-title-value");
const diagTrackValueEl = document.getElementById("diag-track-value");
const hintBoxEl = document.getElementById("hint-box");

const heroCardEl = document.getElementById("hero-card");
const heroCoverSlotEl = document.getElementById("hero-cover-slot");
const heroCoverSvgEl = document.getElementById("hero-cover-svg");
const heroTitleEl = document.getElementById("hero-title");
const identifyBtnEl = document.getElementById("identify-btn");
const heroSubtitleEl = document.getElementById("hero-subtitle");
const bpmBadgeEl = document.getElementById("bpm-badge");
const analysisBpmEl = document.getElementById("analysis-bpm");
const analysisKeyEl = document.getElementById("analysis-key");
const genreBadgeEl = document.getElementById("genre-badge");
const analysisGenreEl = document.getElementById("analysis-genre");
const confidenceTrackEl = document.getElementById("confidence-track");
const confidenceFillEl = document.getElementById("confidence-fill");
const analysisConfidenceEl = document.getElementById("analysis-confidence");
const confidenceTooltipEl = document.getElementById("confidence-tooltip");

const captureCardEl = document.getElementById("capture-card");
const captureBadgeEl = document.getElementById("capture-badge");
const captureLabelEl = document.getElementById("capture-label");
const vuMeterEl = document.getElementById("vu-meter");
const vuDbEl = document.getElementById("vu-db");
const captureTelemetryEl = document.getElementById("capture-telemetry");
const captureErrorEl = document.getElementById("capture-error");
const captureToggleBtnEl = document.getElementById("capture-toggle-btn");
const captureToggleLabelEl = document.getElementById("capture-toggle-label");

const matchingSummaryEl = document.getElementById("matching-summary");
const matchingChipsEl = document.getElementById("matching-chips");
const matchingNoteEl = document.getElementById("matching-note");

const HEALTH_STATE_LABELS = Object.freeze({
  [HEALTH_STATES.CHECKING]: "CHECKING",
  [HEALTH_STATES.ONLINE]: "ONLINE",
  [HEALTH_STATES.OFFLINE]: "OFFLINE",
  [HEALTH_STATES.ERROR]: "ERROR",
});

const STUDIO_STATE_LABELS = Object.freeze({
  idle: "IDLE",
  starting: "STARTING…",
  buffering: "BUFFERING",
  capturing: "CAPTURING",
  silent: "SILENT",
  reconnecting: "RECONNECTING",
  error: "ERROR",
});

let activeTabId = null;
let activeTabTitle = null;
let currentCaptureSnapshot = { state: CAPTURE_STATES.IDLE };
let currentAnalysisSnapshot = { state: ANALYSIS_STATES.IDLE };
let currentTrackSnapshot = { state: TRACK_STATES.IDLE };
let failedCoverUrl = null;

const LOCAL_COVER_URL_RE = new RegExp(
  `^${BACKEND_BASE_URL.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/api/cover/[a-f0-9]{24}$`
);

let drawerUserPinned = false;
let drawerOpen = false;
let lastHealthState = null;

let vuPort = null;
let vuSegments = [];
const peakHold = createPeakHoldState({
  holdTicks: 12,
  decayPerTick: 1,
  segmentCount: VU_SEGMENT_COUNT,
});
const dbDisplaySmoother = createDbDisplaySmoother({
  intervalMs: 200,
  alpha: 0.35,
  minDb: VU_MIN_DB,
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

function setDrawerOpen(open) {
  drawerOpen = Boolean(open);
  diagnosticsDrawerEl.hidden = !drawerOpen;
  statusBadgeEl.setAttribute("aria-expanded", String(drawerOpen));
}

function buildVuMeterSegments() {
  const fragment = document.createDocumentFragment();
  vuSegments = [];
  for (let i = 0; i < VU_SEGMENT_COUNT; i += 1) {
    const seg = document.createElement("span");
    seg.className = "vu-seg";
    seg.dataset.zone = getSegmentZone(i, VU_SEGMENT_COUNT);
    seg.dataset.active = "false";
    seg.dataset.peak = "false";
    vuSegments.push(seg);
    fragment.appendChild(seg);
  }
  vuMeterEl.replaceChildren(fragment);
}

function renderVuLevel({ rms = 0, db = VU_MIN_DB, active = false } = {}) {
  const safeDb =
    active && typeof db === "number" && Number.isFinite(db) ? db : VU_MIN_DB;
  const litCount = active
    ? dbToLitSegments(safeDb, {
        minDb: VU_MIN_DB,
        maxDb: VU_MAX_DB,
        segmentCount: VU_SEGMENT_COUNT,
        rms,
      })
    : 0;
  const peakIdx = active ? peakHold.update(litCount) : -1;
  if (!active) {
    peakHold.reset();
  }

  for (let i = 0; i < vuSegments.length; i += 1) {
    const seg = vuSegments[i];
    seg.dataset.active = i < litCount ? "true" : "false";
    seg.dataset.peak = i === peakIdx ? "true" : "false";
  }

  const displayedDb = active ? Math.max(VU_MIN_DB, Math.min(0, safeDb)) : VU_MIN_DB;
  vuMeterEl.setAttribute("aria-valuenow", String(Math.round(displayedDb)));
  vuDbEl.textContent = dbDisplaySmoother.update(displayedDb, {
    active,
    rms,
    nowMs: performance.now(),
  });
}

function disconnectVuPort() {
  if (vuPort) {
    try {
      vuPort.disconnect();
    } catch {
      // Ignore already disconnected port
    }
    vuPort = null;
  }
  renderVuLevel({ rms: 0, db: VU_MIN_DB, active: false });
}

function ensureVuPortConnected() {
  if (vuPort) {
    return;
  }
  try {
    const port = chrome.runtime.connect({ name: PORT_NAMES.VU_METER });
    vuPort = port;

    port.onMessage.addListener((message) => {
      if (vuPort !== port || message?.type !== "vu-level") {
        return;
      }
      renderVuLevel({
        rms: message.rms,
        db: message.db,
        active: !message.silent,
      });
    });

    port.onDisconnect.addListener(() => {
      // Consume runtime.lastError cleanly when no offscreen context is open.
      void chrome.runtime.lastError;
      if (vuPort === port) {
        vuPort = null;
      }
      renderVuLevel({ rms: 0, db: VU_MIN_DB, active: false });
    });
  } catch {
    vuPort = null;
    renderVuLevel({ rms: 0, db: VU_MIN_DB, active: false });
  }
}

function setCheckingUi(isChecking) {
  refreshBtnEl.disabled = isChecking;
  if (isChecking) {
    statusBadgeEl.dataset.state = HEALTH_STATES.CHECKING;
    statusLabelEl.textContent = HEALTH_STATE_LABELS[HEALTH_STATES.CHECKING];
    headerLatencyEl.textContent = "";
    headerLatencyEl.hidden = true;
  }
}

function renderSnapshot(snapshot) {
  const state = snapshot?.state;
  const resolvedState = HEALTH_STATE_LABELS[state] ? state : HEALTH_STATES.ERROR;

  statusBadgeEl.dataset.state = resolvedState;
  statusLabelEl.textContent = HEALTH_STATE_LABELS[resolvedState];

  const hasLatency =
    resolvedState === HEALTH_STATES.ONLINE &&
    typeof snapshot?.latencyMs === "number" &&
    Number.isFinite(snapshot.latencyMs);

  if (hasLatency) {
    headerLatencyEl.textContent = `· ${snapshot.latencyMs}ms`;
    headerLatencyEl.hidden = false;
  } else {
    headerLatencyEl.textContent = "";
    headerLatencyEl.hidden = true;
  }

  serviceValueEl.textContent =
    typeof snapshot?.service === "string" && snapshot.service
      ? snapshot.service
      : "—";

  latencyValueEl.textContent =
    typeof snapshot?.latencyMs === "number" && Number.isFinite(snapshot.latencyMs)
      ? `${snapshot.latencyMs} ms`
      : "—";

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

  const isProblem =
    resolvedState === HEALTH_STATES.OFFLINE ||
    resolvedState === HEALTH_STATES.ERROR;
  const stateChanged = resolvedState !== lastHealthState;
  if (stateChanged) {
    drawerUserPinned = false;
  }
  if (isProblem) {
    if (!drawerUserPinned) {
      setDrawerOpen(true);
    }
  } else if (resolvedState === HEALTH_STATES.ONLINE && !drawerUserPinned) {
    setDrawerOpen(false);
  }
  lastHealthState = resolvedState;
}

function resolveStudioState(captureSnap, analysisSnap) {
  const captureState = CAPTURE_STATES[captureSnap?.state?.toUpperCase?.()]
    ? captureSnap.state
    : Object.values(CAPTURE_STATES).includes(captureSnap?.state)
      ? captureSnap.state
      : CAPTURE_STATES.IDLE;
  const analysisState = Object.values(ANALYSIS_STATES).includes(
    analysisSnap?.state
  )
    ? analysisSnap.state
    : ANALYSIS_STATES.IDLE;

  if (captureState === CAPTURE_STATES.ERROR) {
    return {
      studioState: "error",
      noticeKind: "error",
      noticeText: formatCaptureError(captureSnap?.error),
    };
  }
  if (captureState === CAPTURE_STATES.STARTING) {
    return { studioState: "starting", noticeKind: null, noticeText: "" };
  }
  if (analysisState === ANALYSIS_STATES.ERROR) {
    return {
      studioState: "error",
      noticeKind: "error",
      noticeText:
        typeof analysisSnap?.error === "string" && analysisSnap.error
          ? analysisSnap.error
          : "Analyse fehlgeschlagen.",
    };
  }
  if (analysisState === ANALYSIS_STATES.RECONNECTING) {
    return {
      studioState: "reconnecting",
      noticeKind: "warn",
      noticeText:
        typeof analysisSnap?.error === "string" && analysisSnap.error
          ? analysisSnap.error
          : "Verbindung zum Backend unterbrochen – Reconnect läuft…",
    };
  }
  if (analysisState === ANALYSIS_STATES.SILENT) {
    return {
      studioState: "silent",
      noticeKind: "warn",
      noticeText: "Kein Audiosignal im Tab erkannt.",
    };
  }
  if (analysisState === ANALYSIS_STATES.BUFFERING) {
    return { studioState: "buffering", noticeKind: null, noticeText: "" };
  }
  if (
    captureState === CAPTURE_STATES.CAPTURING ||
    analysisState === ANALYSIS_STATES.OK
  ) {
    return { studioState: "capturing", noticeKind: null, noticeText: "" };
  }
  return { studioState: "idle", noticeKind: null, noticeText: "" };
}

function formatCaptureTelemetryLine(captureSnap, analysisSnap, studioState) {
  if (captureSnap?.state === CAPTURE_STATES.CAPTURING) {
    const parts = [];
    parts.push(
      typeof captureSnap.sampleRate === "number" &&
        Number.isFinite(captureSnap.sampleRate)
        ? `${(captureSnap.sampleRate / 1000).toFixed(1)} kHz`
        : "— kHz"
    );
    if (
      typeof captureSnap.channelCount === "number" &&
      captureSnap.channelCount > 0
    ) {
      parts.push(`${captureSnap.channelCount} Ch`);
    }
    parts.push(
      captureSnap.passthroughActive ? "PASSTHROUGH ON" : "PASSTHROUGH OFF"
    );
    return parts.join(" · ");
  }

  if (captureSnap?.state === CAPTURE_STATES.STARTING) {
    return "PASSTHROUGH WIRD GESTARTET…";
  }

  if (
    studioState !== "idle" &&
    typeof analysisSnap?.duration === "number" &&
    Number.isFinite(analysisSnap.duration) &&
    typeof analysisSnap?.sampleRate === "number" &&
    Number.isFinite(analysisSnap.sampleRate)
  ) {
    return `${analysisSnap.duration.toFixed(1)} s @ ${(
      analysisSnap.sampleRate / 1000
    ).toFixed(2)} kHz · PASSTHROUGH OFF`;
  }

  if (
    studioState !== "idle" &&
    typeof analysisSnap?.bufferedSec === "number" &&
    Number.isFinite(analysisSnap.bufferedSec)
  ) {
    return `${analysisSnap.bufferedSec.toFixed(1)} s gepuffert · PASSTHROUGH OFF`;
  }

  return "— · PASSTHROUGH OFF";
}

function renderMatchingCard(analysisSnap, studioState) {
  if (studioState === "idle") {
    matchingSummaryEl.textContent = "CAMELOT · ±3% BPM";
    matchingChipsEl.replaceChildren();
    matchingChipsEl.hidden = true;
    matchingNoteEl.textContent =
      "Starte Tab-Capture für harmonische Camelot- & BPM-Empfehlungen (Track-Matches folgen in Phase 4).";
    return;
  }

  const matches = getHarmonicMatches(analysisSnap?.key);
  const bpmRange = computeBpmMatchRange(analysisSnap?.bpm);

  const summaryParts = [];
  if (matches.length > 0) {
    summaryParts.push(matches.map((m) => m.code).join(" · "));
  }
  if (bpmRange) {
    summaryParts.push(`±${bpmRange.tolerancePercent}%`);
  }
  matchingSummaryEl.textContent =
    summaryParts.length > 0 ? summaryParts.join(" · ") : "CAMELOT · ±3% BPM";

  const chipFragment = document.createDocumentFragment();
  const relationTitles = Object.freeze({
    "-1": "-1 Quintenzirkel",
    same: "Identische Tonart",
    "+1": "+1 Quintenzirkel",
    parallel: "Paralleltonart",
  });

  for (const match of matches) {
    const chip = document.createElement("span");
    chip.className = "match-chip";
    chip.dataset.relation = match.relation;
    chip.title = relationTitles[match.relation] || match.code;
    chip.textContent = `${match.code} · ${match.key}`;
    chipFragment.appendChild(chip);
  }

  if (bpmRange) {
    const bpmChip = document.createElement("span");
    bpmChip.className = "match-chip match-chip--bpm";
    bpmChip.title = "Harmonischer Tempo-Korridor (±3 %)";
    bpmChip.textContent = `±${bpmRange.tolerancePercent}% · ${bpmRange.min}–${bpmRange.max} BPM`;
    chipFragment.appendChild(bpmChip);
  }

  matchingChipsEl.replaceChildren(chipFragment);
  matchingChipsEl.hidden = matchingChipsEl.childElementCount === 0;

  matchingNoteEl.textContent =
    matchingChipsEl.childElementCount > 0
      ? "Harmonic-Mixing-Korridor (Track-Vorschläge folgen in Phase 4)."
      : "Warte auf verwertbares Tonart-/Tempo-Fenster für Camelot-Nachbarn…";
}

function resolveSafeCoverUrl(rawUrl) {
  if (typeof rawUrl !== "string") {
    return null;
  }
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed === failedCoverUrl) {
    return null;
  }
  if (LOCAL_COVER_URL_RE.test(trimmed)) {
    return trimmed;
  }
  if (/^\/api\/cover\/[a-f0-9]{24}$/.test(trimmed)) {
    const full = `${BACKEND_BASE_URL}${trimmed}`;
    return full === failedCoverUrl ? null : full;
  }
  return null;
}

function renderHeroCover(coverUrl) {
  const safeUrl = resolveSafeCoverUrl(coverUrl);
  const existingImg = document.getElementById("hero-cover-img");

  if (!safeUrl) {
    if (existingImg) {
      existingImg.remove();
    }
    heroCoverSvgEl.removeAttribute("hidden");
    return;
  }

  heroCoverSvgEl.setAttribute("hidden", "");
  if (existingImg && existingImg.getAttribute("src") === safeUrl) {
    return;
  }

  const img = existingImg || document.createElement("img");
  img.id = "hero-cover-img";
  img.className = "cover-img";
  img.alt = "Album-Cover";
  img.setAttribute("src", safeUrl);
  img.onerror = () => {
    console.warn("[Chromaflow] cover image failed to load:", safeUrl);
    failedCoverUrl = safeUrl;
    img.remove();
    heroCoverSvgEl.removeAttribute("hidden");
  };
  if (!existingImg) {
    heroCoverSlotEl.appendChild(img);
  }
}

function renderStudioUi() {
  const captureState = Object.values(CAPTURE_STATES).includes(
    currentCaptureSnapshot?.state
  )
    ? currentCaptureSnapshot.state
    : CAPTURE_STATES.IDLE;

  const { studioState, noticeKind, noticeText } = resolveStudioState(
    currentCaptureSnapshot,
    currentAnalysisSnapshot
  );

  heroCardEl.dataset.studioState = studioState;
  captureCardEl.dataset.studioState = studioState;
  captureBadgeEl.dataset.captureState = captureState;
  captureBadgeEl.dataset.studioState = studioState;
  captureLabelEl.textContent = STUDIO_STATE_LABELS[studioState] || "IDLE";

  // Track-Hero title, subtitle, cover, genre & re-scan control
  const rawCaptureTitle =
    typeof currentCaptureSnapshot?.tabTitle === "string" &&
    currentCaptureSnapshot.tabTitle.trim()
      ? currentCaptureSnapshot.tabTitle.trim()
      : null;
  const displayTabTitle = rawCaptureTitle || activeTabTitle || "AKTIVER TAB";

  const isCapturing = captureState === CAPTURE_STATES.CAPTURING;
  const isTrackMatched =
    studioState !== "idle" &&
    (currentTrackSnapshot?.state === TRACK_STATES.MATCHED ||
      currentTrackSnapshot?.state === TRACK_STATES.COOLDOWN) &&
    typeof currentTrackSnapshot?.title === "string" &&
    currentTrackSnapshot.title.trim().length > 0;

  identifyBtnEl.hidden = !isCapturing;
  const isScanning = Boolean(currentTrackSnapshot?.scanning);
  identifyBtnEl.disabled = !isCapturing || isScanning;
  identifyBtnEl.dataset.scanning = isScanning ? "true" : "false";

  const trackStateLabel = currentTrackSnapshot?.state || TRACK_STATES.IDLE;
  const trackSourceLabel = currentTrackSnapshot?.source || "—";
  const diagAttempts =
    typeof currentTrackSnapshot?.scanAttempts === "number"
      ? currentTrackSnapshot.scanAttempts
      : 0;
  const diagMaxAttempts =
    typeof currentTrackSnapshot?.maxScanAttempts === "number"
      ? currentTrackSnapshot.maxScanAttempts
      : 3;
  const trackDiagBase = `${trackStateLabel} · ${trackSourceLabel} (${diagAttempts}/${diagMaxAttempts}) · cover=${currentTrackSnapshot?.coverUrl ? "ok" : "none"}`;
  diagTabTitleValueEl.textContent =
    rawCaptureTitle || activeTabTitle || "— (nicht verfügbar)";
  diagTrackValueEl.textContent = currentTrackSnapshot?.error
    ? `${trackDiagBase} · ${currentTrackSnapshot.error}`
    : trackDiagBase;

  if (studioState === "idle") {
    heroTitleEl.textContent = "BEREIT FÜR ANALYSE";
    heroTitleEl.removeAttribute("title");
    heroSubtitleEl.textContent =
      "Wähle einen Tab mit Audio und starte Capture";
    heroSubtitleEl.removeAttribute("title");
    renderHeroCover(null);
    analysisGenreEl.textContent = "GENRE —";
    genreBadgeEl.dataset.active = "false";
  } else if (isTrackMatched) {
    const trackTitle = currentTrackSnapshot.title.trim();
    const trackArtist =
      typeof currentTrackSnapshot.artist === "string" &&
      currentTrackSnapshot.artist.trim()
        ? currentTrackSnapshot.artist.trim()
        : "Unbekannter Artist";
    const attempts =
      typeof currentTrackSnapshot.scanAttempts === "number"
        ? Math.max(1, currentTrackSnapshot.scanAttempts)
        : 1;
    const maxAttempts =
      typeof currentTrackSnapshot.maxScanAttempts === "number"
        ? currentTrackSnapshot.maxScanAttempts
        : 3;

    heroTitleEl.textContent = trackTitle;
    heroTitleEl.setAttribute("title", trackTitle);

    if (currentTrackSnapshot.isProvisional && currentTrackSnapshot.canUpgrade) {
      const subText = `${trackArtist} · Vorläufig (Suche ${attempts}/${maxAttempts}…)`;
      heroSubtitleEl.textContent = subText;
      heroSubtitleEl.setAttribute(
        "title",
        `${trackArtist} — Vorläufiger Tab-Titel-Treffer, Audio-Fingerprint-Suche läuft (${attempts}/${maxAttempts})`
      );
    } else if (currentTrackSnapshot.source === "tab_title") {
      heroSubtitleEl.textContent = `${trackArtist} · via Tab-Titel`;
      heroSubtitleEl.setAttribute("title", `${trackArtist} — via Tab-Titel`);
    } else {
      heroSubtitleEl.textContent = trackArtist;
      heroSubtitleEl.setAttribute(
        "title",
        `${trackArtist} — Erkannt via Audio-Fingerprint`
      );
    }

    renderHeroCover(currentTrackSnapshot.coverUrl);

    if (
      typeof currentTrackSnapshot.genre === "string" &&
      currentTrackSnapshot.genre.trim()
    ) {
      analysisGenreEl.textContent = currentTrackSnapshot.genre
        .trim()
        .toUpperCase();
      genreBadgeEl.dataset.active = "true";
    } else {
      analysisGenreEl.textContent = "GENRE —";
      genreBadgeEl.dataset.active = "false";
    }
  } else {
    heroTitleEl.textContent = "LIVE AUDIO STREAM";
    heroTitleEl.removeAttribute("title");
    renderHeroCover(null);
    analysisGenreEl.textContent = "GENRE —";
    genreBadgeEl.dataset.active = "false";

    const attempts =
      typeof currentTrackSnapshot?.scanAttempts === "number"
        ? currentTrackSnapshot.scanAttempts
        : 0;
    const maxAttempts =
      typeof currentTrackSnapshot?.maxScanAttempts === "number"
        ? currentTrackSnapshot.maxScanAttempts
        : 3;
    const isInitialTrackBuffering =
      isCapturing &&
      (currentTrackSnapshot?.state === TRACK_STATES.BUFFERING ||
        currentTrackSnapshot?.state === TRACK_STATES.IDLE);

    if (studioState === "silent") {
      heroSubtitleEl.textContent = displayTabTitle;
      heroSubtitleEl.setAttribute("title", displayTabTitle);
    } else if (
      isScanning ||
      (currentTrackSnapshot?.canUpgrade && attempts > 0)
    ) {
      const shownAttempt = Math.max(1, attempts);
      heroSubtitleEl.textContent = `Suche läuft… (${shownAttempt}/${maxAttempts}) · ${displayTabTitle}`;
      heroSubtitleEl.setAttribute(
        "title",
        `Track-Suche (${shownAttempt}/${maxAttempts}) — ${displayTabTitle}`
      );
    } else if (isInitialTrackBuffering) {
      heroSubtitleEl.textContent = `Track-Suche startet… · ${displayTabTitle}`;
      heroSubtitleEl.setAttribute(
        "title",
        `Audio-Puffer wird für Track-Suche gefüllt — ${displayTabTitle}`
      );
    } else {
      heroSubtitleEl.textContent = displayTabTitle;
      heroSubtitleEl.setAttribute("title", displayTabTitle);
    }
  }

  // BPM + Beat Pulse
  const rawBpm = currentAnalysisSnapshot?.bpm;
  const hasBpm =
    studioState !== "idle" &&
    typeof rawBpm === "number" &&
    Number.isFinite(rawBpm) &&
    rawBpm > 0;
  const roundedBpm = hasBpm ? Math.round(rawBpm) : null;

  if (roundedBpm !== null) {
    analysisBpmEl.textContent = `${roundedBpm} BPM`;
  } else if (studioState === "buffering") {
    analysisBpmEl.textContent = "SYNC…";
  } else {
    analysisBpmEl.textContent = "— BPM";
  }

  const shouldPulse =
    studioState === "capturing" &&
    roundedBpm !== null &&
    roundedBpm >= 30 &&
    roundedBpm <= 300;
  bpmBadgeEl.dataset.pulsing = shouldPulse ? "true" : "false";
  if (shouldPulse) {
    bpmBadgeEl.style.setProperty("--bpm", String(roundedBpm));
  } else {
    bpmBadgeEl.style.removeProperty("--bpm");
  }

  // Key + Camelot
  const formattedKey =
    studioState !== "idle" && studioState !== "silent"
      ? formatKeyWithCamelot(currentAnalysisSnapshot?.key)
      : null;
  analysisKeyEl.textContent = formattedKey || "— KEY";

  // Confidence bar + breakdown tooltip
  const rawConf = currentAnalysisSnapshot?.confidence;
  const confPct =
    studioState !== "idle" &&
    typeof rawConf === "number" &&
    Number.isFinite(rawConf)
      ? Math.max(0, Math.min(100, Math.round(rawConf * 100)))
      : null;

  analysisConfidenceEl.textContent = confPct !== null ? `${confPct}%` : "—";
  confidenceFillEl.style.width = `${confPct ?? 0}%`;
  confidenceTrackEl.setAttribute("aria-valuenow", String(confPct ?? 0));

  const keyConf = currentAnalysisSnapshot?.keyConfidence;
  const bpmConf = currentAnalysisSnapshot?.bpmConfidence;
  const hasKeyConf =
    studioState !== "idle" &&
    typeof keyConf === "number" &&
    Number.isFinite(keyConf);
  const hasBpmConf =
    studioState !== "idle" &&
    typeof bpmConf === "number" &&
    Number.isFinite(bpmConf);
  if (hasKeyConf || hasBpmConf) {
    const keyPart = hasKeyConf
      ? `Key: ${Math.max(0, Math.min(100, Math.round(keyConf * 100)))}%`
      : "Key: —";
    const bpmPart = hasBpmConf
      ? `BPM: ${Math.max(0, Math.min(100, Math.round(bpmConf * 100)))}%`
      : "BPM: —";
    confidenceTooltipEl.textContent = `${keyPart} · ${bpmPart}`;
  } else {
    confidenceTooltipEl.textContent = "Analyse-Konfidenz";
  }

  // Capture telemetry line
  captureTelemetryEl.textContent = formatCaptureTelemetryLine(
    currentCaptureSnapshot,
    currentAnalysisSnapshot,
    studioState
  );

  // Notice / Error banner
  if (noticeKind && noticeText) {
    captureErrorEl.textContent = noticeText;
    captureErrorEl.classList.toggle("hint-box--error", noticeKind === "error");
    captureErrorEl.classList.toggle("hint-box--warn", noticeKind === "warn");
    captureErrorEl.hidden = false;
  } else {
    captureErrorEl.textContent = "";
    captureErrorEl.classList.remove("hint-box--error", "hint-box--warn");
    captureErrorEl.hidden = true;
  }

  // CTA Button
  if (captureState === CAPTURE_STATES.STARTING) {
    captureToggleBtnEl.disabled = true;
    captureToggleBtnEl.dataset.action = "start";
    captureToggleLabelEl.textContent = "STARTING…";
  } else if (captureState === CAPTURE_STATES.CAPTURING) {
    captureToggleBtnEl.disabled = false;
    captureToggleBtnEl.dataset.action = "stop";
    captureToggleLabelEl.textContent = "[ STOP CAPTURE ]";
  } else {
    captureToggleBtnEl.disabled = false;
    captureToggleBtnEl.dataset.action = "start";
    captureToggleLabelEl.textContent = "[ REC TAB AUDIO ]";
  }

  // VU-Meter Port subscription only while capturing is active
  if (captureState === CAPTURE_STATES.CAPTURING) {
    ensureVuPortConnected();
  } else {
    disconnectVuPort();
  }

  // Matching card Camelot & ±3% BPM bridge
  renderMatchingCard(currentAnalysisSnapshot, studioState);
}

function renderCaptureState(snapshot) {
  currentCaptureSnapshot =
    snapshot && typeof snapshot === "object"
      ? snapshot
      : { state: CAPTURE_STATES.IDLE };
  renderStudioUi();
}

function renderAnalysisState(snapshot) {
  currentAnalysisSnapshot =
    snapshot && typeof snapshot === "object"
      ? snapshot
      : { state: ANALYSIS_STATES.IDLE };
  renderStudioUi();
}

function renderTrackState(snapshot) {
  failedCoverUrl = null;
  currentTrackSnapshot =
    snapshot && typeof snapshot === "object"
      ? snapshot
      : { state: TRACK_STATES.IDLE };
  renderStudioUi();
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

async function readActiveTabInfo() {
  let foundId = null;
  let foundTitle = null;

  for (const queryOpts of [
    { active: true, lastFocusedWindow: true },
    { active: true, currentWindow: true },
  ]) {
    try {
      const [tab] = await chrome.tabs.query(queryOpts);
      const tabId = typeof tab?.id === "number" ? tab.id : null;
      const tabTitle =
        typeof tab?.title === "string" && tab.title.trim()
          ? tab.title.replace(/\s+/g, " ").trim().slice(0, 300)
          : null;
      if (tabId !== null && foundId === null) {
        foundId = tabId;
      }
      if (tabId !== null && tabTitle) {
        foundId = tabId;
        foundTitle = tabTitle;
        break;
      }
      if (tabTitle && !foundTitle) {
        foundTitle = tabTitle;
      }
    } catch {
      // Best-effort lookup under activeTab
    }
  }

  if (!foundTitle && typeof foundId === "number") {
    try {
      const tab = await chrome.tabs.get(foundId);
      if (typeof tab?.title === "string" && tab.title.trim()) {
        foundTitle = tab.title.replace(/\s+/g, " ").trim().slice(0, 300);
      }
    } catch {
      // Tab title may be unavailable on restricted browser pages
    }
  }

  return { tabId: foundId, tabTitle: foundTitle };
}

async function runStartCapture(streamIdPromise, tabId, tabTitle) {
  let resolvedTabId = tabId;
  let resolvedTabTitle = tabTitle;
  if (!resolvedTabTitle) {
    const fresh = await readActiveTabInfo();
    if (typeof resolvedTabId !== "number" && typeof fresh.tabId === "number") {
      resolvedTabId = fresh.tabId;
    }
    if (fresh.tabTitle) {
      resolvedTabTitle = fresh.tabTitle;
      activeTabTitle = fresh.tabTitle;
    }
  }

  renderCaptureState({
    state: CAPTURE_STATES.STARTING,
    tabId: resolvedTabId,
    tabTitle: resolvedTabTitle,
  });
  try {
    const streamId = await streamIdPromise;
    const snapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.START_CAPTURE,
      streamId,
      tabId: resolvedTabId,
      tabTitle: resolvedTabTitle,
    });
    renderCaptureState(snapshot);
  } catch (err) {
    renderCaptureState({
      state: CAPTURE_STATES.ERROR,
      tabId: resolvedTabId,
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
  if (currentCaptureSnapshot?.state === CAPTURE_STATES.CAPTURING) {
    void runStopCapture();
    return;
  }

  // Call getMediaStreamId synchronously inside the click event so the user gesture stays valid.
  const streamIdPromise = requestTabStreamId(activeTabId);
  void runStartCapture(streamIdPromise, activeTabId, activeTabTitle);
}

async function handleIdentifyClick() {
  if (currentCaptureSnapshot?.state !== CAPTURE_STATES.CAPTURING) {
    return;
  }
  identifyBtnEl.disabled = true;
  identifyBtnEl.dataset.scanning = "true";
  try {
    const fresh = await readActiveTabInfo();
    if (
      fresh.tabTitle &&
      fresh.tabTitle !== currentCaptureSnapshot?.tabTitle
    ) {
      activeTabTitle = fresh.tabTitle;
      currentCaptureSnapshot = {
        ...currentCaptureSnapshot,
        tabTitle: fresh.tabTitle,
      };
      try {
        await chrome.runtime.sendMessage({
          type: MSG_TYPES.UPDATE_TAB_TITLE,
          tabId: fresh.tabId ?? activeTabId,
          tabTitle: fresh.tabTitle,
        });
      } catch {
        // Best-effort title sync before force scan
      }
    }
    const res = await chrome.runtime.sendMessage({
      type: MSG_TYPES.IDENTIFY_TRACK,
      force: true,
    });
    if (res?.ok && res.snapshot && typeof res.snapshot === "object") {
      renderTrackState(res.snapshot);
    }
  } catch {
    // Non-fatal; finally block restores button state
  } finally {
    renderStudioUi();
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

  buildVuMeterSegments();
  renderVuLevel({ rms: 0, db: VU_MIN_DB, active: false });

  statusBadgeEl.addEventListener("click", () => {
    drawerUserPinned = true;
    setDrawerOpen(!drawerOpen);
  });

  refreshBtnEl.addEventListener("click", () => {
    void runLiveCheck();
  });

  captureToggleBtnEl.addEventListener("click", handleCaptureToggleClick);
  identifyBtnEl.addEventListener("click", () => {
    void handleIdentifyClick();
  });
  window.addEventListener("pagehide", disconnectVuPort);

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local") {
      return;
    }
    if (changes[STORAGE_KEYS.BACKEND_HEALTH]?.newValue) {
      renderSnapshot(changes[STORAGE_KEYS.BACKEND_HEALTH].newValue);
    }
    if (changes[STORAGE_KEYS.CAPTURE_STATE]?.newValue) {
      renderCaptureState(changes[STORAGE_KEYS.CAPTURE_STATE].newValue);
    }
    if (changes[STORAGE_KEYS.ANALYSIS_STATE]?.newValue) {
      renderAnalysisState(changes[STORAGE_KEYS.ANALYSIS_STATE].newValue);
    }
    if (changes[STORAGE_KEYS.TRACK_STATE]?.newValue) {
      renderTrackState(changes[STORAGE_KEYS.TRACK_STATE].newValue);
    }
  });

  const tabInfo = await readActiveTabInfo();
  if (typeof tabInfo.tabId === "number") {
    activeTabId = tabInfo.tabId;
  }
  if (tabInfo.tabTitle) {
    activeTabTitle = tabInfo.tabTitle;
  }

  try {
    const captureSnapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.GET_CAPTURE_STATE,
    });
    if (captureSnapshot && typeof captureSnapshot.state === "string") {
      currentCaptureSnapshot = captureSnapshot;
    }
  } catch {
    currentCaptureSnapshot = { state: CAPTURE_STATES.IDLE };
  }

  if (
    currentCaptureSnapshot?.state === CAPTURE_STATES.CAPTURING &&
    activeTabTitle &&
    activeTabTitle !== currentCaptureSnapshot?.tabTitle &&
    (currentCaptureSnapshot?.tabId == null ||
      (typeof activeTabId === "number" &&
        currentCaptureSnapshot.tabId === activeTabId))
  ) {
    currentCaptureSnapshot = {
      ...currentCaptureSnapshot,
      tabTitle: activeTabTitle,
    };
    void chrome.runtime.sendMessage({
      type: MSG_TYPES.UPDATE_TAB_TITLE,
      tabId: activeTabId,
      tabTitle: activeTabTitle,
    });
  }

  try {
    const analysisSnapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.GET_ANALYSIS_STATE,
    });
    if (analysisSnapshot && typeof analysisSnapshot.state === "string") {
      currentAnalysisSnapshot = analysisSnapshot;
    }
  } catch {
    currentAnalysisSnapshot = { state: ANALYSIS_STATES.IDLE };
  }

  try {
    const trackSnapshot = await chrome.runtime.sendMessage({
      type: MSG_TYPES.GET_TRACK_STATE,
    });
    if (trackSnapshot && typeof trackSnapshot.state === "string") {
      currentTrackSnapshot = trackSnapshot;
    }
  } catch {
    currentTrackSnapshot = { state: TRACK_STATES.IDLE };
  }

  renderStudioUi();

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
