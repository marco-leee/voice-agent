"""Multi-participant room audio recorder for Pipecat pipelines."""

import time
from collections.abc import Awaitable, Callable
from datetime import datetime

from pydantic import BaseModel, Field

from pipecat.audio.utils import create_stream_resampler, mix_audio
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    OutputAudioRawFrame,
    StartFrame,
    UserAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from services.recording_storage import (
    ParticipantTrack,
    RecordingArtifact,
    RecordingSession,
)

AGENT_TRACK_FILENAME = "agent.wav"
CONVERSATION_FILENAME = "conversation.wav"
PARTICIPANTS_DIR = "participants"


class RoomAudioRecorderSettings(BaseModel):
    agent_id: str = "agent"
    sample_rate: int | None = None


class RoomAudioRecorder(FrameProcessor):
    def __init__(
        self,
        *,
        room_name: str,
        settings: RoomAudioRecorderSettings | None = None,
        on_session_finalized: Callable[[RecordingSession], Awaitable[None]] | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._room_name = room_name
        self._settings = settings or RoomAudioRecorderSettings()
        self._on_session_finalized = on_session_finalized

        self._sample_rate = 0
        self._session_id: str | None = None
        self._session_start: float | None = None
        self._recording = False
        self._buffers: dict[str, bytearray] = {}
        self._agent_keys: set[str] = set()

        self._input_resampler = create_stream_resampler()
        self._output_resampler = create_stream_resampler()

    @property
    def agent_id(self) -> str:
        return self._settings.agent_id

    def set_agent_id(self, agent_id: str) -> None:
        old_id = self._settings.agent_id
        if old_id != agent_id and old_id in self._buffers:
            self._buffers[agent_id] = self._buffers.pop(old_id)
        self._settings.agent_id = agent_id
        self._agent_keys.discard(old_id)
        self._agent_keys.add(agent_id)

    async def start_recording(self) -> str:
        self._session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._session_start = time.monotonic()
        self._recording = True
        self._buffers = {}
        self._agent_keys = {self._settings.agent_id}
        return self._session_id

    async def stop_recording(self) -> RecordingSession:
        if not self._session_id:
            raise RuntimeError("Recording has not been started")

        tracks = self._build_tracks()
        artifacts = self._build_artifacts(tracks)
        session = RecordingSession(
            session_id=self._session_id,
            room_name=self._room_name,
            sample_rate=self._sample_rate,
            tracks=tracks,
            artifacts=artifacts,
        )

        self._recording = False
        self._session_id = None
        self._session_start = None
        self._buffers = {}
        self._agent_keys = set()

        if self._on_session_finalized:
            await self._on_session_finalized(session)

        return session

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, StartFrame):
            self._update_sample_rate(frame)

        if self._recording:
            await self._process_recording(frame)

        if isinstance(frame, (CancelFrame, EndFrame)) and self._recording:
            await self.stop_recording()

        await self.push_frame(frame, direction)

    def _update_sample_rate(self, frame: StartFrame) -> None:
        self._sample_rate = self._settings.sample_rate or frame.audio_out_sample_rate

    async def _process_recording(self, frame: Frame) -> None:
        if isinstance(frame, UserAudioRawFrame):
            participant_id = frame.user_id or "unknown"
            audio = await self._resample_input_audio(frame)
            if audio:
                self._append_audio_at_timeline(participant_id, audio, is_agent=False)
        elif isinstance(frame, InputAudioRawFrame) and not isinstance(frame, UserAudioRawFrame):
            audio = await self._resample_input_audio(frame)
            if audio:
                self._append_audio_at_timeline("unknown", audio, is_agent=False)
        elif isinstance(frame, OutputAudioRawFrame):
            audio = await self._resample_output_audio(frame)
            if audio:
                self._append_audio_at_timeline(self._settings.agent_id, audio, is_agent=True)

    def _append_audio_at_timeline(self, participant_id: str, audio: bytes, *, is_agent: bool) -> None:
        if self._session_start is None or self._sample_rate == 0:
            return

        now = time.monotonic()
        target_bytes = int((now - self._session_start) * self._sample_rate * 2)
        target_bytes -= target_bytes % 2

        buffer = self._buffers.setdefault(participant_id, bytearray())
        if len(buffer) < target_bytes:
            buffer.extend(b"\x00" * (target_bytes - len(buffer)))
        buffer.extend(audio)

        if is_agent:
            self._agent_keys.add(participant_id)

    def _align_buffers(self) -> dict[str, bytes]:
        if not self._buffers:
            return {}

        target_len = max(len(buffer) for buffer in self._buffers.values())
        aligned: dict[str, bytes] = {}
        for participant_id, buffer in self._buffers.items():
            if len(buffer) < target_len:
                buffer.extend(b"\x00" * (target_len - len(buffer)))
            aligned[participant_id] = bytes(buffer)
        return aligned

    def _build_tracks(self) -> list[ParticipantTrack]:
        aligned = self._align_buffers()
        return [
            ParticipantTrack(
                participant_id=participant_id,
                audio=audio,
                is_agent=participant_id in self._agent_keys,
            )
            for participant_id, audio in aligned.items()
            if len(audio) > 0
        ]

    def _build_artifacts(self, tracks: list[ParticipantTrack]) -> list[RecordingArtifact]:
        if not tracks or self._sample_rate == 0:
            return []

        artifacts: list[RecordingArtifact] = []
        mixed = tracks[0].audio
        for track in tracks[1:]:
            mixed = mix_audio(mixed, track.audio)

        artifacts.append(
            RecordingArtifact(
                relative_path=CONVERSATION_FILENAME,
                audio=mixed,
                sample_rate=self._sample_rate,
            )
        )

        for track in tracks:
            if track.is_agent:
                relative_path = f"{PARTICIPANTS_DIR}/{AGENT_TRACK_FILENAME}"
            else:
                relative_path = f"{PARTICIPANTS_DIR}/{track.participant_id}.wav"

            artifacts.append(
                RecordingArtifact(
                    relative_path=relative_path,
                    audio=track.audio,
                    sample_rate=self._sample_rate,
                )
            )

        return artifacts

    async def _resample_input_audio(self, frame: InputAudioRawFrame) -> bytes:
        if self._sample_rate == 0:
            return frame.audio
        return await self._input_resampler.resample(
            frame.audio, frame.sample_rate, self._sample_rate
        )

    async def _resample_output_audio(self, frame: OutputAudioRawFrame) -> bytes:
        if self._sample_rate == 0:
            return frame.audio
        return await self._output_resampler.resample(
            frame.audio, frame.sample_rate, self._sample_rate
        )
