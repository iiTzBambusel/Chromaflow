import { MSG_TARGETS, MSG_TYPES } from "./shared/config.js";
import { createCaptureAudioGraph } from "./offscreen/audio_graph.js";

let activeSession = null;
let operationQueue = Promise.resolve();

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

async function stopActiveCapture() {
  const session = activeSession;
  activeSession = null;
  if (session?.graph) {
    await session.graph.dispose();
  }
  return { ok: true };
}

async function handleUnexpectedStreamEnded(tabId) {
  if (activeSession && (tabId == null || activeSession.tabId === tabId)) {
    activeSession = null;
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
}

async function startCaptureFromStreamId(streamId, tabId) {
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

  let graph;
  try {
    graph = await createCaptureAudioGraph(mediaStream, {
      onTrackEnded: () => {
        void handleUnexpectedStreamEnded(normalizedTabId);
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

  activeSession = {
    tabId: normalizedTabId,
    graph,
  };

  return {
    ok: true,
    tabId: normalizedTabId,
    sampleRate: graph.sampleRate,
    channelCount: graph.channelCount,
    passthroughActive: graph.passthroughActive,
    audioContextState: graph.audioContext.state,
  };
}

function getCurrentStatus() {
  if (!activeSession?.graph) {
    return {
      ok: true,
      capturing: false,
      tabId: null,
      sampleRate: null,
      channelCount: null,
      passthroughActive: false,
      audioContextState: null,
    };
  }

  return {
    ok: true,
    capturing: true,
    tabId: activeSession.tabId,
    ...activeSession.graph.getInfo(),
  };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) {
    return false;
  }

  if (message?.target !== MSG_TARGETS.OFFSCREEN) {
    return false;
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_START_CAPTURE) {
    enqueue(() => startCaptureFromStreamId(message.streamId, message.tabId))
      .then(sendResponse)
      .catch((err) =>
        sendResponse({
          ok: false,
          error:
            err?.message ||
            "Unbekannter Fehler beim Starten des Offscreen-Captures.",
        })
      );
    return true;
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_STOP_CAPTURE) {
    enqueue(() => stopActiveCapture())
      .then(sendResponse)
      .catch((err) =>
        sendResponse({
          ok: false,
          error:
            err?.message ||
            "Unbekannter Fehler beim Stoppen des Offscreen-Captures.",
        })
      );
    return true;
  }

  if (message?.type === MSG_TYPES.OFFSCREEN_GET_STATUS) {
    sendResponse(getCurrentStatus());
    return false;
  }

  return false;
});
