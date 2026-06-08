# Feature: v2 Audio Preprocessing

## Overview

Process `test.m4a` on `/v2` through a monolithic AudioWorklet: RNNoise denoising, Silero VAD speech gating, and human voice-band EQ. Main thread decodes and plays only.

## Requirements

1. RNNoise WASM runs inside `preprocess-processor` AudioWorklet.
2. Silero VAD (v5 model, main-thread inference) gates non-speech in the worklet.
3. Voice-band EQ (HP 80 Hz, LP 3400 Hz, peaking +3 dB @ 2 kHz) runs inside the worklet.
4. Playback graph: `BufferSource → worklet → destination`.
5. Worklet posts `{ type: 'ready' }` when Silero session is initialized.

## Out of scope

Live mic, conversation agent integration, main-thread VAD mask.
