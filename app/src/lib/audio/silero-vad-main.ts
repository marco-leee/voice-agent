import * as ort from "onnxruntime-web/wasm";

const VAD_MODEL_URL = "/vad/silero_vad_v5.onnx";

export type SileroVadMain = {
	process(frame: Float32Array): Promise<number>;
};

function newState(): ort.Tensor {
	return new ort.Tensor("float32", new Float32Array(2 * 128), [2, 1, 128]);
}

export async function createSileroVadMain(): Promise<SileroVadMain> {
	ort.env.wasm.wasmPaths = "/ort/";
	ort.env.wasm.numThreads = 1;

	const res = await fetch(VAD_MODEL_URL);
	if (!res.ok) throw new Error(`VAD model fetch failed (${res.status})`);

	const session = await ort.InferenceSession.create(await res.arrayBuffer());
	let state = newState();
	const sr = new ort.Tensor("int64", BigInt64Array.from([16000n]));

	return {
		async process(frame: Float32Array): Promise<number> {
			const input = new ort.Tensor("float32", frame, [1, frame.length]);
			try {
				const out = await session.run({ input, state, sr });
				state = out.stateN as ort.Tensor;
				return out.output!.data[0] as number;
			} finally {
				input.dispose();
			}
		},
	};
}
