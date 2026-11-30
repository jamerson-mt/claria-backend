"""Fábrica e exportação dos adapters de IA híbrida (Mock, Gemini, ElevenLabs e Whisper local)."""

from app.adapters.elevenlabs_adapter import ElevenLabsTTSAdapter
from app.adapters.gemini_adapter import GeminiLLMAdapter
from app.adapters.interfaces import (
    AdapterConfigurationError,
    AdapterExecutionError,
    AIAdapterBundle,
    LLMAdapter,
    LLMGenerationRequest,
    LLMGenerationResult,
    STTAdapter,
    STTTranscriptionResult,
    TTSAdapter,
    TTSSynthesisResult,
)
from app.adapters.mock_adapter import MockLLMAdapter, MockSTTAdapter, MockTTSAdapter
from app.adapters.whisper_adapter import WhisperSTTAdapter
from app.core.config import Settings, get_settings

_cached_bundle: AIAdapterBundle | None = None


def build_ai_adapters(settings: Settings) -> AIAdapterBundle:
    """Instancia o conjunto de adapters híbridos (LLM, TTS e STT) conforme o ambiente.

    Permite ativar voz neural Layla (ElevenLabs) e transcrição local (Whisper)
    automaticamente mesmo quando USE_MOCK_AI=true e sem GEMINI_API_KEY.
    """
    llm_adapter: LLMAdapter = (
        GeminiLLMAdapter(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            thinking_level=settings.gemini_thinking_level,
        )
        if settings.should_use_real_llm
        else MockLLMAdapter()
    )

    tts_adapter: TTSAdapter = (
        ElevenLabsTTSAdapter(
            api_key=settings.elevenlabs_api_key,
            default_voice_id=settings.elevenlabs_voice_id,
            model_id=settings.elevenlabs_model_id,
            default_speech_rate=settings.elevenlabs_speech_rate,
            cache_dir=settings.tts_cache_dir,
        )
        if settings.should_use_real_tts
        else MockTTSAdapter(default_voice_id=settings.elevenlabs_voice_id)
    )

    stt_adapter: STTAdapter = (
        WhisperSTTAdapter(
            model_size=settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
        )
        if settings.should_use_real_stt
        else MockSTTAdapter()
    )

    is_mock = not (
        settings.should_use_real_llm
        or settings.should_use_real_tts
        or settings.should_use_real_stt
    )
    return AIAdapterBundle(
        llm=llm_adapter,
        tts=tts_adapter,
        stt=stt_adapter,
        is_mock=is_mock,
    )


def get_ai_adapters() -> AIAdapterBundle:
    """Retorna o singleton cacheado dos adapters de IA para injeção de dependência FastAPI."""
    global _cached_bundle
    if _cached_bundle is None:
        _cached_bundle = build_ai_adapters(get_settings())
    return _cached_bundle


def reset_ai_adapters_cache() -> None:
    """Limpa o cache global de adapters (útil em testes ou troca dinâmica de configuração)."""
    global _cached_bundle
    _cached_bundle = None


__all__ = [
    "AIAdapterBundle",
    "AdapterConfigurationError",
    "AdapterExecutionError",
    "ElevenLabsTTSAdapter",
    "GeminiLLMAdapter",
    "LLMAdapter",
    "LLMGenerationRequest",
    "LLMGenerationResult",
    "MockLLMAdapter",
    "MockSTTAdapter",
    "MockTTSAdapter",
    "STTAdapter",
    "STTTranscriptionResult",
    "TTSAdapter",
    "TTSSynthesisResult",
    "WhisperSTTAdapter",
    "build_ai_adapters",
    "get_ai_adapters",
    "reset_ai_adapters_cache",
]
