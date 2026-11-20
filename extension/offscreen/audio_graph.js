export const DEFAULT_ANALYSER_FFT_SIZE = 2048;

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
 * system output (AudioDestinationNode) while exposing an AnalyserNode tap.
 */
export async function createCaptureAudioGraph(
  mediaStream,
  {
    onTrackEnded = null,
    audioContextOptions = undefined,
    fftSize = DEFAULT_ANALYSER_FFT_SIZE,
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
  } catch (err) {
    stopStreamTracks(mediaStream);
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

  let disposed = false;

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

    for (const track of audioTracks) {
      track.removeEventListener("ended", handleUnexpectedTrackEnd);
    }

    stopStreamTracks(mediaStream);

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
      audioContextState: audioContext.state,
      disposed,
    };
  }

  return {
    audioContext,
    sourceNode,
    analyserNode,
    mediaStream,
    sampleRate: audioContext.sampleRate,
    channelCount,
    get passthroughActive() {
      return !disposed;
    },
    get disposed() {
      return disposed;
    },
    measureRms,
    getInfo,
    dispose,
  };
}
