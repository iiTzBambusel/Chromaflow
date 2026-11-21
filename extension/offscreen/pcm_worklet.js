const DEFAULT_CHUNK_SIZE = 4096;
const DEFAULT_RENDER_QUANTUM = 128;

class ChromaflowPcmProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const rawChunkSize = options?.processorOptions?.chunkSize;
    this._chunkSize =
      Number.isInteger(rawChunkSize) && rawChunkSize > 0
        ? rawChunkSize
        : DEFAULT_CHUNK_SIZE;
    this._buffer = new Float32Array(this._chunkSize);
    this._offset = 0;
    this._stopped = false;

    this.port.onmessage = (event) => {
      if (event.data?.type === "stop") {
        this._stopped = true;
      }
    };
  }

  process(inputs, outputs) {
    if (this._stopped) {
      return false;
    }

    const input = inputs[0];
    const channelCount = input ? input.length : 0;
    const hasInput = channelCount > 0 && input[0] && input[0].length > 0;
    const frameCount = hasInput
      ? input[0].length
      : outputs[0]?.[0]?.length || DEFAULT_RENDER_QUANTUM;

    for (let i = 0; i < frameCount; i += 1) {
      let sample = 0;
      if (hasInput) {
        if (channelCount === 1) {
          sample = input[0][i];
        } else {
          let sum = 0;
          for (let ch = 0; ch < channelCount; ch += 1) {
            sum += input[ch]?.[i] ?? 0;
          }
          sample = sum / channelCount;
        }
      }

      this._buffer[this._offset] = sample;
      this._offset += 1;

      if (this._offset >= this._chunkSize) {
        const out = this._buffer;
        this._buffer = new Float32Array(this._chunkSize);
        this._offset = 0;
        // Transfer ownership to avoid copying on every chunk.
        this.port.postMessage(out, [out.buffer]);
      }
    }

    return true;
  }
}

registerProcessor("chromaflow-pcm-processor", ChromaflowPcmProcessor);
