# Contract: preprocess-processor AudioWorklet

## Registration

- Name: `preprocess-processor`
- URL: `/preprocess.processor.js`

## processorOptions (optional)

| Option | Type | Default |
|--------|------|---------|
| positiveSpeechThreshold | number | 0.5 |
| negativeSpeechThreshold | number | 0.35 |
| hpHz | number | 80 |
| lpHz | number | 3400 |
| peakHz | number | 2000 |
| peakGainDb | number | 3 |

## Port messages (worklet → main)

| type | payload |
|------|---------|
| ready | Main-thread Silero session ready (`vad-ready` received) |
| vad-frame | `{ frame: Float32Array }` — 512 samples @ 16 kHz for main-thread inference (Silero v5) |
| error | `{ message: string }` |
| speech | `{ isSpeech: boolean, probability: number }` — emitted on every `vad-result` |

## Port messages (main → worklet)

| type | payload |
|------|---------|
| vad-ready | Arm VAD gating; worklet replies with `ready` |
| vad-result | `{ probability: number }` — Silero speech probability |

## Behavior

- Input: 1+ channels, downmixed to mono
- Output: mono, denoised → smoothed VAD gate → EQ
- Gate: hysteresis on Silero probability; `GateEnvelope` (~8 ms attack, ~40 ms release) avoids hard chop clicks
- Warmup: silence until `ready`; gate starts closed until first `vad-result` crosses positive threshold
- Echo cancellation: browser WebRTC AEC on `getUserMedia` (page-level, not in worklet); output wired to `destination` before mic capture
