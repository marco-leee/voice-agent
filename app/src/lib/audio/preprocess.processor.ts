/// <reference lib="webworker" />

import { createRNNWasmModuleSync } from "@jitsi/rnnoise-wasm";
import {
	BiquadChain,
	BiquadFilter,
	biquadCoeffs,
} from "./biquad.ts";

const RNNOISE_SAMPLE_LENGTH = 480;
const RNNOISE_BUFFER_SIZE = RNNOISE_SAMPLE_LENGTH * 4;
const SHIFT_16_BIT = 32768;
const PROC_QUANTUM = 128;
const VAD_TARGET_RATE = 16000;
const VAD_FRAME_SAMPLES = 512; // Silero v5 @ 16 kHz

type WasmRnnoise = {
	_rnnoise_create: () => number;
	_rnnoise_destroy: (ctx: number) => void;
	_rnnoise_process_frame: (ctx: number, input: number, output: number) => number;
	_malloc: (size: number) => number;
	_free: (ptr: number) => void;
	HEAPF32: Float32Array;
};

function lcm(a: number, b: number): number {
	return (a * b) / gcd(a, b);
}

function gcd(a: number, b: number): number {
	while (b !== 0) {
		const t = b;
		b = a % b;
		a = t;
	}
	return a;
}

class RnnoiseProcessor {
	#wasm: WasmRnnoise;
	#context: number;
	#pcmPtr: number;
	#pcmF32Index: number;
	#destroyed = false;

	constructor(wasm: WasmRnnoise) {
		this.#wasm = wasm;
		this.#pcmPtr = wasm._malloc(RNNOISE_BUFFER_SIZE);
		this.#pcmF32Index = this.#pcmPtr >> 2;
		if (!this.#pcmPtr) throw new Error("rnnoise malloc failed");
		this.#context = wasm._rnnoise_create();
	}

	getSampleLength(): number {
		return RNNOISE_SAMPLE_LENGTH;
	}

	destroy(): void {
		if (this.#destroyed) return;
		this.#wasm._free(this.#pcmPtr);
		this.#wasm._rnnoise_destroy(this.#context);
		this.#destroyed = true;
	}

	processAudioFrame(frame: Float32Array, denoise: boolean): number {
		for (let i = 0; i < RNNOISE_SAMPLE_LENGTH; i++) {
			this.#wasm.HEAPF32[this.#pcmF32Index + i] =
				frame[i]! * SHIFT_16_BIT;
		}
		const vad = this.#wasm._rnnoise_process_frame(
			this.#context,
			this.#pcmPtr,
			this.#pcmPtr,
		);
		if (denoise) {
			for (let i = 0; i < RNNOISE_SAMPLE_LENGTH; i++) {
				frame[i] =
					this.#wasm.HEAPF32[this.#pcmF32Index + i]! / SHIFT_16_BIT;
			}
		}
		return vad;
	}
}

/** One-pole envelope for smooth VAD gate attack/release. */
class GateEnvelope {
	#level = 0;
	#attackCoeff: number;
	#releaseCoeff: number;

	constructor(nativeRate: number, attackMs = 8, releaseMs = 40) {
		this.#attackCoeff = Math.exp(-1 / ((nativeRate * attackMs) / 1000));
		this.#releaseCoeff = Math.exp(-1 / ((nativeRate * releaseMs) / 1000));
	}

	process(open: boolean): number {
		const target = open ? 1 : 0;
		const coeff =
			target > this.#level ? this.#attackCoeff : this.#releaseCoeff;
		this.#level = coeff * this.#level + (1 - coeff) * target;
		return this.#level;
	}
}

/** Buffers native-rate audio and emits 512-sample @ 16 kHz frames for Silero v5. */
class VadResampler {
	#nativePerFrame: number;
	#buf = new Float32Array(0);

	constructor(nativeRate: number) {
		this.#nativePerFrame = Math.ceil(
			VAD_FRAME_SAMPLES * (nativeRate / VAD_TARGET_RATE),
		);
	}

	push(sample: number): Float32Array[] {
		const next = new Float32Array(this.#buf.length + 1);
		next.set(this.#buf, 0);
		next[this.#buf.length] = sample;
		this.#buf = next;

		const out: Float32Array[] = [];
		while (this.#buf.length >= this.#nativePerFrame) {
			const chunk = this.#buf.subarray(0, this.#nativePerFrame);
			this.#buf = this.#buf.subarray(this.#nativePerFrame);

			const frame = new Float32Array(VAD_FRAME_SAMPLES);
			const step = chunk.length / VAD_FRAME_SAMPLES;
			for (let i = 0; i < VAD_FRAME_SAMPLES; i++) {
				const src = i * step;
				const j = Math.floor(src);
				const f = src - j;
				const a = chunk[j] ?? 0;
				const b = chunk[j + 1] ?? a;
				frame[i] = a + f * (b - a);
			}
			out.push(frame);
		}
		return out;
	}
}

type ProcessorOptions = {
	positiveSpeechThreshold?: number;
	negativeSpeechThreshold?: number;
	hpHz?: number;
	lpHz?: number;
	peakHz?: number;
	peakGainDb?: number;
};

type PortMessage =
	| { type: "vad-ready" }
	| { type: "vad-result"; probability: number }
	| { type: "error"; message: string };

class PreprocessProcessor extends AudioWorkletProcessor {
	#denoise: RnnoiseProcessor;
	#circularBuffer: Float32Array;
	#circularBufferLength: number;
	#inputBufferLength = 0;
	#denoisedBufferLength = 0;
	#denoisedBufferIndex = 0;
	#denoiseSampleSize: number;

	#vadResampler: VadResampler;
	#vadReady = false;
	#isSpeech = false;
	#positiveThreshold: number;
	#negativeThreshold: number;
	#gate: GateEnvelope;
	#eq: BiquadChain;

	constructor(options?: AudioWorkletNodeOptions) {
		super();

		const opts = (options?.processorOptions ?? {}) as ProcessorOptions;
		this.#positiveThreshold = opts.positiveSpeechThreshold ?? 0.5;
		this.#negativeThreshold = opts.negativeSpeechThreshold ?? 0.35;

		const wasm = createRNNWasmModuleSync() as WasmRnnoise;
		this.#denoise = new RnnoiseProcessor(wasm);
		this.#denoiseSampleSize = this.#denoise.getSampleLength();
		this.#circularBufferLength = lcm(PROC_QUANTUM, this.#denoiseSampleSize);
		this.#circularBuffer = new Float32Array(this.#circularBufferLength);

		this.#vadResampler = new VadResampler(sampleRate);
		this.#gate = new GateEnvelope(sampleRate);

		const hpHz = opts.hpHz ?? 80;
		const lpHz = opts.lpHz ?? 3400;
		const peakHz = opts.peakHz ?? 2000;
		const peakGainDb = opts.peakGainDb ?? 3;
		this.#eq = new BiquadChain([
			new BiquadFilter(biquadCoeffs("highpass", sampleRate, hpHz)),
			new BiquadFilter(biquadCoeffs("lowpass", sampleRate, lpHz)),
			new BiquadFilter(
				biquadCoeffs("peaking", sampleRate, peakHz, 1, peakGainDb),
			),
		]);

		this.port.onmessage = (e: MessageEvent<PortMessage>) => {
			const data = e.data;
			if (data.type === "vad-ready") {
				this.#vadReady = true;
				this.#isSpeech = false;
				this.port.postMessage({ type: "ready" });
			} else if (data.type === "vad-result") {
				this.#updateHysteresis(data.probability);
			} else if (data.type === "error") {
				this.port.postMessage({ type: "error", message: data.message });
			}
		};
	}

	#updateHysteresis(probability: number): void {
		if (probability >= this.#positiveThreshold) {
			this.#isSpeech = true;
		} else if (probability <= this.#negativeThreshold) {
			this.#isSpeech = false;
		}
		this.port.postMessage({
			type: "speech",
			isSpeech: this.#isSpeech,
			probability,
		});
	}

	#sendVadFrame(frame: Float32Array): void {
		if (!this.#vadReady) return;
		const copy = new Float32Array(frame);
		this.port.postMessage({ type: "vad-frame", frame: copy }, [copy.buffer]);
	}

	process(inputs: Float32Array[][], outputs: Float32Array[][]): boolean {
		const input = inputs[0];
		const output = outputs[0];
		if (!input?.length || !output?.[0]) return true;

		const ch0 = input[0];
		if (!ch0) return true;

		const out = output[0]!;

		const mono = new Float32Array(ch0.length);
		for (let i = 0; i < ch0.length; i++) {
			let sum = ch0[i]!;
			for (let c = 1; c < input.length; c++) {
				sum += input[c]?.[i] ?? 0;
			}
			mono[i] = sum / input.length;
		}

		this.#circularBuffer.set(mono, this.#inputBufferLength);
		this.#inputBufferLength += mono.length;

		for (
			;
			this.#denoisedBufferLength + this.#denoiseSampleSize <=
			this.#inputBufferLength;
			this.#denoisedBufferLength += this.#denoiseSampleSize
		) {
			const frame = this.#circularBuffer.subarray(
				this.#denoisedBufferLength,
				this.#denoisedBufferLength + this.#denoiseSampleSize,
			);
			this.#denoise.processAudioFrame(frame, true);
		}

		let unsent: number;
		if (this.#denoisedBufferIndex > this.#denoisedBufferLength) {
			unsent = this.#circularBufferLength - this.#denoisedBufferIndex;
		} else {
			unsent = this.#denoisedBufferLength - this.#denoisedBufferIndex;
		}

		if (unsent >= out.length) {
			const slice = this.#circularBuffer.subarray(
				this.#denoisedBufferIndex,
				this.#denoisedBufferIndex + out.length,
			);

			for (let i = 0; i < out.length; i++) {
				const denoised = slice[i]!;

				for (const vadFrame of this.#vadResampler.push(denoised)) {
					this.#sendVadFrame(vadFrame);
				}

				const gate = this.#vadReady
					? this.#gate.process(this.#isSpeech)
					: 0;
				out[i] = this.#eq.process(denoised * gate);
			}

			this.#denoisedBufferIndex += out.length;
		}

		if (this.#denoisedBufferIndex === this.#circularBufferLength) {
			this.#denoisedBufferIndex = 0;
		}
		if (this.#inputBufferLength === this.#circularBufferLength) {
			this.#inputBufferLength = 0;
			this.#denoisedBufferLength = 0;
		}

		return true;
	}
}

registerProcessor("preprocess-processor", PreprocessProcessor);
