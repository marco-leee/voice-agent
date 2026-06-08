/** Biquad IIR filter for AudioWorklet (RBJ audio EQ cookbook). */

export type BiquadType = "highpass" | "lowpass" | "peaking";

export type BiquadCoeffs = {
	b0: number;
	b1: number;
	b2: number;
	a1: number;
	a2: number;
};

export function biquadCoeffs(
	type: BiquadType,
	sampleRate: number,
	frequency: number,
	q = 0.707,
	gainDb = 0,
): BiquadCoeffs {
	const w0 = (2 * Math.PI * frequency) / sampleRate;
	const cos = Math.cos(w0);
	const sin = Math.sin(w0);
	const alpha = sin / (2 * q);

	let b0 = 0;
	let b1 = 0;
	let b2 = 0;
	let a0 = 1;
	let a1 = 0;
	let a2 = 0;

	if (type === "highpass") {
		b0 = (1 + cos) / 2;
		b1 = -(1 + cos);
		b2 = (1 + cos) / 2;
		a0 = 1 + alpha;
		a1 = -2 * cos;
		a2 = 1 - alpha;
	} else if (type === "lowpass") {
		b0 = (1 - cos) / 2;
		b1 = 1 - cos;
		b2 = (1 - cos) / 2;
		a0 = 1 + alpha;
		a1 = -2 * cos;
		a2 = 1 - alpha;
	} else {
		const a = 10 ** (gainDb / 40);
		b0 = 1 + alpha * a;
		b1 = -2 * cos;
		b2 = 1 - alpha * a;
		a0 = 1 + alpha / a;
		a1 = -2 * cos;
		a2 = 1 - alpha / a;
	}

	return {
		b0: b0 / a0,
		b1: b1 / a0,
		b2: b2 / a0,
		a1: a1 / a0,
		a2: a2 / a0,
	};
}

export class BiquadFilter {
	#b0: number;
	#b1: number;
	#b2: number;
	#a1: number;
	#a2: number;
	#x1 = 0;
	#x2 = 0;
	#y1 = 0;
	#y2 = 0;

	constructor(coeffs: BiquadCoeffs) {
		this.#b0 = coeffs.b0;
		this.#b1 = coeffs.b1;
		this.#b2 = coeffs.b2;
		this.#a1 = coeffs.a1;
		this.#a2 = coeffs.a2;
	}

	process(sample: number): number {
		const y =
			this.#b0 * sample +
			this.#b1 * this.#x1 +
			this.#b2 * this.#x2 -
			this.#a1 * this.#y1 -
			this.#a2 * this.#y2;
		this.#x2 = this.#x1;
		this.#x1 = sample;
		this.#y2 = this.#y1;
		this.#y1 = y;
		return y;
	}
}

export class BiquadChain {
	#filters: BiquadFilter[];

	constructor(filters: BiquadFilter[]) {
		this.#filters = filters;
	}

	process(sample: number): number {
		let s = sample;
		for (const f of this.#filters) {
			s = f.process(s);
		}
		return s;
	}
}
