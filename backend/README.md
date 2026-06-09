## Setup

```bash
uv add "pipecat-ai[livekit,openrouter,kokoro,silero]"
```

Set these in `.env`:

- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `LIVEKIT_ROOM_NAME`
- `TOGETHER_API_KEY`, `OPENROUTER_API_KEY`

## Run

```bash
uv run .
# or with a specific room:
uv run . --room my-room
```

On startup, the agent logs a **user token** you can paste into a LiveKit client to join the same room.

## Recording

When the first participant joins a room, recording starts automatically. When the last participant leaves, the session is saved under:

```
recordings/{room_name}/{session_id}/
  conversation.wav
  participants/
    agent.wav
    {livekit_participant_sid}.wav
```

- `conversation.wav` — all participants mixed on a shared timeline
- `participants/agent.wav` — AI agent voice only
- `participants/{sid}.wav` — one isolated track per human participant

## Testing

1. Go to https://meet.livekit.io/custom?liveKitUrl=wss://personal-igz5bzez.livekit.cloud&token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJuYW1lIjoiVXNlciIsInZpZGVvIjp7InJvb21Kb2luIjp0cnVlLCJyb29tIjoidm9pY2UtYWdlbnQiLCJjYW5QdWJsaXNoIjp0cnVlLCJjYW5TdWJzY3JpYmUiOnRydWUsImNhblB1Ymxpc2hEYXRhIjp0cnVlfSwic3ViIjoiVXNlciIsImlzcyI6IkFQSWNZYlBQV3lLbjJORCIsIm5iZiI6MTc4MDk3MTg4OCwiZXhwIjoxNzgwOTkzNDg4fQ.97PrHKtMop31p5qCzWVDTxXJkeVQ-Vx8wnlWwIilxo0
2. Run the main script
3. should hear the agent init response to the user

## TODO

- [x] Improve the quality of the STT
- [x] Room session recording saved to local filesystem
- [ ] Add persistent context management
- [ ] Add memory manager
- [ ] Add haystack as tool
- [ ] Replace LLM with langgraph deepagent / workflow