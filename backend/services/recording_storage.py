"""Recording storage models and local filesystem persistence."""

from pathlib import Path
from typing import Protocol
import wave

from pydantic import BaseModel, Field


class ParticipantTrack(BaseModel):
    participant_id: str
    audio: bytes
    is_agent: bool = False


class RecordingArtifact(BaseModel):
    relative_path: str = Field(
        description='e.g. "conversation.wav" or "participants/PA_xxx.wav"'
    )
    audio: bytes
    sample_rate: int = Field(gt=0)
    num_channels: int = Field(default=1, ge=1)


class RecordingSession(BaseModel):
    session_id: str
    room_name: str
    sample_rate: int = Field(gt=0)
    tracks: list[ParticipantTrack]
    artifacts: list[RecordingArtifact] = Field(default_factory=list)


class LocalRecordingStorageSettings(BaseModel):
    base_dir: str = "recordings"


class RecordingStorage(Protocol):
    async def save_session(self, session: RecordingSession) -> list[str]: ...


class LocalRecordingStorage:
    def __init__(self, settings: LocalRecordingStorageSettings | None = None):
        self._settings = settings or LocalRecordingStorageSettings()

    async def save_session(self, session: RecordingSession) -> list[str]:
        session_dir = Path(self._settings.base_dir) / session.room_name / session.session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        saved_paths: list[str] = []
        for artifact in session.artifacts:
            file_path = session_dir / artifact.relative_path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            _write_wav(
                file_path,
                artifact.audio,
                artifact.sample_rate,
                artifact.num_channels,
            )
            saved_paths.append(str(file_path.resolve()))

        return saved_paths


def _write_wav(path: Path, audio: bytes, sample_rate: int, num_channels: int) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(num_channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio)
