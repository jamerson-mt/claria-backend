"""Adapter de integração com o Whisper local (faster-whisper) para transcrição de áudio (STT)."""

import asyncio
import contextlib
import gc
import io
import logging
import math
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np

from app.adapters.interfaces import AdapterExecutionError, STTTranscriptionResult

logger = logging.getLogger(__name__)

PTBR_WHISPER_INITIAL_PROMPT = (
    "ClarIA, EJA, ajustes, configurações, tema claro, tema escuro, leitura, experiência, "
    "ouvir, ler maior, falar, começar, continuar, voltar, ajuda, repetir, sair, letra A, B, C."
)

# Artefatos conhecidos do Whisper em silêncio/ruído curto em português
_WHISPER_HALLUCINATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(?:legendas?|subtitles?).*$", re.IGNORECASE),
    re.compile(r"^\s*inscreva-?se.*$", re.IGNORECASE),
    re.compile(r"^\s*obrigad[oa]\s+por\s+assistir.*$", re.IGNORECASE),
    re.compile(r"^\s*amara\.org.*$", re.IGNORECASE),
)

# Correções fonéticas leves para fala rápida em PT-BR (sem depender de LLM externo)
_FAST_PTBR_CORRECTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(?:clareia|clara\s+ia|clara\s+e\s+a|clárea|claria|claría|clariia)\b", re.I),
        "ClarIA",
    ),
    (re.compile(r"\b(?:a\s+justes?|ajustis?|ajusti)\b", re.I), "ajustes"),
    (re.compile(r"\b(?:comessar|comecar)\b", re.I), "começar"),
    (re.compile(r"\b(?:esperi[eê]ncia|isperi[eê]ncia|experi[eê]nca)\b", re.I), "experiência"),
    (re.compile(r"\btema\s+claru\b", re.I), "tema claro"),
    (re.compile(r"\btema\s+escuru\b", re.I), "tema escuro"),
    (re.compile(r"\bler\s+maio\b", re.I), "ler maior"),
    (re.compile(r"\b(?:configuras[aã]o|configura[cç]oes)\b", re.I), "configurações"),
)


def correct_fast_ptbr_transcript(text: str) -> str:
    """Corrige desvios fonéticos de fala rápida em PT-BR e filtra artefatos do Whisper."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return ""

    for pattern in _WHISPER_HALLUCINATION_PATTERNS:
        if pattern.match(cleaned):
            return ""

    for pattern, replacement in _FAST_PTBR_CORRECTIONS:
        cleaned = pattern.sub(replacement, cleaned)

    return re.sub(r"\s+", " ", cleaned).strip()


def decode_audio_to_float32_16k(
    audio_path: str,
    *,
    sample_rate: int = 16000,
) -> tuple[np.ndarray, float]:
    """Decodifica m4a/mp4/wav/webm/ogg/3gp via PyAV (>=12..19+) para float32 mono 16 kHz.

    Evita incompatibilidade do faster-whisper com PyAV 19+ (que removeu `metadata_errors`
    de `av.open`).
    """
    import av

    resampler = av.audio.resampler.AudioResampler(
        format="s16",
        layout="mono",
        rate=sample_rate,
    )
    raw_buffer = io.BytesIO()
    dtype: Any = np.int16

    with av.open(audio_path, mode="r") as container:
        if not container.streams.audio:
            return np.zeros(0, dtype=np.float32), 0.0
        for frame in container.decode(audio=0):
            frame.pts = None
            for resampled in resampler.resample(frame):
                arr = resampled.to_ndarray()
                dtype = arr.dtype
                raw_buffer.write(arr.tobytes())
        # Flush do resampler
        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray()
            dtype = arr.dtype
            raw_buffer.write(arr.tobytes())

    del resampler
    gc.collect()

    raw_bytes = raw_buffer.getvalue()
    if not raw_bytes:
        return np.zeros(0, dtype=np.float32), 0.0

    audio = np.frombuffer(raw_bytes, dtype=dtype).astype(np.float32) / 32768.0
    duration_seconds = float(audio.shape[0]) / float(sample_rate)
    return audio, duration_seconds

_MIME_TO_SUFFIX: dict[str, str] = {
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/mp4a-latm": ".m4a",
    "audio/aac": ".aac",
    "audio/x-aac": ".aac",
    "audio/3gpp": ".3gp",
    "audio/3gp": ".3gp",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/webm": ".webm",
}


def resolve_audio_suffix(filename: str, content_type: str | None = None) -> str:
    """Resolve a extensão do container de áudio a partir do filename ou Content-Type."""
    suffix = Path(filename).suffix.lower()
    if suffix:
        return suffix
    if content_type:
        base_mime = content_type.split(";", 1)[0].strip().lower()
        if base_mime in _MIME_TO_SUFFIX:
            return _MIME_TO_SUFFIX[base_mime]
    # Padrão nativo de gravação em React Native (Android/iOS)
    return ".m4a"


class WhisperSTTAdapter:
    """Adapter local de STT (faster-whisper) com carregamento lazy e execução off-thread."""

    def __init__(
        self,
        *,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._model: Any = None
        self._lock = threading.Lock()

    def _get_model(self) -> Any:
        """Inicializa o WhisperModel sob demanda de forma thread-safe."""
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(
                        self._model_size,
                        device=self._device,
                        compute_type=self._compute_type,
                    )
        return self._model

    def _transcribe_sync(
        self,
        audio_bytes: bytes,
        *,
        suffix: str,
        language: str,
    ) -> STTTranscriptionResult:
        """Executa a decodificação (via PyAV) e inferência síncrona do Whisper local."""
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
                tmp_file.write(audio_bytes)
                tmp_path = tmp_file.name

            audio_array, decoded_duration = decode_audio_to_float32_16k(tmp_path)
            if audio_array.size == 0:
                return STTTranscriptionResult(
                    text="",
                    language=language,
                    confidence=0.0,
                    duration_seconds=0.0,
                    provider=f"faster-whisper:{self._model_size}",
                )

            model = self._get_model()

            def _run_pass(*, use_vad: bool) -> tuple[str, float, Any]:
                transcribe_kwargs: dict[str, Any] = {
                    "language": language,
                    "beam_size": 5,
                    "temperature": 0.0,
                    "condition_on_previous_text": False,
                    "vad_filter": use_vad,
                }
                if language.lower().startswith("pt"):
                    transcribe_kwargs["initial_prompt"] = PTBR_WHISPER_INITIAL_PROMPT
                if use_vad:
                    transcribe_kwargs["vad_parameters"] = {
                        "min_silence_duration_ms": 380,
                        "speech_pad_ms": 260,
                    }

                segments_iter, info_obj = model.transcribe(audio_array, **transcribe_kwargs)
                texts: list[str] = []
                logprobs: list[float] = []
                for segment in segments_iter:
                    text = segment.text.strip()
                    if text:
                        texts.append(text)
                        if segment.avg_logprob is not None:
                            logprobs.append(float(segment.avg_logprob))

                joined = " ".join(texts).strip()
                if language.lower().startswith("pt"):
                    joined = correct_fast_ptbr_transcript(joined)
                if logprobs:
                    mean_logprob = sum(logprobs) / len(logprobs)
                    conf = max(0.0, min(1.0, math.exp(mean_logprob)))
                else:
                    conf = 0.0 if not joined else 0.75
                return joined, conf, info_obj

            full_text, confidence, info = _run_pass(use_vad=True)
            # Fallback para comandos muito curtos (<1s) com energia real de voz filtrados pelo VAD
            rms_energy = float(np.sqrt(np.mean(np.square(audio_array))))
            if not full_text and decoded_duration >= 0.25 and rms_energy >= 0.003:
                full_text, confidence, info = _run_pass(use_vad=False)

            final_duration = getattr(info, "duration", None) or decoded_duration
            logger.info(
                "Whisper (%s) transcreveu %.2fs em %s: %r (conf=%.2f)",
                self._model_size,
                float(final_duration),
                language,
                full_text,
                confidence,
            )

            return STTTranscriptionResult(
                text=full_text,
                language=getattr(info, "language", language) or language,
                confidence=round(confidence, 4),
                duration_seconds=round(float(final_duration), 3),
                provider=f"faster-whisper:{self._model_size}",
            )
        except Exception as exc:
            raise AdapterExecutionError(
                f"Falha ao transcrever áudio com faster-whisper ({self._model_size}): {exc}"
            ) from exc
        finally:
            if tmp_path and os.path.exists(tmp_path):
                with contextlib.suppress(OSError):
                    os.remove(tmp_path)

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.m4a",
        content_type: str | None = None,
        language: str = "pt",
    ) -> STTTranscriptionResult:
        """Transcreve áudio localmente sem bloquear o event loop assíncrono do FastAPI."""
        if not audio_bytes:
            return STTTranscriptionResult(
                text="",
                language=language,
                confidence=0.0,
                duration_seconds=0.0,
                provider=f"faster-whisper:{self._model_size}",
            )

        suffix = resolve_audio_suffix(filename, content_type)
        return await asyncio.to_thread(
            self._transcribe_sync,
            audio_bytes,
            suffix=suffix,
            language=language,
        )
