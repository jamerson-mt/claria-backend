"""Adapter de integração com a ElevenLabs para síntese de voz neural (Voz Layla — v4 Turbo).

Recursos encapsulados integralmente no adapter:
- Modelo padrão v4 Turbo (`eleven_v4_turbo`) configurável via `ELEVENLABS_MODEL_ID`
- Voz padrão Layla (`IDtcuDsxYTOIGN7AjCvp`) calibrada para EJA/idosos (`speed=0.88`, `pt-BR`)
- Cascata de fallback: `ELEVENLABS_MODEL_ID` -> `eleven_flash_v2_5` -> `eleven_multilingual_v2`
- Cache em disco (`.cache/audio/*.mp3`) por `${model_id}|${voice_id}|${texto_normalizado}`
"""

import asyncio
import hashlib
import logging
import os
import re
from collections.abc import AsyncIterator
from pathlib import Path

from elevenlabs.client import AsyncElevenLabs
from elevenlabs.types import VoiceSettings

from app.adapters.interfaces import (
    AdapterConfigurationError,
    AdapterExecutionError,
    TTSSynthesisResult,
)

logger = logging.getLogger(__name__)

LAYLA_VOICE_ID = "IDtcuDsxYTOIGN7AjCvp"
FREE_FALLBACK_VOICE_ID = "EXAVITQu4vr4xnSDxMaL"  # Sarah (premade multilíngue PT-BR, plano gratuito)
DEFAULT_MODEL_ID = "eleven_v4_turbo"
FALLBACK_MODEL_ID = "eleven_flash_v2_5"
MULTILINGUAL_FALLBACK_MODEL_ID = "eleven_multilingual_v2"
MODEL_FALLBACK_CHAIN = (DEFAULT_MODEL_ID, FALLBACK_MODEL_ID, MULTILINGUAL_FALLBACK_MODEL_ID)
LANGUAGE_CODE_MODELS = frozenset({"eleven_v4_turbo", "eleven_flash_v2_5", "eleven_turbo_v2_5"})
DEFAULT_SPEECH_RATE = 0.96
MIN_ELEVENLABS_SPEED = 0.92
MAX_ELEVENLABS_SPEED = 1.15
VOICE_TUNING_TAG = "ptbr-clariia-v5"
PTBR_CONTEXT_PRIME = (
    "A plataforma se chama Claríia. "
    "Vamos conversar em português do Brasil com calma, clareza e boa dicção."
)
PTBR_LETTER_CONTEXT_PRIME = (
    "Soletrando o alfabeto em português do Brasil com dicção seca, curta e neutra, "
    "sem alongar as vogais: "
)
PTBR_LETTER_NEXT_PRIME = ", próxima letra do alfabeto."
DEFAULT_CACHE_DIR = Path(".cache/audio")
STREAM_CHUNK_SIZE = 16_384

# Mapeamento de segurança: converte grafias antigas com 'h' ("ah", "eh", "oh", "uh")
# que a ElevenLabs interpreta como suspiro/interjeição em vogais tônicas secas PT-BR.
_LEGACY_INTERJECTION_VOWELS: dict[str, str] = {
    "ah": "Á.",
    "eh": "É.",
    "ih": "Í.",
    "oh": "Ó.",
    "uh": "Ú.",
    "a": "Á.",
    "e": "É.",
    "i": "Í.",
    "o": "Ó.",
    "u": "Ú.",
}

_ISOLATED_LETTER_TOKENS: frozenset[str] = frozenset(
    {
        "á", "é", "í", "ó", "ú",
        "bê", "cê", "cê cedilha", "dê", "éfe", "gê", "agá", "jota", "cá",
        "éle", "ême", "êne", "pê", "quê", "érre", "ésse", "tê", "vê",
        "dáblio", "xis", "ípsilon", "zê",
    }
)

_PTBR_PRONUNCIATION_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bclaria\b", re.IGNORECASE), "Claríia"),
    (re.compile(r"\bclaría\b", re.IGNORECASE), "Claríia"),
    (re.compile(r"\beja\b", re.IGNORECASE), "Éja"),
    (re.compile(r"\bIA\b"), "inteligência artificial"),
    (re.compile(r"\b1º\b"), "primeiro"),
    (re.compile(r"\b2º\b"), "segundo"),
)


def _strip_terminal_punct(value: str) -> str:
    return value.strip().rstrip(".!?,;:").strip().lower()


def is_isolated_letter_utterance(text: str) -> bool:
    """Identifica pronúncias curtas de letra isolada para aplicar perfil neutro/firme."""
    key = _strip_terminal_punct(text)
    return key in _ISOLATED_LETTER_TOKENS or key in _LEGACY_INTERJECTION_VOWELS


def prepare_ptbr_speech_text(text: str) -> str:
    """Ajusta termos próprios, siglas e letras isoladas para pronúncia natural em PT-BR."""
    spoken = re.sub(r"\s+", " ", text.strip())
    bare = _strip_terminal_punct(spoken)
    if bare in _LEGACY_INTERJECTION_VOWELS:
        return _LEGACY_INTERJECTION_VOWELS[bare]
    if bare in _ISOLATED_LETTER_TOKENS:
        formatted = bare[0].upper() + bare[1:]
        return f"{formatted}."
    for pattern, replacement in _PTBR_PRONUNCIATION_RULES:
        spoken = pattern.sub(replacement, spoken)
    return spoken


def _is_paid_plan_voice_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code == 402:
        return True
    text = str(exc).lower()
    return "paid_plan_required" in text or "cannot use library voices" in text


def _is_non_retryable_account_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code == 401:
        return True
    text = str(exc).lower()
    return "quota_exceeded" in text or "invalid_api_key" in text


def normalize_tts_text(text: str) -> str:
    """Normaliza espaços e caixa do texto para maximizar acertos de cache."""
    return re.sub(r"\s+", " ", text.strip()).lower()


class ElevenLabsTTSAdapter:
    """Adapter assíncrono de TTS neural via SDK oficial da ElevenLabs (executado no backend)."""

    def __init__(
        self,
        api_key: str,
        *,
        default_voice_id: str = LAYLA_VOICE_ID,
        fallback_voice_id: str = FREE_FALLBACK_VOICE_ID,
        model_id: str = DEFAULT_MODEL_ID,
        default_speech_rate: float = DEFAULT_SPEECH_RATE,
        output_format: str = "mp3_44100_128",
        cache_dir: Path | str | None = DEFAULT_CACHE_DIR,
    ) -> None:
        if not api_key.strip():
            raise AdapterConfigurationError(
                "ELEVENLABS_API_KEY não configurada. "
                "Defina a chave no .env do backend ou use USE_MOCK_TTS=true."
            )
        self._client = AsyncElevenLabs(api_key=api_key.strip())
        self._default_voice_id = default_voice_id.strip() or LAYLA_VOICE_ID
        self._fallback_voice_id = fallback_voice_id.strip() or FREE_FALLBACK_VOICE_ID
        self._model_id = model_id.strip() or DEFAULT_MODEL_ID
        self._default_speech_rate = max(
            MIN_ELEVENLABS_SPEED, min(MAX_ELEVENLABS_SPEED, default_speech_rate)
        )
        self._output_format = output_format
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._last_used_model = self._model_id
        self._last_used_voice = self._default_voice_id
        self._paid_blocked_voices: set[str] = set()

    @property
    def mime_type(self) -> str:
        return "audio/mpeg"

    def _candidate_models(self) -> list[str]:
        """Monta cascata ordenada: configurado -> eleven_flash_v2_5 -> multilingual_v2."""
        ordered: list[str] = []
        for candidate in (self._model_id, FALLBACK_MODEL_ID, MULTILINGUAL_FALLBACK_MODEL_ID):
            if candidate and candidate not in ordered:
                ordered.append(candidate)
        return ordered

    def _candidate_voices(self, requested_voice: str | None) -> list[str]:
        primary = (requested_voice or "").strip() or self._default_voice_id
        voices: list[str] = []
        if primary not in self._paid_blocked_voices:
            voices.append(primary)
        if self._fallback_voice_id and self._fallback_voice_id not in voices:
            voices.append(self._fallback_voice_id)
        return voices

    def _resolve_speed(self, speech_rate: float | None) -> float:
        rate = self._default_speech_rate if speech_rate is None else speech_rate
        return round(max(MIN_ELEVENLABS_SPEED, min(MAX_ELEVENLABS_SPEED, rate)), 2)

    @staticmethod
    def _build_voice_settings(
        speech_rate: float, *, isolated_letter: bool = False
    ) -> VoiceSettings:
        """Dicção firme, acolhedora e clara em PT-BR (perfil seco/neutro para letras isoladas)."""
        if isolated_letter:
            return VoiceSettings(
                stability=0.92,
                similarity_boost=0.85,
                style=0.0,
                use_speaker_boost=True,
                speed=1.0,
            )
        clamped_speed = max(MIN_ELEVENLABS_SPEED, min(MAX_ELEVENLABS_SPEED, speech_rate))
        return VoiceSettings(
            stability=0.70,
            similarity_boost=0.82,
            style=0.05,
            use_speaker_boost=True,
            speed=clamped_speed,
        )

    def build_cache_key(
        self,
        *,
        model_id: str,
        voice_id: str,
        text: str,
        speech_rate: float | None = None,
    ) -> str:
        """Chave canônica `${model_id}|${voice_id}|${texto_normalizado}` (+ perfil/taxa)."""
        normalized = normalize_tts_text(text)
        base_key = f"{model_id}|{voice_id}|{VOICE_TUNING_TAG}|{normalized}"
        resolved_rate = self._resolve_speed(speech_rate)
        if abs(resolved_rate - self._default_speech_rate) > 0.001:
            return f"{base_key}|speed={resolved_rate:.2f}"
        return base_key

    def _cache_file_path(self, cache_key: str) -> Path | None:
        if self._cache_dir is None:
            return None
        digest = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()
        return self._cache_dir / f"{digest}.mp3"

    @staticmethod
    def _read_file_sync(path: Path) -> bytes | None:
        try:
            if path.is_file():
                data = path.read_bytes()
                return data if data else None
        except OSError:
            return None
        return None

    @staticmethod
    def _write_file_atomic_sync(path: Path, data: bytes) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = path.with_suffix(f".{os.getpid()}.tmp")
            tmp_path.write_bytes(data)
            os.replace(tmp_path, path)
        except OSError as exc:
            logger.debug("Não foi possível gravar cache de áudio em disco (%s): %s", path, exc)

    async def _get_cached_audio(
        self,
        *,
        voice_id: str | None,
        text: str,
        speech_rate: float,
    ) -> tuple[bytes, str, str] | None:
        """Procura MP3 já sintetizado em `.cache/audio/` seguindo a ordem de prioridade."""
        if self._cache_dir is None:
            return None

        for candidate_voice in self._candidate_voices(voice_id):
            for model_id in self._candidate_models():
                key = self.build_cache_key(
                    model_id=model_id,
                    voice_id=candidate_voice,
                    text=text,
                    speech_rate=speech_rate,
                )
                path = self._cache_file_path(key)
                if path is None:
                    continue
                cached_bytes = await asyncio.to_thread(self._read_file_sync, path)
                if cached_bytes:
                    self._last_used_model = model_id
                    self._last_used_voice = candidate_voice
                    return cached_bytes, model_id, candidate_voice
        return None

    async def _store_cached_audio(
        self,
        *,
        model_id: str,
        voice_id: str,
        text: str,
        speech_rate: float,
        audio_bytes: bytes,
    ) -> None:
        if self._cache_dir is None or not audio_bytes:
            return
        key = self.build_cache_key(
            model_id=model_id,
            voice_id=voice_id,
            text=text,
            speech_rate=speech_rate,
        )
        path = self._cache_file_path(key)
        if path is not None:
            await asyncio.to_thread(self._write_file_atomic_sync, path, audio_bytes)

    def _convert_kwargs(
        self,
        *,
        voice_id: str,
        text: str,
        model_id: str,
        voice_settings: VoiceSettings,
        isolated_letter: bool = False,
    ) -> dict[str, object]:
        spoken_text = prepare_ptbr_speech_text(text)
        kwargs: dict[str, object] = {
            "voice_id": voice_id,
            "text": spoken_text,
            "model_id": model_id,
            "output_format": self._output_format,
            "voice_settings": voice_settings,
            "apply_text_normalization": "on",
            "previous_text": (
                PTBR_LETTER_CONTEXT_PRIME if isolated_letter else PTBR_CONTEXT_PRIME
            ),
        }
        if isolated_letter:
            kwargs["next_text"] = PTBR_LETTER_NEXT_PRIME
        if model_id in LANGUAGE_CODE_MODELS:
            kwargs["language_code"] = "pt"
        return kwargs

    async def stream(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speech_rate: float = DEFAULT_SPEECH_RATE,
    ) -> AsyncIterator[bytes]:
        """Faz streaming de chunks MP3 (priorizando cache em disco e cascata v4 Turbo -> Flash)."""
        isolated_letter = is_isolated_letter_utterance(text)
        resolved_speed = 1.0 if isolated_letter else self._resolve_speed(speech_rate)

        cached = await self._get_cached_audio(
            voice_id=voice_id,
            text=text,
            speech_rate=resolved_speed,
        )
        if cached is not None:
            cached_bytes, _, _ = cached
            for idx in range(0, len(cached_bytes), STREAM_CHUNK_SIZE):
                yield cached_bytes[idx : idx + STREAM_CHUNK_SIZE]
            return

        voice_settings = self._build_voice_settings(
            resolved_speed, isolated_letter=isolated_letter
        )
        last_error: Exception | None = None

        for candidate_voice in self._candidate_voices(voice_id):
            for model_id in self._candidate_models():
                yielded_any = False
                collected: list[bytes] = []
                try:
                    kwargs = self._convert_kwargs(
                        voice_id=candidate_voice,
                        text=text,
                        model_id=model_id,
                        voice_settings=voice_settings,
                        isolated_letter=isolated_letter,
                    )
                    audio_stream = self._client.text_to_speech.convert(**kwargs)  # type: ignore[arg-type]
                    async for chunk in audio_stream:
                        if isinstance(chunk, bytes) and chunk:
                            if not yielded_any:
                                self._last_used_model = model_id
                                self._last_used_voice = candidate_voice
                            yielded_any = True
                            collected.append(chunk)
                            yield chunk
                    if yielded_any:
                        await self._store_cached_audio(
                            model_id=model_id,
                            voice_id=candidate_voice,
                            text=text,
                            speech_rate=resolved_speed,
                            audio_bytes=b"".join(collected),
                        )
                        return
                except Exception as exc:
                    last_error = exc
                    if yielded_any:
                        raise AdapterExecutionError(
                            f"Streaming interrompido na ElevenLabs ({model_id}): {exc}"
                        ) from exc

                    if _is_non_retryable_account_error(exc):
                        raise AdapterExecutionError(
                            f"Conta ElevenLabs sem cota ou não autorizada: {exc}"
                        ) from exc

                    if _is_paid_plan_voice_error(exc):
                        self._paid_blocked_voices.add(candidate_voice)
                        logger.warning(
                            "Voz '%s' exige plano pago na ElevenLabs (HTTP 402); "
                            "ativando voz neural compatível com plano gratuito (%s).",
                            candidate_voice,
                            self._fallback_voice_id,
                        )
                        break

                    logger.warning(
                        "Modelo ElevenLabs '%s' falhou para voz '%s'; "
                        "aplicando fallback em cascata: %s",
                        model_id,
                        candidate_voice,
                        exc,
                    )

        raise AdapterExecutionError(
            f"Falha ao sintetizar áudio na ElevenLabs: {last_error}"
        ) from last_error

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speech_rate: float = DEFAULT_SPEECH_RATE,
    ) -> TTSSynthesisResult:
        """Sintetiza (ou lê do cache em disco) o MP3 completo para entrega via audio_url/base64."""
        isolated_letter = is_isolated_letter_utterance(text)
        resolved_speed = 1.0 if isolated_letter else self._resolve_speed(speech_rate)
        cached = await self._get_cached_audio(
            voice_id=voice_id,
            text=text,
            speech_rate=resolved_speed,
        )
        if cached is not None:
            cached_bytes, cached_model, cached_voice = cached
            return TTSSynthesisResult(
                audio_bytes=cached_bytes,
                mime_type=self.mime_type,
                voice_id=cached_voice,
                provider=f"elevenlabs:{cached_model}:disk-cache",
            )

        chunks: list[bytes] = []
        async for chunk in self.stream(
            text,
            voice_id=voice_id,
            speech_rate=resolved_speed,
        ):
            chunks.append(chunk)

        return TTSSynthesisResult(
            audio_bytes=b"".join(chunks),
            mime_type=self.mime_type,
            voice_id=self._last_used_voice,
            provider=f"elevenlabs:{self._last_used_model}",
        )
