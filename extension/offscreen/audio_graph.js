export const DEFAULT_ANALYSER_FFT_SIZE = 2048;
export const DEFAULT_WORKLET_CHUNK_SIZE = 4096;

function stopStreamTracks(mediaStream) {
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

/**
 * Create a Web Audio graph that passes captured tab audio through to the
 * system output (AudioDestinationNode) while exposing an AnalyserNode tap
 * and an optional AudioWorkletNode PCM stream tap.
 */
export async function createCaptureAudioGraph(
  mediaStream,
  {
    onTrackEnded = null,
    onPcmChunk = null,
    audioContextOptions = undefined,
    fftSize = DEFAULT_ANALYSER_FFT_SIZE,
    workletChunkSize = DEFAULT_WORKLET_CHUNK_SIZE,
  } = {}
) {
  const audioTracks =
    mediaStream && typeof mediaStream.getAudioTracks === "function"
      ? mediaStream.getAudioTracks()
      : [];

  if (audioTracks.length === 0) {
    stopStreamTracks(mediaStream);
    throw new Error("Der erfasste Tab-Stream enthält keine Audio-Spur.");
  }

  const audioContext = audioContextOptions
    ? new AudioContext(audioContextOptions)
    : new AudioContext();

  let sourceNode = null;
  let analyserNode = null;
  let pcmWorkletNode = null;
  let silentGainNode = null;
  let disposed = false;

  const handleAudioContextStateChange = () => {
    if (!disposed && audioContext.state === "suspended") {
      void audioContext.resume().catch(() => {});
    }
  };
  audioContext.addEventListener("statechange", handleAudioContextStateChange);

  try {
    if (audioContext.state === "suspended") {
      await audioContext.resume();
    }

    sourceNode = audioContext.createMediaStreamSource(mediaStream);
    // tabCapture mutes the captured tab by default; routing to destination restores playback.
    sourceNode.connect(audioContext.destination);

    analyserNode = audioContext.createAnalyser();
    analyserNode.fftSize = fftSize;
    sourceNode.connect(analyserNode);

    if (typeof onPcmChunk === "function") {
      const workletUrl = new URL("./pcm_worklet.js", import.meta.url).href;
      await audioContext.audioWorklet.addModule(workletUrl);
      pcmWorkletNode = new AudioWorkletNode(
        audioContext,
        "chromaflow-pcm-processor",
        {
          numberOfInputs: 1,
          numberOfOutputs: 1,
          outputChannelCount: [1],
          processorOptions: { chunkSize: workletChunkSize },
        }
      );
      pcmWorkletNode.port.onmessage = (event) => {
        if (!disposed && event.data instanceof Float32Array) {
          try {
            onPcmChunk(event.data, audioContext.sampleRate);
          } catch {
            // Keep audio passthrough running even if consumer fails
          }
        }
      };

      // Route worklet through a muted GainNode so Chromium keeps pulling process().
      silentGainNode = audioContext.createGain();
      silentGainNode.gain.value = 0;
      sourceNode.connect(pcmWorkletNode);
      pcmWorkletNode.connect(silentGainNode);
      silentGainNode.connect(audioContext.destination);
    }
  } catch (err) {
    audioContext.removeEventListener(
      "statechange",
      handleAudioContextStateChange
    );
    stopStreamTracks(mediaStream);
    if (pcmWorkletNode) {
      try {
        pcmWorkletNode.port.postMessage({ type: "stop" });
        pcmWorkletNode.port.onmessage = null;
        pcmWorkletNode.disconnect();
      } catch {
        // Ignore worklet teardown errors during rollback
      }
    }
    if (silentGainNode) {
      try {
        silentGainNode.disconnect();
      } catch {
        // Ignore silent gain teardown errors during rollback
      }
    }
    if (sourceNode) {
      try {
        sourceNode.disconnect();
      } catch {
        // Ignore disconnect errors during rollback
      }
    }
    if (analyserNode) {
      try {
        analyserNode.disconnect();
      } catch {
        // Ignore disconnect errors during rollback
      }
    }
    if (audioContext.state !== "closed") {
      try {
        await audioContext.close();
      } catch {
        // Ignore close errors during rollback
      }
    }
    throw err;
  }

  const timeDomainBuffer = new Float32Array(analyserNode.fftSize);
  const primaryTrack = audioTracks[0];
  const trackSettings =
    typeof primaryTrack.getSettings === "function"
      ? primaryTrack.getSettings()
      : {};
  const channelCount =
    typeof trackSettings?.channelCount === "number" &&
    trackSettings.channelCount > 0
      ? trackSettings.channelCount
      : sourceNode.channelCount || audioContext.destination.channelCount || 2;

  const handleUnexpectedTrackEnd = () => {
    if (disposed) {
      return;
    }
    void dispose().finally(() => {
      if (typeof onTrackEnded === "function") {
        onTrackEnded();
      }
    });
  };

  for (const track of audioTracks) {
    track.addEventListener("ended", handleUnexpectedTrackEnd);
  }

  async function dispose() {
    if (disposed) {
      return;
    }
    // Set disposed before stopping tracks so intentional teardown never triggers onTrackEnded.
    disposed = true;
    audioContext.removeEventListener(
      "statechange",
      handleAudioContextStateChange
    );

    for (const track of audioTracks) {
      track.removeEventListener("ended", handleUnexpectedTrackEnd);
    }

    stopStreamTracks(mediaStream);

    if (pcmWorkletNode) {
      try {
        pcmWorkletNode.port.postMessage({ type: "stop" });
        pcmWorkletNode.port.onmessage = null;
        pcmWorkletNode.disconnect();
      } catch {
        // Ignore worklet disconnect failures during teardown
      }
    }

    if (silentGainNode) {
      try {
        silentGainNode.disconnect();
      } catch {
        // Ignore silent gain disconnect failures during teardown
      }
    }

    try {
      sourceNode.disconnect();
    } catch {
      // Ignore disconnect failures during teardown
    }

    try {
      analyserNode.disconnect();
    } catch {
      // Ignore disconnect failures during teardown
    }

    if (audioContext.state !== "closed") {
      try {
        await audioContext.close();
      } catch {
        // Ignore close failures during teardown
      }
    }
  }

  function measureRms() {
    if (disposed || audioContext.state === "closed") {
      return 0;
    }
    analyserNode.getFloatTimeDomainData(timeDomainBuffer);
    let sumSquares = 0;
    for (let i = 0; i < timeDomainBuffer.length; i += 1) {
      const sample = timeDomainBuffer[i];
      sumSquares += sample * sample;
    }
    return Math.sqrt(sumSquares / timeDomainBuffer.length);
  }

  function getInfo() {
    return {
      sampleRate: audioContext.sampleRate,
      channelCount,
      passthroughActive: !disposed,
      pcmTapActive: Boolean(pcmWorkletNode) && !disposed,
      audioContextState: audioContext.state,
      disposed,
    };
  }

  return {
    audioContext,
    sourceNode,
    analyserNode,
    pcmWorkletNode,
    mediaStream,
    sampleRate: audioContext.sampleRate,
    channelCount,
    get passthroughActive() {
      return !disposed;
    },
    get pcmTapActive() {
      return Boolean(pcmWorkletNode) && !disposed;
    },
    get disposed() {
      return disposed;
    },
    measureRms,
    getInfo,
    dispose,
  };
}
