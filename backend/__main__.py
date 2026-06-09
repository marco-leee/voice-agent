import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from loguru import logger
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.metrics.metrics import (
    LLMUsageMetricsData,
    ProcessingMetricsData,
    TTFBMetricsData,
    TTSUsageMetricsData,
    TextAggregationMetricsData,
    TurnMetricsData,
)
from pipecat.services.llm_service import FunctionCallParams
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.utils.context.llm_context_summarization import (
    LLMAutoContextSummarizationConfig,
    LLMContextSummaryConfig,
)

load_dotenv(override=True)

from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter
from pipecat.frames.frames import (
    InterruptionFrame,
    LLMMessagesAppendFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMAssistantAggregatorParams,
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.runner.livekit import configure
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.openrouter.llm import OpenRouterLLMService
from pipecat.transcriptions.language import Language
from pipecat.transports.livekit.transport import LiveKitParams, LiveKitTransport
from pipecat.workers.runner import WorkerRunner
from pipecat.observers.loggers.metrics_log_observer import MetricsLogObserver
from pipecat.observers.startup_timing_observer import StartupTimingObserver
from pipecat.observers.turn_tracking_observer import TurnTrackingObserver
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver

from services.recording_storage import LocalRecordingStorage
from services.room_audio_recorder import RoomAudioRecorder, RoomAudioRecorderSettings
from services.together_stt import TogetherAISTTService
from datetime import datetime

logger.remove(0)
logger.add(sys.stderr, level="DEBUG")


async def get_current_time(params: FunctionCallParams):
    await params.result_callback(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


async def main():
    url, token, room_name = await configure()

    storage = LocalRecordingStorage()

    transport = LiveKitTransport(
        url=url,
        token=token,
        room_name=room_name,
        params=LiveKitParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_in_filter=RNNoiseFilter(),
        ),
    )

    recorder = RoomAudioRecorder(
        room_name=room_name,
        settings=RoomAudioRecorderSettings(
            agent_id=transport.participant_id or "agent"
        ),
    )

    stt = TogetherAISTTService(
        api_key=os.environ["TOGETHER_API_KEY"],
        settings=TogetherAISTTService.Settings(
            model="nvidia/nemotron-3.5-asr-streaming-0.6b",
            language=Language.EN,
        ),
    )
    llm = OpenRouterLLMService(
        api_key=os.environ["OPENROUTER_API_KEY"],
        settings=OpenRouterLLMService.Settings(
            model="deepseek/deepseek-v4-flash",
            system_instruction=(
                "You are a helpful voice assistant. Keep responses brief and conversational. "
                "Your responses will be spoken aloud, so avoid emojis, bullet points, or "
                "other formatting that cannot be spoken."
            ),
        ),
    )
    tts = KokoroTTSService(
        settings=KokoroTTSService.Settings(voice="af_heart"),
    )

    # Tools need to be registered with the LLM and the context
    tools = ToolsSchema(
        standard_tools=[get_current_time],
        custom_tools={},
    )

    llm.register_direct_function(
        get_current_time, cancel_on_interruption=True, timeout_secs=10.0
    )

    context = LLMContext(tools=tools)
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(
                    confidence=0.5,  # Minimum confidence for voice detection
                    start_secs=0.2,  # Time to wait before confirming speech start
                    stop_secs=0.6,  # Time to wait before confirming speech stop
                    min_volume=0.3,  # Minimum volume threshold
                )
            ),
            user_turn_strategies=UserTurnStrategies(
                stop=[
                    TurnAnalyzerUserTurnStopStrategy(
                        turn_analyzer=LocalSmartTurnAnalyzerV3()
                    ),
                ],
            ),
            user_idle_timeout=5.0,  # Auto detect user idle timeout
        ),
        assistant_params=LLMAssistantAggregatorParams(
            enable_auto_context_summarization=True,
            auto_context_summarization_config=LLMAutoContextSummarizationConfig(
                max_context_tokens=500000,  # Trigger at 4000 tokens
                max_unsummarized_messages=100,  # Or trigger after 10 new messages
                summary_config=LLMContextSummaryConfig(
                    target_context_tokens=3000,  # Target summary size
                    min_messages_after_summary=10,  # Keep last 2 messages uncompressed
                ),
            ),
        ),
    )

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            user_aggregator,
            llm,
            tts,
            transport.output(),
            recorder,
            assistant_aggregator,
        ]
    )

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
        observers=[
            MetricsLogObserver(
                include_metrics={
                    LLMUsageMetricsData,
                    TTSUsageMetricsData,
                    TTFBMetricsData,
                    ProcessingMetricsData,
                    TextAggregationMetricsData,
                    TurnMetricsData,
                }
            ),
            StartupTimingObserver(),
            TurnTrackingObserver(),
            UserBotLatencyObserver(),
        ],
    )

    @user_aggregator.event_handler("on_user_turn_idle")
    async def on_user_turn_idle(aggregator):
        # Send a reminder to the user
        message = {
            "role": "assistant",
            "content": "The user has been quiet. Politely ask if they're still there.",
        }
        await aggregator.push_frame(LLMMessagesAppendFrame([message], run_llm=True))

    @transport.event_handler("on_first_participant_joined")
    async def on_first_participant_joined(transport, participant_id):
        if transport.participant_id:
            recorder.set_agent_id(transport.participant_id)
        session_id = await recorder.start_recording()
        logger.info(f"Started recording session {session_id} for room {room_name}")
        await asyncio.sleep(1)
        await worker.queue_frame(TTSSpeakFrame("Hello! How can I help you today?"))

    @transport.event_handler("on_data_received")
    async def on_data_received(transport, data, participant_id):
        logger.info(f"Received data from participant {participant_id}: {data}")
        json_data = json.loads(data)

        await worker.queue_frames(
            [
                InterruptionFrame(),
                UserStartedSpeakingFrame(),
                TranscriptionFrame(
                    user_id=participant_id,
                    timestamp=json_data["timestamp"],
                    text=json_data["message"],
                ),
                UserStoppedSpeakingFrame(),
            ],
        )

    @transport.event_handler("on_participant_disconnected")
    async def on_participant_disconnected(transport, participant_id):
        logger.info(f"Participant disconnected: {participant_id}")
        if len(transport.get_participants()) == 0:
            session = await recorder.stop_recording()
            saved_paths = await storage.save_session(session)
            logger.info(f"Saved recording session {session.session_id}: {saved_paths}")
            await runner.cancel()

    runner = WorkerRunner()
    await runner.add_workers(worker)
    await runner.run()


if __name__ == "__main__":
    asyncio.run(main())
