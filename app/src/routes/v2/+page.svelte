<script lang="ts">
	import { onMount } from "svelte";
	import { createSileroVadMain } from "$lib/audio/silero-vad-main";

	const workletUrl = "/preprocess.processor.js";

	let status = $state<"loading" | "initializing" | "listening" | "error">(
		"loading",
	);
	let errorMessage = $state<string | null>(null);
	let isSpeech = $state(false);
	let speechProbability = $state(0);

	onMount(() => {
		let ctx: AudioContext | null = null;
		let stream: MediaStream | null = null;
		let source: MediaStreamAudioSourceNode | null = null;

		void (async () => {
			try {
				ctx = new AudioContext({ latencyHint: "interactive" });

				const [vad] = await Promise.all([
					createSileroVadMain(),
					ctx.audioWorklet.addModule(workletUrl, {
						type: "module",
					} as WorkletOptions),
				]);

				const worklet = new AudioWorkletNode(ctx, "preprocess-processor", {
					channelCount: 1,
					processorOptions: {
						positiveSpeechThreshold: 0.3,
						negativeSpeechThreshold: 0.25,
                        
					},
				});

				const ready = new Promise<void>((resolve, reject) => {
					worklet.port.onmessage = (e: MessageEvent) => {
						const data = e.data as {
							type?: string;
							message?: string;
							frame?: Float32Array;
							isSpeech?: boolean;
							probability?: number;
						};

						if (data.type === "vad-frame" && data.frame) {
							void vad.process(data.frame).then(
								(probability) => {
									worklet.port.postMessage({
										type: "vad-result",
										probability,
									});
								},
								(err: unknown) => {
									worklet.port.postMessage({
										type: "error",
										message:
											err instanceof Error
												? err.message
												: String(err),
									});
								},
							);
							return;
						}

						if (data.type === "speech") {
							isSpeech = data.isSpeech ?? false;
							speechProbability = data.probability ?? 0;
							return;
						}

						if (data.type === "ready") resolve();
						else if (data.type === "error") {
							reject(new Error(data.message ?? "Worklet error"));
						}
					};
				});

				worklet.connect(ctx.destination);

				status = "initializing";
				await ctx.resume();

				worklet.port.postMessage({ type: "vad-ready" });
				await ready;

				stream = await navigator.mediaDevices.getUserMedia({
					audio: {
						channelCount: 1,
						echoCancellation: true,
						noiseSuppression: false,
						autoGainControl: false,
					},
				});

				source = ctx.createMediaStreamSource(stream);
				source.connect(worklet);
				status = "listening";
			} catch (e) {
				status = "error";
				errorMessage = e instanceof Error ? e.message : String(e);
				console.error("[v2] mic pipeline failed", e);
			}
		})();

		return () => {
			source?.disconnect();
			stream?.getTracks().forEach((t) => t.stop());
			void ctx?.close();
		};
	});
</script>

<p>Mic: {status}</p>
{#if status === "listening"}
	<p>Speech: {isSpeech ? "yes" : "no"} ({speechProbability.toFixed(2)})</p>
	<p class="hint">
		Headphones give the cleanest monitor. Speaker playback uses browser echo
		cancellation and may still leak a little during speech.
	</p>
{/if}
{#if errorMessage}
	<p role="alert">{errorMessage}</p>
{/if}

<style>
	.hint {
		font-size: 0.875rem;
		opacity: 0.75;
	}
</style>
