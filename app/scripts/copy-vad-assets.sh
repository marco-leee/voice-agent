#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VAD_DIST="$ROOT/node_modules/@ricky0123/vad-web/dist"
ORT_DIST="$ROOT/node_modules/onnxruntime-web/dist"

mkdir -p "$ROOT/static/vad" "$ROOT/static/ort"

cp "$VAD_DIST/silero_vad_v5.onnx" "$ROOT/static/vad/"

# ORT wasm backend (main-thread Silero VAD)
for f in ort.wasm.min.mjs ort-wasm-simd-threaded.wasm ort-wasm-simd-threaded.mjs; do
  cp "$ORT_DIST/$f" "$ROOT/static/ort/"
done

echo "Copied VAD model and ORT wasm assets to static/vad and static/ort"
