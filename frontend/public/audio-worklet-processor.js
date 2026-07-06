/**
 * PCM Audio Worklet Processor
 *
 * Runs in a dedicated audio thread for guaranteed timing.
 * Converts Float32 audio samples to Int16 PCM and posts to main thread.
 *
 * This replaces the deprecated ScriptProcessorNode which runs on the main
 * thread and can cause audio glitches during UI updates.
 */

class PCMWorkletProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._isRecording = false;

    // Handle messages from main thread
    this.port.onmessage = (event) => {
      if (event.data.type === 'start') {
        this._isRecording = true;
      } else if (event.data.type === 'stop') {
        this._isRecording = false;
      }
    };
  }

  /**
   * Process audio frames - called by the audio system ~375 times/second
   * for 128-sample frames at 48kHz
   */
  process(inputs, outputs, parameters) {
    const input = inputs[0];

    // Only process if recording and we have input
    if (!this._isRecording || !input || !input[0]) {
      return true; // Keep processor alive
    }

    const channelData = input[0]; // Mono channel

    // Convert Float32 [-1, 1] to Int16 PCM
    const pcm16 = new Int16Array(channelData.length);
    for (let i = 0; i < channelData.length; i++) {
      // Clamp and convert
      const sample = Math.max(-1, Math.min(1, channelData[i]));
      pcm16[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }

    // Post PCM data to main thread (transferable for efficiency)
    this.port.postMessage({
      type: 'pcm',
      data: pcm16.buffer
    }, [pcm16.buffer]);

    return true; // Keep processor alive
  }
}

// Register the processor
registerProcessor('pcm-worklet-processor', PCMWorkletProcessor);
