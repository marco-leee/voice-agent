"""Together AI real-time speech-to-text service."""

import asyncio
import base64
import json
import urllib.parse
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from loguru import logger

from pipecat.audio.utils import create_stream_resampler
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InterimTranscriptionFrame,
    StartFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.settings import NOT_GIVEN, STTSettings, _NotGiven, assert_given
from pipecat.services.stt_service import WebsocketSTTService
from pipecat.services.whisper.base_stt import language_to_whisper_language
from pipecat.transcriptions.language import Language
from pipecat.utils.time import time_now_iso8601
from pipecat.utils.tracing.service_decorators import traced_stt

try:
    from websockets.asyncio.client import connect as websocket_connect
    from websockets.protocol import State
except ModuleNotFoundError:
    websocket_connect = None
    State = None

TOGETHER_SAMPLE_RATE = 16000
TOGETHER_DEFAULT_MODEL = "openai/whisper-large-v3"
TOGETHER_DEFAULT_TTFS_P99 = 1.5
STREAMING_MODEL_TTFS_P99 = 15.0
DELTA_FINALIZE_DEBOUNCE_SECS = 0.8


@dataclass
class TogetherAISTTSettings(STTSettings):
    """Settings for TogetherAISTTService."""

    prompt: str | None | _NotGiven = field(default_factory=lambda: NOT_GIVEN)


class TogetherAISTTService(WebsocketSTTService):
    """Together AI real-time speech-to-text service.

    Uses Together's WebSocket Realtime API in transcription-only mode with
    local VAD (Silero) in the pipeline. Audio is sent as 16 kHz PCM.
    """

    Settings = TogetherAISTTSettings
    _settings: Settings

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "wss://api.together.ai/v1/realtime",
        model: str | None = None,
        language: Language | None = Language.EN,
        prompt: str | None = None,
        turn_detection: dict | Literal[False] | None = False,
        should_interrupt: bool = True,
        settings: Settings | None = None,
        ttfs_p99_latency: float | None = TOGETHER_DEFAULT_TTFS_P99,
        keepalive_timeout: float | None = 30.0,
        **kwargs,
    ):
        if websocket_connect is None:
            raise ImportError(
                "websockets is required for TogetherAISTTService. "
                "Install it with: pip install pipecat-ai[openai]"
            )

        default_settings = self.Settings(
            model=TOGETHER_DEFAULT_MODEL,
            language=language or Language.EN,
            prompt=None,
        )

        if model is not None:
            self._warn_init_param_moved_to_settings("model", "model")
            default_settings.model = model
        if language is not None and language != Language.EN:
            self._warn_init_param_moved_to_settings("language", "language")
            default_settings.language = language
        if prompt is not None:
            self._warn_init_param_moved_to_settings("prompt", "prompt")
            default_settings.prompt = prompt

        if settings is not None:
            default_settings.apply_update(settings)

        super().__init__(
            ttfs_p99_latency=ttfs_p99_latency,
            keepalive_timeout=keepalive_timeout,
            settings=default_settings,
            **kwargs,
        )

        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._turn_detection = turn_detection
        self._should_interrupt = should_interrupt
        self._receive_task = None
        self._session_ready = False
        self._resampler = create_stream_resampler()
        self._server_vad_enabled = turn_detection is not False
        self._awaiting_final_transcript = False
        self._latest_delta = ""
        self._finalized_for_commit = False
        self._finalize_delta_task: asyncio.Task | None = None

    def language_to_service_language(self, language: Language) -> str | None:
        return language_to_whisper_language(language)

    def can_generate_metrics(self) -> bool:
        return True

    async def _update_settings(self, delta: STTSettings) -> dict[str, Any]:
        changed = await super()._update_settings(delta)
        if changed and self._session_ready:
            await self._send_session_update()
        return changed

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self._connect()

    async def stop(self, frame: EndFrame):
        await super().stop(frame)
        await self._disconnect()

    async def cancel(self, frame: CancelFrame):
        await super().cancel(frame)
        await self._disconnect()

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        await self._send_audio(audio)
        yield None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if not self._server_vad_enabled:
            if isinstance(frame, VADUserStartedSpeakingFrame):
                self._latest_delta = ""
                self._finalized_for_commit = False
                await self.start_processing_metrics()
            elif isinstance(frame, VADUserStoppedSpeakingFrame):
                await self._commit_audio_buffer()

    async def _connect(self):
        await super()._connect()
        await self._connect_websocket()
        if self._websocket and not self._receive_task:
            self._receive_task = self.create_task(self._receive_task_handler(self._report_error))

    async def _disconnect(self):
        await super()._disconnect()
        if self._finalize_delta_task:
            await self.cancel_task(self._finalize_delta_task)
            self._finalize_delta_task = None
        if self._receive_task:
            await self.cancel_task(self._receive_task, timeout=1.0)
            self._receive_task = None
        await self._disconnect_websocket()

    async def _connect_websocket(self):
        try:
            assert websocket_connect is not None and State is not None
            if self._websocket and self._websocket.state is State.OPEN:
                return

            self._session_ready = False
            params = urllib.parse.urlencode(
                {
                    "intent": "transcription",
                    "model": self._settings.model,
                    "input_audio_format": "pcm_s16le_16000",
                }
            )
            url = f"{self._base_url}?{params}"
            self._websocket = await websocket_connect(
                uri=url,
                additional_headers={
                    "Authorization": f"Bearer {self._api_key}",
                },
            )
            await self._call_event_handler("on_connected")
        except Exception as e:
            await self.push_error(
                error_msg=f"Error connecting to Together AI Realtime STT: {e}",
                exception=e,
            )
            self._websocket = None

    async def _disconnect_websocket(self):
        try:
            self._session_ready = False
            if self._websocket:
                await self._websocket.close()
        except Exception as e:
            await self.push_error(
                error_msg=f"Error disconnecting: {e}",
                exception=e,
            )
        finally:
            self._websocket = None
            await self._call_event_handler("on_disconnected")

    async def _ws_send(self, message: dict):
        try:
            if not self._disconnecting and self._websocket:
                await self._websocket.send(json.dumps(message))
        except Exception as e:
            if self._disconnecting or not self._websocket:
                return
            await self.push_error(
                error_msg=f"Error sending message: {e}",
                exception=e,
            )

    async def _send_session_update(self):
        transcription: dict = {"model": self._settings.model}

        language = cast("Language | None", assert_given(self._settings.language))
        if language:
            transcription["language"] = language_to_whisper_language(language)

        if self._settings.prompt:
            transcription["prompt"] = self._settings.prompt

        input_audio: dict = {
            "format": {
                "type": "audio/pcm",
                "rate": TOGETHER_SAMPLE_RATE,
            },
            "transcription": transcription,
        }

        if self._turn_detection is False:
            input_audio["turn_detection"] = None
        elif self._turn_detection is not None:
            input_audio["turn_detection"] = self._turn_detection

        await self._ws_send(
            {
                "type": "session.update",
                "session": {
                    "type": "transcription",
                    "audio": {
                        "input": input_audio,
                    },
                },
            }
        )

    async def _send_audio(self, audio: bytes):
        if self.sample_rate != TOGETHER_SAMPLE_RATE:
            audio = await self._resampler.resample(
                audio, self.sample_rate, TOGETHER_SAMPLE_RATE
            )
        if not audio:
            return
        payload = base64.b64encode(audio).decode("utf-8")
        await self._ws_send(
            {
                "type": "input_audio_buffer.append",
                "audio": payload,
            }
        )

    async def _send_keepalive(self, silence: bytes):
        await self._send_audio(silence)

    async def _commit_audio_buffer(self):
        self._awaiting_final_transcript = True
        self._finalized_for_commit = False
        logger.debug("Together AI: committing audio buffer for transcription")
        await self._ws_send({"type": "input_audio_buffer.commit"})

    async def _receive_messages(self):
        assert self._websocket is not None
        async for message in self._websocket:
            try:
                evt = json.loads(message)
            except json.JSONDecodeError:
                logger.warning("Failed to parse Together AI WebSocket message")
                continue

            evt_type = evt.get("type", "")

            if evt_type == "session.created":
                await self._handle_session_created(evt)
            elif evt_type == "session.updated":
                await self._handle_session_updated(evt)
            elif evt_type == "conversation.item.input_audio_transcription.delta":
                await self._handle_transcription_delta(evt)
            elif evt_type == "conversation.item.input_audio_transcription.completed":
                await self._handle_transcription_completed(evt)
            elif evt_type == "conversation.item.input_audio_transcription.failed":
                await self._handle_transcription_failed(evt)
            elif evt_type == "input_audio_buffer.speech_started":
                await self._handle_speech_started(evt)
            elif evt_type == "input_audio_buffer.speech_stopped":
                await self._handle_speech_stopped(evt)
            elif evt_type == "input_audio_buffer.committed":
                logger.debug(
                    f"Together AI: audio buffer committed (item_id={evt.get('item_id', '')})"
                )
                self._awaiting_final_transcript = True
            elif evt_type == "error":
                await self._handle_error(evt)
            else:
                logger.debug(f"Together AI unhandled event: {evt_type}")

    async def _handle_session_created(self, evt: dict):
        logger.debug("Together AI transcription session created, sending configuration")
        await self._send_session_update()

    async def _handle_session_updated(self, evt: dict):
        logger.debug("Together AI transcription session configured and ready")
        self._session_ready = True

    async def _handle_transcription_delta(self, evt: dict):
        delta = evt.get("delta", "")
        if not delta:
            return

        # Streaming models (e.g. nemotron) may only emit deltas, not completed.
        self._latest_delta = delta
        await self.push_frame(
            InterimTranscriptionFrame(
                delta,
                self._user_id,
                time_now_iso8601(),
                result=evt,
            )
        )
        if self._awaiting_final_transcript and not self._finalized_for_commit:
            await self._schedule_delta_finalize()

    async def _schedule_delta_finalize(self) -> None:
        if self._finalize_delta_task:
            await self.cancel_task(self._finalize_delta_task)
        self._finalize_delta_task = self.create_task(self._finalize_delta_after_debounce())

    async def _finalize_delta_after_debounce(self) -> None:
        try:
            await asyncio.sleep(DELTA_FINALIZE_DEBOUNCE_SECS)
            await self._emit_final_transcription(self._latest_delta, source="delta")
        except asyncio.CancelledError:
            pass
        finally:
            self._finalize_delta_task = None

    async def _emit_final_transcription(self, transcript: str, *, source: str) -> None:
        text = transcript.strip()
        if self._finalized_for_commit or not text:
            return

        self._finalized_for_commit = True
        self._awaiting_final_transcript = False
        logger.debug(f"Together AI final transcript ({source}): {text[:120]}")
        await self.push_frame(
            TranscriptionFrame(
                text,
                self._user_id,
                time_now_iso8601(),
                result={"source": source, "transcript": text},
            )
        )
        await self._handle_transcription_trace(text, True)
        await self.stop_processing_metrics()

    async def _handle_transcription_completed(self, evt: dict):
        if self._finalize_delta_task:
            await self.cancel_task(self._finalize_delta_task)
            self._finalize_delta_task = None
        transcript = evt.get("transcript", "") or self._latest_delta
        await self._emit_final_transcription(transcript, source="completed")

    @traced_stt
    async def _handle_transcription_trace(
        self,
        transcript: str,
        is_final: bool,
        language: Language | None = None,
    ):
        pass

    async def _handle_speech_started(self, evt: dict):
        logger.debug("Together AI server VAD: speech started")
        await self.broadcast_frame(UserStartedSpeakingFrame)
        if self._should_interrupt:
            await self.broadcast_interruption()
        await self.start_processing_metrics()

    async def _handle_speech_stopped(self, evt: dict):
        logger.debug("Together AI server VAD: speech stopped")
        await self.broadcast_frame(UserStoppedSpeakingFrame)

    async def _handle_transcription_failed(self, evt: dict):
        error = evt.get("error", {})
        error_msg = error.get("message", "Transcription failed")
        await self.push_error(error_msg=f"Together AI Realtime STT error: {error_msg}")

    async def _handle_error(self, evt: dict):
        error = evt.get("error", {})
        error_msg = error.get("message", "Unknown error")
        error_code = error.get("code", "")
        msg = f"Together AI Realtime STT error [{error_code}]: {error_msg}"
        await self.push_error(error_msg=msg)
        raise Exception(msg)
