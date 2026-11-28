import {
  MSG_TARGETS,
  MSG_TYPES,
  PORT_NAMES,
  SLIDING_WINDOW_SEC,
  VU_MIN_DB,
  VU_UPDATE_INTERVAL_MS,
} from "./shared/config.js";
import { createAnalysisDispatcher } from "./offscreen/analysis_dispatcher.js";
import { createCaptureAudioGraph } from "./offscreen/audio_graph.js";
import { PcmRingBuffer } from "./offscreen/pcm_buffer.js";
import { createTrackRecognizer } from "./offscreen/track_recognizer.js";
import { rmsToDb } from "./shared/vu_meter.js";

let activeSession = null;
let operationQueue = Promise.resolve();
const vuPorts = new Set();
let vuTimerId = null;

function enqueue(task) {
  const nextOperation = operationQueue.then(task, task);
  operationQueue = nextOperation.catch(() => {});
  return nextOperation;
}

function stopMediaStreamTracks(mediaStream) {
  if (!mediaStream || typeof mediaStream.getTracks !== "function") {
    return;
  }
  for (const track of mediaStream.getTracks()) {
    try {
      track.stop();
    } catch {
      // Ignore tracks that are already stopped
    }
  }
}

async function sendAnalysisUpdate(tabId, snapshot) {
  try {
    await chrome.runtime.sendMessage({
      target: MSG_TARGETS.BACKGROUND,
      type: MSG_TYPES.ANALYSIS_UPDATE,
      tabId: tabId ?? null,
      snapshot,
    });
  } catch {
    // Background service worker may be waking or closing
  }
}

async function sendTrackUpdate(tabId, snapshot) {
  try {
    const res = await chrome.runtime.sendMessage({
      target: MSG_TARGETS.BACKGROUND,
      type: MSG_TYPES.TRACK_UPDATE,
      tabId: tabId ?? null,
      snapshot,
    });
    if (res?.ok === false || res?.ignored) {
      console.warn("[Chromaflow] TRACK_UPDATE rejected/ignored:", res);
    }
  } catch (err) {
    console.warn("[Chromaflow] TRACK_UPDATE failed:", err);
  }
}

function stopVuMeterLoop() {
  if (vuTimerId !== null) {
    clearInterval(vuTimerId);
    vuTimerId = null;
  }
}

function disconnectAllVuPorts() {
  stopVuMeterLoop();
  for (const port of Array.from(vuPorts)) {
    try {
      port.postMessage({
        type: "vu-level",
        rms: 0,
        db: VU_MIN_DB,
        silent: true,
      });
    } catch {
      // Port may already be closing
    }
    try {
      port.disconnect();
    } catch {
      // Ignore already-disconnected ports
    }
    vuPorts.delete(port);
  }
}

function broadcastVuSample() {
  if (vuPorts.size === 0 || !activeSession?.graph) {
    stopVuMeterLoop();
    return;
  }
  const rms = activeSession.graph.measureRms();
  const payload = {
    type: "vu-level",
    rms,
    db: rmsToDb(rms, VU_MIN_DB),
    silent: rms <= 1e-6,
  };
  for (const port of Array.from(vuPorts)) {
    try {
      port.postMessage(payload);
    } catch {
      vuPorts.delete(port);
    }
  }
  if (vuPorts.size === 0) {
    stopVuMeterLoop();
  }
}

function startVuMeterLoopIfNeeded() {
  if (vuPorts.size === 0 || !activeSession?.graph) {
    return;
  }
  broadcastVuSample();
  if (vuTimerId === null) {
    vuTimerId = setInterval(broadcastVuSample, VU_UPDATE_INTERVAL_MS);
  }
}

async function stopActiveCapture() {
  const session = activeSession;
  activeSession = null;
  disconnectAllVuPorts();
  session?.trackRecognizer?.stop();
  if (session?.dispatcher) {
    try {
      await session.dispatcher.stop();
    } catch {
      // Ignore dispatcher stop errors during teardown
    }
  }
  session?.pcmBuffer?.clear();
  if (session?.graph) {
    await session.graph.dispose();
  }
  return { ok: true };
}

async function handleUnexpectedStreamEnded(tabId, sessionRef = null) {
  await enqueue(async () => {
    const matchesSession = sessionRef
      ? activeSession === sessionRef
      : Boolean(activeSession && (tabId == null || activeSession.tabId === tabId));

    if (!matchesSession) {
      return;
    }

    const sessionToStop = activeSession;
    activeSession = null;
    disconnectAllVuPorts();
    sessionToStop.trackRecognizer?.stop();
    try {
      await sessionToStop.dispatcher?.stop();
    } catch {
      // Ignore dispatcher cleanup errors on unexpected stream end
    }
    sessionToStop.pcmBuffer?.clear();
    if (sessionToStop.graph) {
      await sessionToStop.graph.dispose();
    }

    try {
      await chrome.runtime.sendMessage({
        target: MSG_TARGETS.BACKGROUND,
        type: MSG_TYPES.CAPTURE_ENDED,
        tabId: tabId ?? null,
        reason: "Audio-Stream des Tabs wurde beendet.",
      });
    } catch {
      // Background worker may already have stopped the session or closed the offscreen document
    }
  });
}

async function startCaptureFromStreamId(streamId, tabId, tabTitle = null) {
  if (typeof streamId !== "string" || !streamId.trim()) {
    return {
      ok: false,
      error: "Fehlende oder ungültige Tab-Capture-Stream-ID.",
    };
  }

  const normalizedTabId = typeof tabId === "number" ? tabId : null;
  await stopActiveCapture();

  let mediaStream;
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: "tab",
          chromeMediaSourceId: streamId,
        },
      },
      video: false,
    });
  } catch (err) {
    return {
      ok: false,
      error:
        err?.message ||
        "Tab-Audio-Stream konnte via getUserMedia nicht geöffnet werden.",
    };
  }

  let pcmBuffer = null;
  let graph;
  let sessionRef = null;
  try {
    graph = await createCaptureAudioGraph(mediaStream, {
      onTrackEnded: () => {
        void handleUnexpectedStreamEnded(normalizedTabId, sessionRef);
      },
      onPcmChunk: (chunk, sampleRate) => {
        if (!pcmBuffer) {
          pcmBuffer = new PcmRingBuffer(sampleRate, SLIDING_WINDOW_SEC);
        }
        pcmBuffer.push(chunk);
      },
    });
  } catch (err) {
    stopMediaStreamTracks(mediaStream);
    return {
      ok: false,
      error:
        err?.message || "Web-Audio-Pipeline konnte nicht gestartet werden.",
    };
  }

  if (!pcmBuffer) {
    pcmBuffer = new PcmRingBuffer(graph.sampleRate, SLIDING_WINDOW_SEC);
  }

  const dispatcher = createAnalysisDispatcher({
    sampleRate: graph.sampleRate,
    buffer: pcmBuffer,
    onUpdate: (snapshot) => {
      if (activeSession?.dispatcher === dispatcher) {
        activeSession.lastAnalysis = snapshot;
        void sendAnalysisUpdate(normalizedTabId, snapshot);
        activeSession.trackRecognizer?.notifyAnalysis({
          status: snapshot.state,
          duration: snapshot.duration,
          regimeEpoch: snapshot.regimeEpoch,
        });
      }
    },
  });

  const trackRecognizer = createTrackRecognizer({
    sessionId: dispatcher.sessionId,
    tabTitle,
    onUpdate: (trackSnapshot) => {
      if (activeSession?.trackRecognizer === trackRecognizer) {
        activeSession.lastTrack = trackSnapshot;
        void sendTrackUpdate(normalizedTabId, trackSnapshot);
      }
    },
  });

  sessionRef = {
    tabId: normalizedTabId,
    tabTitle: typeof tabTitle === "string" ? tabTitle : null,
    graph,
    pcmBuffer,
    dispatcher,
    trackRecognizer,
    lastAnalysis: null,
    lastTrack: null,
  };
  activeSession = sessionRef;
  dispatcher.start();
  startVuMeterLoopIfNeeded();

  return {
    ok: true,
    tabId: normalizedTabId,
    tabTitle: activeSession.tabTitle,
    sampleRate: graph.sampleRate,
    channelCount: graph.channelCount,
    passthroughActive: graph.passthroughActive,
    pcmTapActive: graph.pcmTapActive,
    audioContextState: graph.audioContext.state,
  };
}

function getCurrentStatus() {
  if (!activeSession?.graph) {
    return {
      ok: true,
      capturing: false,
      tabId: null,
      tabTitle: null,
      sampleRate: null,
      channelCount: null,
      passthroughActive: false,
      pcmTapActive: false,
      audioContextState: null,
      bufferedSec: 0,
      lastAnalysis: null,
      lastTrack: null,
      vuSubscribers: vuPorts.size,
    };
  }

  return {
    ok: true,
    capturing: true,
    tabId: activeSession.tabId,
    tabTitle: activeSession.tabTitle,
    ...activeSession.graph.getInfo(),
    bufferedSec: activeSession.pcmBuffer?.durationSec ?? 0,
    lastAnalysis: activeSession.lastAnalysis ?? null,
    lastTrack: activeSession.lastTrack ?? null,
    vuSubscribers: vuPorts.size,
  };
}

chrome.runtime.onConnect.addListener((port) => {
  if (port.sender?.id !== chrome.runtime.id) {
    return;
  }
  if (port.name !== PORT_NAMES.VU_METER) {
    return;
  }

  vuPorts.add(port);
  port.onDisconnect.addListener(() => {
    vuPorts.delete(port);
    if (vuPorts.size === 0) {
      stopVuMeterLoop();
    }
  });

  if (activeSession?.graph) {
    startVuMeterLoopIfNeeded();
  } else {
    try {
      port.postMessage({
        type: "vu-level",
        rms: 0,
        db: VU_MIN_DB,
        silent: true,
      });
    } catch {
      vuPorts.delete(port);
    }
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

  if (message?.target !== MSG_TARGETS.OFFSCREEN) {
    return false;
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_START_CAPTURE) {
    return respondAsync(
      sendResponse,
      () =>
        enqueue(() =>
          startCaptureFromStreamId(
            message.streamId,
            message.tabId,
            message.tabTitle
          )
        ),
      (err) => ({
        ok: false,
        error:
          err?.message ||
          "Unbekannter Fehler beim Starten des Offscreen-Captures.",
      })
    );
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_UPDATE_TAB_TITLE) {
    if (activeSession?.trackRecognizer) {
      activeSession.tabTitle =
        typeof message.tabTitle === "string" ? message.tabTitle : null;
      activeSession.trackRecognizer.setTabTitle(activeSession.tabTitle);
    }
    sendResponse({ ok: true });
    return false;
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_IDENTIFY_TRACK) {
    if (!activeSession?.trackRecognizer) {
      sendResponse({ ok: false, error: "Kein aktives Tab-Capture." });
      return false;
    }
    const sessionRef = activeSession;
    return respondAsync(
      sendResponse,
      async () => {
        const snapshot = await sessionRef.trackRecognizer.identifyNow({
          force: Boolean(message.force),
        });
        if (activeSession === sessionRef && snapshot) {
          sessionRef.lastTrack = snapshot;
        }
        return { ok: true, snapshot };
      },
      (err) => ({
        ok: false,
        error: err?.message || "Track-Erkennung fehlgeschlagen.",
      })
    );
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_STOP_CAPTURE) {
    return respondAsync(
      sendResponse,
      () => enqueue(() => stopActiveCapture()),
      (err) => ({
        ok: false,
        error:
          err?.message ||
          "Unbekannter Fehler beim Stoppen des Offscreen-Captures.",
      })
    );
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_GET_STATUS) {
    sendResponse(getCurrentStatus());
    return false;
  }

  return false;
});
