# Research: v2 Audio Preprocessing

## Architecture

**Decision:** Monolithic single AudioWorklet (`preprocess-processor`).

**Rationale:** User requested all stages (RNNoise, Silero VAD, EQ) in one worklet.

**Alternatives considered:** Main-thread VAD mask + BiquadFilterNodes — simpler but rejected.

## RNNoise

**Decision:** Jitsi ring buffer (LCM 128×480); `createRNNWasmModuleSync()` in constructor.

**Rationale:** Worklet constructors cannot await; async WASM fails at init.

## Silero VAD

**Decision:** Silero v5 model (`silero_vad_v5.onnx`), 512 samples @ 16 kHz per frame; inference on main thread via `silero-vad-main.ts` (`input` / `state` / `sr` → `output` / `stateN`); worklet sends `vad-frame` / receives `vad-result` over MessagePort.

**Rationale:** ONNX Runtime cannot run inside AudioWorklet (no dynamic import, bundle size). V5 uses 32 ms frames (vs 96 ms legacy) for lower VAD latency. Main-thread inference with hysteresis gating; worklet applies a smoothed `GateEnvelope` (~8 ms attack, ~40 ms release) instead of a hard 0/1 gate.

## Echo cancellation

**Decision:** Browser WebRTC AEC via `getUserMedia` (`echoCancellation: true`, `noiseSuppression: false`, `autoGainControl: false`).

**Rationale:** RNNoise does not cancel speaker echo. WASM WebRTC APM would bloat the worklet. Chrome uses the playback graph as echo reference when output is connected to `destination` before mic capture. Headphones recommended for cleanest monitor.

## EQ

**Decision:** In-worklet biquad chain — HP 80 Hz, LP 3400 Hz, peaking +3 dB @ 2 kHz.

**Rationale:** No need for native BiquadFilterNodes when all DSP is in worklet.

## Bundling

**Decision:** Separate `vite.worklet.config.ts` → IIFE `static/preprocess.processor.js`.

**Rationale:** `addModule()` cannot resolve npm imports at runtime.
