import {
  BACKEND_ALLOWED_SAMPLE_RATES,
  SLIDING_WINDOW_SEC,
  TARGET_ANALYSIS_SAMPLE_RATE,
} from "../shared/config.js";

function gcd(a, b) {
  let x = Math.abs(Math.round(a));
  let y = Math.abs(Math.round(b));
  while (y !== 0) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

/**
 * Compute exact rational block alignment between sourceSampleRate and targetSampleRate
 * so chunk boundaries match integer sample counts in both domains without rounding drift.
 */
export function computeResampleAlignment(
  sourceSampleRate,
  targetSampleRate = TARGET_ANALYSIS_SAMPLE_RATE
) {
  if (!Number.isFinite(sourceSampleRate) || sourceSampleRate <= 0) {
    throw new RangeError(
      `sourceSampleRate must be positive, got ${sourceSampleRate}.`
    );
  }
  if (!Number.isFinite(targetSampleRate) || targetSampleRate <= 0) {
    throw new RangeError(
      `targetSampleRate must be positive, got ${targetSampleRate}.`
    );
  }

  const srcRate = Math.round(sourceSampleRate);
  const dstRate = Math.round(targetSampleRate);
  const divisor = gcd(srcRate, dstRate);
  const stepSrc = srcRate / divisor;
  const stepDst = dstRate / divisor;
  const maxQuantum = Math.max(1, Math.round(srcRate * 0.05));

  if (stepSrc <= maxQuantum) {
    return { stepSrc, stepDst, exact: true };
  }
  return { stepSrc: 1, stepDst: 1, exact: false };
}

/**
 * Fixed-duration circular buffer for mono Float32 PCM samples with monotonic
 * write/acknowledge tracking so delta streaming neither drops nor duplicates audio.
 */
export class PcmRingBuffer {
  constructor(sampleRate, windowDurationSec = SLIDING_WINDOW_SEC) {
    if (!Number.isFinite(sampleRate) || sampleRate <= 0) {
      throw new RangeError(
        `sampleRate must be a positive number, got ${sampleRate}.`
      );
    }
    if (!Number.isFinite(windowDurationSec) || windowDurationSec <= 0) {
      throw new RangeError(
        `windowDurationSec must be a positive number, got ${windowDurationSec}.`
      );
    }

    this.sampleRate = Math.round(sampleRate);
    this.windowDurationSec = windowDurationSec;
    this.capacity = Math.max(
      1,
      Math.round(this.sampleRate * this.windowDurationSec)
    );
    this._buffer = new Float32Array(this.capacity);
    this._writePos = 0;
    this._size = 0;
    this._totalWritten = 0;
    this._ackedTotal = 0;
  }

  get size() {
    return this._size;
  }

  get totalWritten() {
    return this._totalWritten;
  }

  get pendingCount() {
    return this._totalWritten - this._ackedTotal;
  }

  get durationSec() {
    return Number((this._size / this.sampleRate).toFixed(3));
  }

  get pendingDurationSec() {
    return Number((this.pendingCount / this.sampleRate).toFixed(3));
  }

  push(samples) {
    if (!samples || typeof samples.length !== "number") {
      throw new TypeError("samples must be a Float32Array or array-like.");
    }
    const chunk =
      samples instanceof Float32Array ? samples : new Float32Array(samples);
    const n = chunk.length;
    if (n === 0) {
      return;
    }

    this._totalWritten += n;

    if (n >= this.capacity) {
      this._buffer.set(chunk.subarray(n - this.capacity), 0);
      this._writePos = 0;
      this._size = this.capacity;
      return;
    }

    const firstPart = Math.min(n, this.capacity - this._writePos);
    this._buffer.set(chunk.subarray(0, firstPart), this._writePos);
    const remaining = n - firstPart;
    if (remaining > 0) {
      this._buffer.set(chunk.subarray(firstPart), 0);
    }

    this._writePos = (this._writePos + n) % this.capacity;
    this._size = Math.min(this.capacity, this._size + n);
  }

  getLatest(count) {
    const requested = Number.isFinite(count) ? Math.floor(count) : 0;
    const k = Math.max(0, Math.min(requested, this._size));
    if (k === 0) {
      return new Float32Array(0);
    }

    const start = (this._writePos - k + this.capacity) % this.capacity;
    const out = new Float32Array(k);
    const firstPart = Math.min(k, this.capacity - start);
    out.set(this._buffer.subarray(start, start + firstPart), 0);
    const remaining = k - firstPart;
    if (remaining > 0) {
      out.set(this._buffer.subarray(0, remaining), firstPart);
    }
    return out;
  }

  getWindow() {
    return this.getLatest(this._size);
  }

  _readRange(startTotal, endTotal) {
    const oldestTotal = this._totalWritten - this._size;
    const clampedStart = Math.max(oldestTotal, startTotal);
    const clampedEnd = Math.min(this._totalWritten, endTotal);
    const count = clampedEnd - clampedStart;
    if (count <= 0) {
      return new Float32Array(0);
    }

    const ageFromEnd = this._totalWritten - clampedStart;
    const startPos =
      (((this._writePos - ageFromEnd) % this.capacity) + this.capacity) %
      this.capacity;
    const out = new Float32Array(count);
    const firstPart = Math.min(count, this.capacity - startPos);
    out.set(this._buffer.subarray(startPos, startPos + firstPart), 0);
    const remaining = count - firstPart;
    if (remaining > 0) {
      out.set(this._buffer.subarray(0, remaining), firstPart);
    }
    return out;
  }

  extractPending({
    forceFullWindow = false,
    minDurationSec = 0.5,
    contextPadSec = 0,
    alignQuantum = 1,
  } = {}) {
    const pending = this._totalWritten - this._ackedTotal;
    const minSamples = Math.max(
      1,
      Math.round(this.sampleRate * minDurationSec)
    );
    const quantum =
      Number.isInteger(alignQuantum) && alignQuantum > 1 ? alignQuantum : 1;
    let padSamples = 0;
    if (Number.isFinite(contextPadSec) && contextPadSec > 0) {
      const rawPad = Math.max(1, Math.round(this.sampleRate * contextPadSec));
      padSamples =
        quantum > 1 ? Math.ceil(rawPad / quantum) * quantum : rawPad;
    }

    const oldestTotal = this._totalWritten - this._size;
    const overflowed = pending > this.capacity;
    const useFullWindow = Boolean(forceFullWindow) || overflowed;

    if (useFullWindow) {
      const endIdx = this._totalWritten - padSamples;
      const availableCore = endIdx - oldestTotal;
      const coreLen =
        quantum > 1
          ? Math.floor(availableCore / quantum) * quantum
          : availableCore;
      if (coreLen < minSamples) {
        return null;
      }
      const startIdx = endIdx - coreLen;
      return {
        samples: this._readRange(startIdx, endIdx + padSamples),
        targetAck: endIdx,
        isFullWindow: true,
        overflowed,
        leftPadSamples: 0,
        rightPadSamples: padSamples,
        coreSamplesCount: coreLen,
      };
    }

    const availableCore = pending - padSamples;
    const coreLen =
      quantum > 1
        ? Math.floor(availableCore / quantum) * quantum
        : availableCore;
    if (coreLen < minSamples) {
      return null;
    }

    const startIdx = this._ackedTotal;
    const endIdx = startIdx + coreLen;
    const availableHistory = Math.max(0, startIdx - oldestTotal);
    const rawLeftPad = Math.min(padSamples, availableHistory);
    const leftPad =
      quantum > 1 ? Math.floor(rawLeftPad / quantum) * quantum : rawLeftPad;

    return {
      samples: this._readRange(startIdx - leftPad, endIdx + padSamples),
      targetAck: endIdx,
      isFullWindow: false,
      overflowed: false,
      leftPadSamples: leftPad,
      rightPadSamples: padSamples,
      coreSamplesCount: coreLen,
    };
  }

  acknowledge(targetAck) {
    if (!Number.isFinite(targetAck)) {
      return;
    }
    this._ackedTotal = Math.min(
      this._totalWritten,
      Math.max(this._ackedTotal, Math.floor(targetAck))
    );
  }

  clear() {
    this._buffer.fill(0);
    this._writePos = 0;
    this._size = 0;
    this._totalWritten = 0;
    this._ackedTotal = 0;
  }
}

/**
 * Downsample mono Float32 PCM using Chromium's native OfflineAudioContext
 * anti-aliasing resampler so 48/96 kHz captures shrink and match backend STFT bins.
 */
export async function resampleMonoPcm(
  samples,
  sourceSampleRate,
  targetSampleRate = TARGET_ANALYSIS_SAMPLE_RATE,
  { trimStartSamples = 0, trimEndSamples = 0 } = {}
) {
  if (!samples || samples.length === 0) {
    throw new RangeError("samples must not be empty.");
  }
  if (!Number.isFinite(sourceSampleRate) || sourceSampleRate <= 0) {
    throw new RangeError(
      `sourceSampleRate must be positive, got ${sourceSampleRate}.`
    );
  }
  if (!Number.isFinite(targetSampleRate) || targetSampleRate <= 0) {
    throw new RangeError(
      `targetSampleRate must be positive, got ${targetSampleRate}.`
    );
  }

  const srcRate = Math.round(sourceSampleRate);
  const dstRate = Math.round(targetSampleRate);
  const floatSamples =
    samples instanceof Float32Array ? samples : new Float32Array(samples);
  const totalSrc = floatSamples.length;
  const trimStart = Math.max(0, Math.min(totalSrc, Math.round(trimStartSamples)));
  const trimEnd = Math.max(
    0,
    Math.min(totalSrc - trimStart, Math.round(trimEndSamples))
  );

  if (srcRate <= dstRate && BACKEND_ALLOWED_SAMPLE_RATES.includes(srcRate)) {
    const trimmed =
      trimStart > 0 || trimEnd > 0
        ? new Float32Array(floatSamples.subarray(trimStart, totalSrc - trimEnd))
        : floatSamples;
    return {
      samples: trimmed,
      sampleRate: srcRate,
    };
  }

  const targetLength = Math.max(
    1,
    Math.round((totalSrc * dstRate) / srcRate)
  );
  const offlineCtx = new OfflineAudioContext(1, targetLength, dstRate);
  const inputBuffer = offlineCtx.createBuffer(1, totalSrc, srcRate);
  inputBuffer.getChannelData(0).set(floatSamples);

  const source = offlineCtx.createBufferSource();
  source.buffer = inputBuffer;
  source.connect(offlineCtx.destination);
  source.start(0);

  const rendered = await offlineCtx.startRendering();
  const renderedData = rendered.getChannelData(0);
  const trimStartDst = Math.round((trimStart * dstRate) / srcRate);
  const trimEndDst = Math.round((trimEnd * dstRate) / srcRate);
  const endDst = Math.max(trimStartDst + 1, renderedData.length - trimEndDst);

  return {
    samples: new Float32Array(renderedData.subarray(trimStartDst, endDst)),
    sampleRate: dstRate,
  };
}

function writeAscii(view, offset, text) {
  for (let i = 0; i < text.length; i += 1) {
    view.setUint8(offset + i, text.charCodeAt(i));
  }
}

/**
 * Encode mono Float32 samples into a standard 44-byte RIFF/WAVE 16-bit PCM payload.
 */
export function encodeWavPcm16(samples, sampleRate) {
  if (!samples || samples.length === 0) {
    throw new RangeError("samples must not be empty.");
  }
  if (!Number.isInteger(sampleRate) || sampleRate <= 0) {
    throw new RangeError(
      `sampleRate must be a positive integer, got ${sampleRate}.`
    );
  }

  const numChannels = 1;
  const bitsPerSample = 16;
  const bytesPerSample = bitsPerSample / 8;
  const blockAlign = numChannels * bytesPerSample;
  const byteRate = sampleRate * blockAlign;
  const dataByteLength = samples.length * bytesPerSample;
  const buffer = new ArrayBuffer(44 + dataByteLength);
  const view = new DataView(buffer);

  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataByteLength, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true); // PCM format subchunk size
  view.setUint16(20, 1, true); // AudioFormat = 1 (uncompressed PCM)
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, byteRate, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, bitsPerSample, true);
  writeAscii(view, 36, "data");
  view.setUint32(40, dataByteLength, true);

  for (let i = 0; i < samples.length; i += 1) {
    const raw = samples[i];
    const clamped = Number.isFinite(raw) ? Math.max(-1, Math.min(1, raw)) : 0;
    const scaled =
      clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
    const pcm16 = Math.max(-32768, Math.min(32767, scaled));
    view.setInt16(44 + i * 2, pcm16, true);
  }

  return new Uint8Array(buffer);
}
