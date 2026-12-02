// Runs on the browser's audio thread: collects the microphone's raw samples into frames of `frameMs` and posts each
// frame to the page (ui/handsfree.js). It writes nothing to its output, so nothing is heard.
class PcmCapture extends AudioWorkletProcessor {
    constructor(options) {
        super();
        const frameMs = (options.processorOptions && options.processorOptions.frameMs) || 20;
        this.size = Math.round(sampleRate * frameMs / 1000);
        this.frame = new Float32Array(this.size);
        this.filled = 0;
    }

    process(inputs) {
        const channel = inputs[0] && inputs[0][0];
        if (channel) {
            let i = 0;
            while (i < channel.length) {
                const n = Math.min(channel.length - i, this.size - this.filled);
                this.frame.set(channel.subarray(i, i + n), this.filled);
                this.filled += n;
                i += n;
                if (this.filled === this.size) {
                    this.port.postMessage(this.frame);
                    this.frame = new Float32Array(this.size);
                    this.filled = 0;
                }
            }
        }
        return true;
    }
}

registerProcessor('pcm-capture', PcmCapture);
