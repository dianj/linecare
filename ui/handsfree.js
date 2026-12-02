// Hands-free voice turns (review T18.C3): the browser hears when the customer starts and stops speaking, so there is
// no button to hold or click, and it stops the agent's voice as soon as the customer talks over it (barge-in).
//
// Three parts, each usable alone:
//   TurnDetector  - decides speech start / end from a stream of loudness values (pure logic, unit-tested in a page)
//   encodeWav     - 16-bit mono PCM WAV, the format the server's Whisper reads without a codec guess
//   HandsFree     - microphone -> AudioWorklet (raw samples) -> TurnDetector; keeps a short pre-roll, so the first
//                   syllable said before the detector was sure is still in the recording
//
// Echo: the browser's echo cancellation is asked for, but it does not always remove the page's own audio from the
// microphone (it depends on the browser and the device). While the agent is speaking, the detector therefore needs a
// louder and longer sound before it calls it speech. Headphones avoid the problem entirely.

export const DEFAULTS = {
    frameMs: 20,             // one loudness value per 20 ms
    startMs: 160,            // this long above the threshold = speech started
    endSilenceMs: 900,       // this long below it = the customer finished the turn
    minSpeechMs: 400,        // shorter = a cough or a click: dropped, not sent
    maxSpeechMs: 30000,      // a turn is cut here (the server refuses more than 60 s)
    factor: 3.0,             // threshold = noise floor x factor
    minLevel: 0.012,         // the threshold never goes below this (RMS of samples in -1..1)
    keepFactor: 0.6,         // during speech the threshold drops to this share of it (hysteresis: no chopping)
    playingFactor: 2.5,      // while the agent speaks the threshold is this many times higher ...
    playingStartMs: 300,     // ... and speech has to last this long before it interrupts
    floorAdapt: 0.05,        // how fast the noise floor follows the room (per frame, outside speech)
    calibrateMs: 300,        // at the start the detector only listens: the room's level becomes the floor
    preRollMs: 300,          // audio kept from before the start was detected
};

export class TurnDetector {
    constructor(options = {}) {
        this.o = {...DEFAULTS, ...options};
        this.floor = this.o.minLevel / this.o.factor;
        this.speaking = false;
        this.aboveMs = 0;
        this.belowMs = 0;
        this.speechMs = 0;
        this.heardMs = 0;
    }

    threshold(playing) {
        const base = Math.max(this.o.minLevel, this.floor * this.o.factor);
        return playing ? base * this.o.playingFactor : base;
    }

    // One loudness value per frame. Returns 'start', 'end', 'drop' (too short to be a turn) or null.
    feed(level, playing = false) {
        const ms = this.o.frameMs;
        if (this.heardMs < this.o.calibrateMs) {
            this.heardMs += ms;
            const n = this.heardMs / ms;
            this.floor = n === 1 ? level : this.floor + (level - this.floor) / n;     // running mean
            return null;
        }
        if (!this.speaking) {
            if (level > this.threshold(playing)) {
                this.aboveMs += ms;
                if (this.aboveMs >= (playing ? this.o.playingStartMs : this.o.startMs)) {
                    this.speaking = true;
                    this.speechMs = this.aboveMs;
                    this.belowMs = 0;
                    return 'start';
                }
            } else {
                this.aboveMs = 0;
                // Only quiet frames teach the floor, so the customer's own voice never raises it.
                this.floor += (level - this.floor) * this.o.floorAdapt;
            }
            return null;
        }
        this.speechMs += ms;
        if (level > this.threshold(false) * this.o.keepFactor) this.belowMs = 0;
        else this.belowMs += ms;
        if (this.belowMs >= this.o.endSilenceMs || this.speechMs >= this.o.maxSpeechMs) {
            const spoken = this.speechMs - this.belowMs;
            this.speaking = false;
            this.aboveMs = 0;
            return spoken >= this.o.minSpeechMs ? 'end' : 'drop';
        }
        return null;
    }
}

export function rms(samples) {
    let sum = 0;
    for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
    return Math.sqrt(sum / (samples.length || 1));
}

export function encodeWav(samples, sampleRate) {
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const text = (offset, s) => { for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i)); };
    text(0, 'RIFF');
    view.setUint32(4, 36 + samples.length * 2, true);
    text(8, 'WAVE');
    text(12, 'fmt ');
    view.setUint32(16, 16, true);            // PCM header size
    view.setUint16(20, 1, true);             // PCM
    view.setUint16(22, 1, true);             // mono
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    text(36, 'data');
    view.setUint32(40, samples.length * 2, true);
    for (let i = 0; i < samples.length; i++) {
        const s = Math.max(-1, Math.min(1, samples[i]));
        view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return new Blob([buffer], {type: 'audio/wav'});
}

// The microphone, listened to all the time while hands-free mode is on.
//   onStart()        the customer started speaking (stop the agent's voice here)
//   onTurn(wavBlob)  the customer finished a turn
//   onDrop()         it was too short to be a turn
//   isPlaying()      whether the agent's voice is playing now (stricter detection)
//   onLevel(l, t)    optional, every frame (for a level meter)
export class HandsFree {
    constructor(callbacks, options = {}) {
        this.cb = callbacks;
        this.o = {...DEFAULTS, ...options};
    }

    async start() {
        this.stream = await navigator.mediaDevices.getUserMedia({
            audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1},
        });
        // 16 kHz is what Whisper works at; the browser resamples the microphone for us.
        this.ctx = new AudioContext({sampleRate: 16000});
        await this.ctx.audioWorklet.addModule('/ui/pcm-capture.worklet.js');
        this.source = this.ctx.createMediaStreamSource(this.stream);
        this.node = new AudioWorkletNode(this.ctx, 'pcm-capture', {processorOptions: {frameMs: this.o.frameMs}});
        this.detector = new TurnDetector(this.o);
        this.preRoll = [];          // the last preRollMs of frames, while nobody speaks
        this.turn = null;           // frames of the turn being spoken
        this.node.port.onmessage = (event) => this.frame(event.data);
        this.source.connect(this.node);
        // The node must reach the output to be pulled; it writes silence there.
        this.node.connect(this.ctx.destination);
        if (this.ctx.state === 'suspended') await this.ctx.resume();
    }

    frame(samples) {
        const playing = Boolean(this.cb.isPlaying && this.cb.isPlaying());
        const level = rms(samples);
        if (this.cb.onLevel) this.cb.onLevel(level, this.detector.threshold(playing));
        if (this.turn) this.turn.push(samples);
        else {
            this.preRoll.push(samples);
            if (this.preRoll.length * this.o.frameMs > this.o.preRollMs) this.preRoll.shift();
        }
        const event = this.detector.feed(level, playing);
        if (event === 'start') {
            this.turn = this.preRoll;
            this.preRoll = [];
            this.cb.onStart();
        } else if (event === 'end' || event === 'drop') {
            const frames = this.turn || [];
            this.turn = null;
            if (event === 'drop') { this.cb.onDrop && this.cb.onDrop(); return; }
            const all = new Float32Array(frames.reduce((n, f) => n + f.length, 0));
            let offset = 0;
            for (const f of frames) { all.set(f, offset); offset += f.length; }
            this.cb.onTurn(encodeWav(all, this.ctx.sampleRate));
        }
    }

    get speaking() {
        return Boolean(this.turn);
    }

    async stop() {
        if (this.node) this.node.port.onmessage = null;
        if (this.source) this.source.disconnect();
        if (this.node) this.node.disconnect();
        if (this.stream) this.stream.getTracks().forEach((track) => track.stop());   // the browser's mic light goes off
        if (this.ctx) await this.ctx.close();
        this.stream = this.ctx = this.node = this.source = this.turn = null;
    }
}
