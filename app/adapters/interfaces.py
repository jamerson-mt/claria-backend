"""Contratos abstratos (Protocols/ABCs) para serviços de LLM, voz (TTS) e transcrição (STT)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


class AdapterConfigurationError(RuntimeError):
    """Erro levantado quando um adapter real é acionado sem configuração/chave obrigatória."""


class AdapterExecutionError(RuntimeError):
    """Erro levantado quando ocorre falha de comunicação ou parsing em um provedor externo."""


@dataclass(slots=True)
class LLMGenerationRequest[TModel: BaseModel]:
    """Entrada padronizada para geração estruturada de texto/ações pedagógicas."""

    system_instruction: str
    user_input: str
    response_schema: type[TModel]
    previous_interaction_id: str | None = None
    temperature: float = 0.35
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LLMGenerationResult[TModel: BaseModel]:
    """Resultado validado retornado pelo adapter de LLM."""

    parsed: TModel
    raw_text: str
    interaction_id: str | None = None
    provider: str = ""


@dataclass(slots=True)
class TTSSynthesisResult:
    """Resultado binário de síntese de voz (TTS)."""

    audio_bytes: bytes
    mime_type: str
    voice_id: str
    provider: str


@dataclass(slots=True)
class STTTranscriptionResult:
    """Resultado estruturado da transcrição de áudio em texto (STT)."""

    text: str
    language: str = "pt"
    confidence: float = 1.0
    duration_seconds: float | None = None
    provider: str = ""


@runtime_checkable
class LLMAdapter(Protocol):
    """Contrato abstrato para provedores de modelo de linguagem com saída estruturada."""

    async def generate_structured(
        self,
        request: LLMGenerationRequest[TModel],
    ) -> LLMGenerationResult[TModel]:
        """Gera uma resposta estruturada validada pelo schema Pydantic informado."""
        ...


@runtime_checkable
class TTSAdapter(Protocol):
    """Contrato abstrato para provedores de síntese de voz neural (TTS)."""

    @property
    def mime_type(self) -> str:
        """MIME type do áudio produzido pelo adapter."""
        ...

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speech_rate: float = 1.0,
    ) -> TTSSynthesisResult:
        """Sintetiza o texto completo em bytes de áudio."""
        ...

    def stream(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speech_rate: float = 1.0,
    ) -> AsyncIterator[bytes]:
        """Retorna um fluxo assíncrono de chunks de áudio para StreamingResponse."""
        ...


@runtime_checkable
class STTAdapter(Protocol):
    """Contrato abstrato para provedores de transcrição de voz em texto (STT)."""

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.m4a",
        content_type: str | None = None,
        language: str = "pt",
    ) -> STTTranscriptionResult:
        """Transcreve bytes de áudio para texto no idioma informado."""
        ...


@dataclass(slots=True)
class AIAdapterBundle:
    """Agrupa os adapters de LLM, TTS e STT injetados no serviço pedagógico."""

    llm: LLMAdapter
    tts: TTSAdapter
    stt: STTAdapter
    is_mock: bool = False
