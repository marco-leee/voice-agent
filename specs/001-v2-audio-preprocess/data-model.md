# Data Model: v2 Audio Preprocessing

## PreprocessConfig

Optional `processorOptions` passed to `AudioWorkletNode`.

| Field | Type | Default |
|-------|------|---------|
| positiveSpeechThreshold | number | 0.5 |
| negativeSpeechThreshold | number | 0.35 |
| hpHz | number | 80 |
| lpHz | number | 3400 |
| peakHz | number | 2000 |
| peakGainDb | number | 3 |

## PreprocessWorkletState (internal)

- RNNoise ring buffer indices
- VAD resample buffer @ 16 kHz
- Silero v5 state tensor `[2, 1, 128]`
- `vadReady`, `isSpeech`, `lastProbability`
- Biquad filter delay lines

## Port events

- `ready` — VAD session loaded
- `error` — init or inference failure
- `speech` — hysteresis threshold crossing
