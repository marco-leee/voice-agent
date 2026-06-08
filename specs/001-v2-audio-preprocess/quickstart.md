# Quickstart: v2 Audio Preprocessing

1. `cd app && bun install`
2. `bun run copy:vad-assets`
3. `bun run build:worklet`
4. `bun run dev`
5. Open `http://localhost:5173/v2` (or next available port)
6. Status: `initializing` → `playing` → `done`
7. Hear gated, denoised, EQ-enhanced playback of `test.m4a`

`predev` runs steps 2–3 automatically before `dev`.
