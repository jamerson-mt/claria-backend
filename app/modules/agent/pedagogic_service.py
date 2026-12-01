"""Serviço de orquestração pedagógica EJA que integra calibragem, MAPE-K e adapters de IA."""

import base64
import logging
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.interfaces import (
    AdapterExecutionError,
    AIAdapterBundle,
    LLMGenerationRequest,
)
from app.modules.agent.mapek_engine import MAPEKEngine, MAPEKResult
from app.modules.agent.models import (
    AgentMessage,
    AgentSession,
    StudentAdaptiveProfile,
    TelemetryEventRecord,
)
from app.modules.agent.moderation import (
    BLOCKED_FRIENDLY_MESSAGE,
    validate_alphabet_lexical,
)
from app.modules.agent.prompts import (
    PROMPT_VERSION,
    build_system_instruction,
    build_user_turn_prompt,
)
from app.modules.agent.schemas import (
    AgentInteractionResponse,
    AgentInteractRequest,
    AlphabetSafetyJudge,
    AlphabetSpellingLetter,
    AlphabetValidateRequest,
    AlphabetValidateResponse,
    CalibrationRequest,
    CalibrationResponse,
    FrontendAction,
    FrontendActionType,
    InputModality,
    InteractionMode,
    LiteracyLevel,
    PedagogicMetadata,
    PedagogicStrategy,
    ProactiveIntervention,
    SpeakRequest,
    SpeechPayload,
    StructuredLLMOutput,
    StudentProfileResponse,
    TelemetryBatchRequest,
    TelemetryEventInput,
    TelemetryResponse,
    UIAdaptations,
    UIContext,
    VoiceInteractPayload,
)

logger = logging.getLogger(__name__)

_IRREVERSIBLE_ACTIONS = frozenset(
    {FrontendActionType.SUBMIT_ANSWER, FrontendActionType.EXIT_ACTIVITY}
)

_MODERATION_CACHE_MAX = 512
_moderation_cache: OrderedDict[str, bool] = OrderedDict()
_moderation_cache_lock = threading.Lock()

_ALPHABET_MODERATION_SYSTEM_PROMPT = (
    "Você é o moderador pedagógico da ClarIA, uma plataforma escolar brasileira de "
    "alfabetização (EJA e ensino básico). Avalie se o termo digitado pelo estudante "
    "pode ser exibido, soletrado e pronunciado em sala de aula.\n"
    "BLOQUEIE (allowed=false) se for: palavrão, xingamento chulo, gíria obscena, "
    "conteúdo sexual explícito ou pornográfico, droga ilícita ou tráfico, crime, "
    "violência grave, autolesão/suicídio, abuso ou discurso de ódio/racismo/preconceito.\n"
    "PERMITA (allowed=true) palavras comuns do cotidiano, nomes próprios comuns, "
    "alimentos, objetos domésticos, profissões, lugares, sentimentos e termos escolares.\n"
    "Responda apenas no schema JSON solicitado."
)


@dataclass(slots=True)
class CachedAudio:
    """Áudio TTS armazenado temporariamente para streaming direto em ExoPlayer/AVPlayer."""

    audio_bytes: bytes
    mime_type: str
    expires_at: float


class InMemoryAudioCache:
    """Cache leve com TTL e deduplicação por conteúdo para servir speech.audio_url ao app."""

    def __init__(self, *, ttl_seconds: float = 600.0, max_entries: int = 128) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._entries: OrderedDict[str, CachedAudio] = OrderedDict()
        self._key_to_id: dict[str, str] = {}
        self._id_to_key: dict[str, str] = {}
        self._lock = threading.Lock()

    def get_by_key(self, cache_key: str) -> tuple[str, CachedAudio] | None:
        """Retorna (audio_id, entry) caso o mesmo texto/voz já esteja sintetizado em cache."""
        now = time.monotonic()
        with self._lock:
            audio_id = self._key_to_id.get(cache_key)
            if not audio_id:
                return None
            entry = self._entries.get(audio_id)
            if entry is None or entry.expires_at <= now:
                self._remove_locked(audio_id)
                return None
            self._entries.move_to_end(audio_id)
            return audio_id, entry

    def put(
        self,
        audio_bytes: bytes,
        mime_type: str,
        *,
        cache_key: str | None = None,
    ) -> str:
        """Armazena um áudio sintetizado e retorna seu identificador único."""
        now = time.monotonic()
        audio_id = str(uuid.uuid4())
        with self._lock:
            self._prune_expired_locked(now)
            if cache_key and cache_key in self._key_to_id:
                old_id = self._key_to_id[cache_key]
                self._remove_locked(old_id)
            self._entries[audio_id] = CachedAudio(
                audio_bytes=audio_bytes,
                mime_type=mime_type,
                expires_at=now + self._ttl_seconds,
            )
            if cache_key:
                self._key_to_id[cache_key] = audio_id
                self._id_to_key[audio_id] = cache_key
            while len(self._entries) > self._max_entries:
                evicted_id, _ = self._entries.popitem(last=False)
                evicted_key = self._id_to_key.pop(evicted_id, None)
                if evicted_key:
                    self._key_to_id.pop(evicted_key, None)
        return audio_id

    def get(self, audio_id: str) -> CachedAudio | None:
        """Recupera o áudio se existir e não estiver expirado."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(audio_id)
            if entry is None:
                return None
            if entry.expires_at <= now:
                self._remove_locked(audio_id)
                return None
            self._entries.move_to_end(audio_id)
            return entry

    def clear(self) -> None:
        """Limpa todas as entradas em memória."""
        with self._lock:
            self._entries.clear()
            self._key_to_id.clear()
            self._id_to_key.clear()

    def _remove_locked(self, audio_id: str) -> None:
        self._entries.pop(audio_id, None)
        key = self._id_to_key.pop(audio_id, None)
        if key:
            self._key_to_id.pop(key, None)

    def _prune_expired_locked(self, now: float) -> None:
        expired_keys = [key for key, item in self._entries.items() if item.expires_at <= now]
        for audio_id in expired_keys:
            self._remove_locked(audio_id)


_default_audio_cache = InMemoryAudioCache()


def get_audio_cache() -> InMemoryAudioCache:
    """Retorna o cache global de áudios TTS para entrega via GET /audio/{audio_id}."""
    return _default_audio_cache


class PedagogicService:
    """Orquestrador principal do domínio Agent, desacoplado de SDKs concretos de IA."""

    def __init__(
        self,
        db: AsyncSession,
        adapters: AIAdapterBundle,
        mapek_engine: MAPEKEngine | None = None,
        audio_cache: InMemoryAudioCache | None = None,
    ) -> None:
        self._db = db
        self._adapters = adapters
        self._mapek = mapek_engine or MAPEKEngine()
        self._audio_cache = audio_cache or get_audio_cache()

    def get_cached_audio(self, audio_id: str) -> CachedAudio | None:
        """Obtém um áudio sintetizado recentemente para reprodução direta no app nativo."""
        return self._audio_cache.get(audio_id)

    @property
    def tts_mime_type(self) -> str:
        """MIME type retornado pelo adapter de TTS ativo."""
        return self._adapters.tts.mime_type

    async def calibrate_student(self, request: CalibrationRequest) -> CalibrationResponse:
        """Cria ou recalibra o perfil adaptativo inicial do estudante na EJA."""
        profile = await self._get_or_create_profile(request.student_id)
        mapek_result = self._mapek.initialize_from_calibration(profile, request)
        await self._db.commit()
        await self._db.refresh(profile)

        welcome = self._build_welcome_message(mapek_result.ui_adaptations)
        should_speak = (
            False
            if request.auto_read_aloud is False
            else (
                mapek_result.ui_adaptations.auto_read_aloud
                or mapek_result.ui_adaptations.interaction_mode != InteractionMode.TRADICIONAL
            )
        )
        speech, tts_provider = await self._build_speech_payload(
            text=welcome,
            should_speak=should_speak,
            speech_rate=mapek_result.ui_adaptations.speech_rate,
            include_audio=request.include_audio,
            inline_audio_base64=request.inline_audio_base64,
        )

        return CalibrationResponse(
            student_id=profile.student_id,
            calibration_completed=profile.calibration_completed,
            welcome_message=welcome,
            ui_adaptations=mapek_result.ui_adaptations,
            speech=speech,
            pedagogic_metadata=PedagogicMetadata(
                prompt_version=PROMPT_VERSION,
                scaffolding_level=mapek_result.ui_adaptations.scaffolding_level,
                pedagogic_strategy=mapek_result.pedagogic_strategy,
                detected_symptoms=mapek_result.detected_symptoms,
                adaptation_reasons=mapek_result.adaptation_reasons,
                tts_provider=tts_provider,
            ),
        )

    async def get_student_profile(self, student_id: str) -> StudentProfileResponse | None:
        """Consulta o estado persistido da base de conhecimento MAPE-K do estudante."""
        result = await self._db.execute(
            select(StudentAdaptiveProfile).where(
                StudentAdaptiveProfile.student_id == student_id
            )
        )
        profile = result.scalar_one_or_none()
        if profile is None:
            return None

        return StudentProfileResponse(
            student_id=profile.student_id,
            literacy_level=LiteracyLevel(profile.literacy_level),
            preferred_modality=InteractionMode(profile.preferred_modality),
            calibration_completed=profile.calibration_completed,
            learning_goal=profile.learning_goal,
            consecutive_errors=profile.consecutive_errors,
            consecutive_successes=profile.consecutive_successes,
            recent_misclick_count=profile.recent_misclick_count,
            recent_audio_replay_count=profile.recent_audio_replay_count,
            avg_response_time_ms=profile.avg_response_time_ms,
            ui_adaptations=self._mapek.to_ui_adaptations(profile),
            pedagogic_strategy=PedagogicStrategy(profile.pedagogic_strategy),
            updated_at=profile.updated_at,
        )

    async def process_telemetry(self, request: TelemetryBatchRequest) -> TelemetryResponse:
        """Processa telemetria comportamental no MAPE-K e dispara intervenção se necessário."""
        profile = await self._get_or_create_profile(request.student_id)
        mapek_result = self._mapek.run_cycle(profile, request.events)
        self._record_telemetry(
            student_id=request.student_id,
            session_id=request.session_id,
            events=request.events,
            mapek_result=mapek_result,
        )
        await self._db.commit()

        proactive: ProactiveIntervention | None = None
        if mapek_result.needs_proactive_intervention:
            proactive = await self._build_proactive_intervention(
                mapek_result=mapek_result,
                ui_context=request.ui_context,
                include_audio=request.include_audio,
                inline_audio_base64=request.inline_audio_base64,
            )

        return TelemetryResponse(
            student_id=profile.student_id,
            adapted=mapek_result.adapted,
            detected_symptoms=mapek_result.detected_symptoms,
            adaptation_reasons=mapek_result.adaptation_reasons,
            ui_adaptations=mapek_result.ui_adaptations,
            pedagogic_strategy=mapek_result.pedagogic_strategy,
            proactive_intervention=proactive,
        )

    async def interact_text(
        self,
        request: AgentInteractRequest,
        *,
        input_modality: InputModality = InputModality.TEXT,
        transcript: str | None = None,
        transcript_confidence: float | None = None,
        stt_provider: str | None = None,
    ) -> AgentInteractionResponse:
        """Executa um turno completo (MAPE-K + Gemini Structured Output + ações + TTS)."""
        profile = await self._get_or_create_profile(request.student_id)
        session = await self._get_or_create_session(
            student_id=request.student_id,
            session_id=request.session_id,
            subject_context=request.subject_context,
        )

        mapek_result = self._mapek.run_cycle(profile, request.telemetry)
        if request.telemetry:
            self._record_telemetry(
                student_id=request.student_id,
                session_id=session.id,
                events=request.telemetry,
                mapek_result=mapek_result,
            )

        adaptations = mapek_result.ui_adaptations
        strategy = mapek_result.pedagogic_strategy

        # Libera qualquer lock de escrita no SQLite antes das chamadas externas (Gemini/ElevenLabs)
        await self._db.commit()

        extra = request.ui_context.extra if request.ui_context else {}
        profile_meta = profile.metadata_json or {}
        audience_profile = str(
            extra.get("audience_profile")
            or profile_meta.get("audience_profile")
            or "eja"
        )
        age_group_raw = extra.get("age_group") or profile_meta.get("age_group")
        age_group = str(age_group_raw) if age_group_raw else None
        raw_difficulties = extra.get("difficulties") or profile_meta.get("difficulties")
        difficulties = (
            [str(item) for item in raw_difficulties if str(item).strip()]
            if isinstance(raw_difficulties, list)
            else None
        )

        system_instruction = build_system_instruction(
            adaptations=adaptations,
            strategy=strategy,
            literacy_level=LiteracyLevel(profile.literacy_level),
            learning_goal=profile.learning_goal,
            input_modality=input_modality,
            audience_profile=audience_profile,
            age_group=age_group,
            difficulties=difficulties,
        )
        user_prompt = build_user_turn_prompt(
            student_message=request.message,
            ui_context=request.ui_context,
            input_modality=input_modality,
            detected_symptoms=mapek_result.detected_symptoms,
        )

        llm_request = LLMGenerationRequest(
            system_instruction=system_instruction,
            user_input=user_prompt,
            response_schema=StructuredLLMOutput,
            previous_interaction_id=session.last_llm_interaction_id,
            temperature=0.35,
            context={
                "student_message": request.message,
                "ui_context": (
                    request.ui_context.model_dump(mode="json") if request.ui_context else {}
                ),
                "scaffolding_level": adaptations.scaffolding_level,
                "auto_read_aloud": adaptations.auto_read_aloud,
                "auto_listen_after_speech": adaptations.auto_listen_after_speech,
                "input_modality": input_modality.value,
            },
        )

        llm_result = await self._adapters.llm.generate_structured(llm_request)
        structured = llm_result.parsed

        evaluated_transcript = (
            (structured.corrected_transcript or "").strip() or None
            if input_modality == InputModality.VOICE
            else None
        )
        final_transcript = evaluated_transcript or transcript

        raw_actions = [item.to_frontend_action() for item in structured.frontend_actions]
        sanitized_actions = self._sanitize_frontend_actions(
            actions=raw_actions,
            ui_context=request.ui_context,
            auto_listen_after_speech=adaptations.auto_listen_after_speech,
        )

        # Guarda server-side de moderação para palavras/letras enviadas em ACTIVITY_ACTION
        assistant_message = structured.assistant_message
        speech_text = structured.speech_text.strip() or structured.assistant_message.strip()
        sanitized_actions, moderated_block = self._moderate_activity_actions(
            actions=sanitized_actions,
            ui_context=request.ui_context,
        )
        if moderated_block:
            assistant_message = BLOCKED_FRIENDLY_MESSAGE
            speech_text = BLOCKED_FRIENDLY_MESSAGE

        should_speak = (
            structured.should_speak
            or adaptations.auto_read_aloud
            or input_modality == InputModality.VOICE
        )
        speech, tts_provider = await self._build_speech_payload(
            text=speech_text,
            should_speak=should_speak,
            speech_rate=adaptations.speech_rate,
            include_audio=request.include_audio,
            inline_audio_base64=request.inline_audio_base64,
        )

        # Persiste turno do estudante e resposta do agente
        if llm_result.interaction_id:
            session.last_llm_interaction_id = llm_result.interaction_id

        self._db.add(
            AgentMessage(
                session_id=session.id,
                role="student",
                input_modality=input_modality.value,
                content_text=final_transcript or request.message,
                transcript=final_transcript,
            )
        )
        self._db.add(
            AgentMessage(
                session_id=session.id,
                role="assistant",
                input_modality=input_modality.value,
                content_text=assistant_message,
                ui_adaptations_json=adaptations.model_dump(mode="json"),
                frontend_actions_json=[
                    action.model_dump(mode="json") for action in sanitized_actions
                ],
                speech_text=speech.text,
            )
        )
        await self._db.commit()

        return AgentInteractionResponse(
            session_id=session.id,
            interaction_id=llm_result.interaction_id,
            input_modality=input_modality,
            transcript=final_transcript,
            raw_transcript=transcript,
            corrected_transcript=evaluated_transcript,
            transcript_confidence=transcript_confidence,
            assistant_message=assistant_message,
            ui_adaptations=adaptations,
            frontend_actions=sanitized_actions,
            speech=speech,
            pedagogic_metadata=PedagogicMetadata(
                prompt_version=PROMPT_VERSION,
                scaffolding_level=adaptations.scaffolding_level,
                pedagogic_strategy=strategy,
                detected_symptoms=mapek_result.detected_symptoms,
                adaptation_reasons=mapek_result.adaptation_reasons,
                llm_provider=llm_result.provider,
                stt_provider=stt_provider,
                tts_provider=tts_provider,
            ),
        )

    async def interact_voice(
        self,
        *,
        audio_bytes: bytes,
        filename: str,
        payload: VoiceInteractPayload,
        content_type: str | None = None,
    ) -> AgentInteractionResponse:
        """Transcreve áudio via Whisper local e executa o turno pedagógico + ações na UI."""
        stt_result = await self._adapters.stt.transcribe(
            audio_bytes,
            filename=filename,
            content_type=content_type,
            language=payload.language,
        )

        if not stt_result.text.strip():
            profile = await self._get_or_create_profile(payload.student_id)
            session = await self._get_or_create_session(
                student_id=payload.student_id,
                session_id=payload.session_id,
                subject_context=payload.subject_context,
            )
            adaptations = self._mapek.to_ui_adaptations(profile)
            retry_text = (
                "Não consegui ouvir com clareza. Pode falar novamente bem perto do microfone?"
            )
            speech, tts_provider = await self._build_speech_payload(
                text=retry_text,
                should_speak=True,
                speech_rate=adaptations.speech_rate,
                include_audio=payload.include_audio,
                inline_audio_base64=payload.inline_audio_base64,
            )
            actions = self._sanitize_frontend_actions(
                actions=[
                    FrontendAction(
                        type=FrontendActionType.TOGGLE_MIC,
                        params={"listening": True, "after_speech": True},
                        requires_confirmation=False,
                        confidence=1.0,
                    )
                ],
                ui_context=payload.ui_context,
                auto_listen_after_speech=adaptations.auto_listen_after_speech,
            )
            await self._db.commit()
            return AgentInteractionResponse(
                session_id=session.id,
                interaction_id=None,
                input_modality=InputModality.VOICE,
                transcript="",
                transcript_confidence=stt_result.confidence,
                assistant_message=retry_text,
                ui_adaptations=adaptations,
                frontend_actions=actions,
                speech=speech,
                pedagogic_metadata=PedagogicMetadata(
                    prompt_version=PROMPT_VERSION,
                    scaffolding_level=adaptations.scaffolding_level,
                    pedagogic_strategy=PedagogicStrategy(profile.pedagogic_strategy),
                    detected_symptoms=[],
                    adaptation_reasons=["Áudio vazio ou inaudível; repetição solicitada."],
                    stt_provider=stt_result.provider,
                    tts_provider=tts_provider,
                ),
            )

        text_request = AgentInteractRequest(
            student_id=payload.student_id,
            session_id=payload.session_id,
            message=stt_result.text,
            ui_context=payload.ui_context,
            telemetry=payload.telemetry,
            subject_context=payload.subject_context,
            include_audio=payload.include_audio,
            inline_audio_base64=payload.inline_audio_base64,
        )
        return await self.interact_text(
            text_request,
            input_modality=InputModality.VOICE,
            transcript=stt_result.text,
            transcript_confidence=stt_result.confidence,
            stt_provider=stt_result.provider,
        )

    async def prepare_speech(self, request: SpeakRequest) -> SpeechPayload:
        """Sintetiza (ou reaproveita do cache) áudio no backend e devolve audio_url pronto."""
        speech_rate = request.speech_rate
        if speech_rate is None and request.student_id:
            profile_result = await self._db.execute(
                select(StudentAdaptiveProfile).where(
                    StudentAdaptiveProfile.student_id == request.student_id
                )
            )
            profile = profile_result.scalar_one_or_none()
            if profile is not None:
                speech_rate = profile.speech_rate

        resolved_rate = round(speech_rate if speech_rate is not None else 0.96, 2)
        speech, _ = await self._build_speech_payload(
            text=request.text.strip(),
            should_speak=True,
            speech_rate=resolved_rate,
            include_audio=True,
            inline_audio_base64=False,
            voice_id=request.voice_id,
        )
        return speech

    async def validate_alphabet_input(
        self, request: AlphabetValidateRequest
    ) -> AlphabetValidateResponse:
        """Modera e prepara uma letra ou palavra personalizada para ouvir e soletrar."""
        lexical = validate_alphabet_lexical(request.text)
        if not lexical.allowed:
            return AlphabetValidateResponse(
                allowed=False,
                kind="invalid",
                normalized_text="",
                display_text="",
                phonetic_letter=None,
                spelling=[],
                reason_code=lexical.reason_code,
                message=lexical.message,
            )

        # Segunda camada semântica via LLM (quando Gemini real está ativo) para gírias/ofensas novas
        if lexical.needs_semantic_check and not self._adapters.is_mock:
            cache_key = lexical.normalized_text
            cached_allowed: bool | None = None
            with _moderation_cache_lock:
                if cache_key in _moderation_cache:
                    _moderation_cache.move_to_end(cache_key)
                    cached_allowed = _moderation_cache[cache_key]

            if cached_allowed is None:
                try:
                    llm_result = await self._adapters.llm.generate_structured(
                        LLMGenerationRequest(
                            system_instruction=_ALPHABET_MODERATION_SYSTEM_PROMPT,
                            user_input=f'Termo digitado pelo aluno: "{lexical.display_text}"',
                            response_schema=AlphabetSafetyJudge,
                            temperature=0.0,
                            context={"task": "alphabet_moderation", "term": lexical.display_text},
                        )
                    )
                    cached_allowed = bool(llm_result.parsed.allowed)
                    with _moderation_cache_lock:
                        _moderation_cache[cache_key] = cached_allowed
                        _moderation_cache.move_to_end(cache_key)
                        while len(_moderation_cache) > _MODERATION_CACHE_MAX:
                            _moderation_cache.popitem(last=False)
                except Exception:
                    logger.warning(
                        "Moderação semântica via LLM indisponível para '%s'; "
                        "mantendo resultado do filtro lexical.",
                        lexical.normalized_text,
                        exc_info=True,
                    )
                    cached_allowed = True

            if not cached_allowed:
                return AlphabetValidateResponse(
                    allowed=False,
                    kind="invalid",
                    normalized_text="",
                    display_text="",
                    phonetic_letter=None,
                    spelling=[],
                    reason_code="blocked_content",
                    message=BLOCKED_FRIENDLY_MESSAGE,
                )

        return AlphabetValidateResponse(
            allowed=True,
            kind=lexical.kind,
            normalized_text=lexical.normalized_text,
            display_text=lexical.display_text,
            phonetic_letter=lexical.phonetic_letter,
            spelling=[
                AlphabetSpellingLetter(
                    char=item.char,
                    display=item.display,
                    phonetic=item.phonetic,
                    is_letter=item.is_letter,
                )
                for item in lexical.spelling
            ],
            reason_code=None,
            message=None,
        )

    async def stream_speech(self, request: SpeakRequest) -> AsyncIterator[bytes]:
        """Faz streaming seguro do TTS no backend usando a taxa calibrada do estudante."""
        speech_rate = request.speech_rate
        if speech_rate is None and request.student_id:
            profile_result = await self._db.execute(
                select(StudentAdaptiveProfile).where(
                    StudentAdaptiveProfile.student_id == request.student_id
                )
            )
            profile = profile_result.scalar_one_or_none()
            if profile is not None:
                speech_rate = profile.speech_rate

        resolved_rate = speech_rate if speech_rate is not None else 1.0
        async for chunk in self._adapters.tts.stream(
            request.text,
            voice_id=request.voice_id,
            speech_rate=resolved_rate,
        ):
            yield chunk

    async def _get_or_create_profile(self, student_id: str) -> StudentAdaptiveProfile:
        result = await self._db.execute(
            select(StudentAdaptiveProfile).where(
                StudentAdaptiveProfile.student_id == student_id
            )
        )
        profile = result.scalar_one_or_none()
        if profile is None:
            profile = StudentAdaptiveProfile(student_id=student_id)
            self._db.add(profile)
            await self._db.flush()
        return profile

    async def _get_or_create_session(
        self,
        *,
        student_id: str,
        session_id: str | None,
        subject_context: str | None,
    ) -> AgentSession:
        if session_id:
            result = await self._db.execute(
                select(AgentSession).where(
                    AgentSession.id == session_id,
                    AgentSession.student_id == student_id,
                )
            )
            existing = result.scalar_one_or_none()
            if existing is not None:
                if subject_context:
                    existing.subject_context = subject_context
                return existing

        session = AgentSession(student_id=student_id, subject_context=subject_context)
        self._db.add(session)
        await self._db.flush()
        return session

    def _record_telemetry(
        self,
        *,
        student_id: str,
        session_id: str | None,
        events: list[TelemetryEventInput],
        mapek_result: MAPEKResult,
    ) -> None:
        for event in events:
            self._db.add(
                TelemetryEventRecord(
                    student_id=student_id,
                    session_id=session_id,
                    event_type=event.event_type.value,
                    payload_json=event.model_dump(mode="json", exclude_none=True),
                    symptoms_json=mapek_result.detected_symptoms,
                    adaptation_applied=mapek_result.adapted,
                    reasons_json=mapek_result.adaptation_reasons,
                )
            )

    async def _build_speech_payload(
        self,
        *,
        text: str,
        should_speak: bool,
        speech_rate: float,
        include_audio: bool,
        inline_audio_base64: bool = True,
        voice_id: str | None = None,
    ) -> tuple[SpeechPayload, str | None]:
        """Monta o objeto speech com audio_url para ExoPlayer/AVPlayer e base64 opcional."""
        audio_base64: str | None = None
        audio_url: str | None = None
        audio_mime_type: str | None = None
        resolved_voice_id: str | None = voice_id
        tts_provider: str | None = None

        if should_speak and include_audio and text.strip():
            normalized_text = text.strip()
            cache_key = f"{voice_id or 'default'}|{speech_rate:.2f}|{normalized_text}"
            cached_hit = self._audio_cache.get_by_key(cache_key)
            if cached_hit is not None:
                audio_id, cached_entry = cached_hit
                audio_url = f"/api/v1/agent/audio/{audio_id}"
                audio_mime_type = cached_entry.mime_type
                if inline_audio_base64:
                    audio_base64 = base64.b64encode(cached_entry.audio_bytes).decode("ascii")
                tts_provider = "cache"
            else:
                try:
                    tts_result = await self._adapters.tts.synthesize(
                        normalized_text,
                        voice_id=voice_id,
                        speech_rate=speech_rate,
                    )
                    audio_id = self._audio_cache.put(
                        tts_result.audio_bytes,
                        tts_result.mime_type,
                        cache_key=cache_key,
                    )
                    audio_url = f"/api/v1/agent/audio/{audio_id}"
                    if inline_audio_base64:
                        audio_base64 = base64.b64encode(tts_result.audio_bytes).decode("ascii")
                    audio_mime_type = tts_result.mime_type
                    resolved_voice_id = tts_result.voice_id
                    tts_provider = tts_result.provider
                except AdapterExecutionError as exc:
                    logger.warning("Fallback de TTS ativado (mantendo speech.text): %s", exc)

        return (
            SpeechPayload(
                should_speak=should_speak,
                text=text,
                rate=round(speech_rate, 2),
                voice_id=resolved_voice_id,
                audio_mime_type=audio_mime_type,
                audio_url=audio_url,
                audio_base64=audio_base64,
            ),
            tts_provider,
        )

    async def _build_proactive_intervention(
        self,
        *,
        mapek_result: MAPEKResult,
        ui_context: UIContext | None,
        include_audio: bool,
        inline_audio_base64: bool = True,
    ) -> ProactiveIntervention:
        """Gera intervenção acolhedora automática quando o MAPE-K detecta barreira ativa."""
        adaptations = mapek_result.ui_adaptations
        trigger = mapek_result.proactive_trigger
        raw_actions: list[FrontendAction] = []

        if trigger == "motor_or_ui_friction":
            message = (
                "Aumentei o tamanho das letras e deixei a tela mais limpa para facilitar. "
                "Se preferir, você pode responder falando pelo botão do microfone."
            )
            raw_actions.append(
                FrontendAction(
                    type=FrontendActionType.HIGHLIGHT_ELEMENT,
                    target_id="voice_input_button",
                    params={},
                    requires_confirmation=False,
                    confidence=1.0,
                )
            )
        elif trigger == "inactivity_or_block":
            message = (
                "Percebi que você fez uma pausa. Sem pressa! "
                "Quer que eu leia a atividade em voz alta ou te dê uma dica simples?"
            )
            raw_actions.append(
                FrontendAction(
                    type=FrontendActionType.REQUEST_HINT,
                    target_id=ui_context.question_id if ui_context else None,
                    params={},
                    requires_confirmation=False,
                    confidence=0.95,
                )
            )
        else:
            message = (
                "Tudo bem errar, faz parte do aprendizado. "
                "Vamos fazer juntos, um passo curto de cada vez!"
            )
            raw_actions.append(
                FrontendAction(
                    type=FrontendActionType.REQUEST_HINT,
                    target_id=ui_context.question_id if ui_context else None,
                    params={},
                    requires_confirmation=False,
                    confidence=0.95,
                )
            )

        sanitized = self._sanitize_frontend_actions(
            actions=raw_actions,
            ui_context=ui_context,
            auto_listen_after_speech=adaptations.auto_listen_after_speech,
        )
        speech, _ = await self._build_speech_payload(
            text=message,
            should_speak=True,
            speech_rate=adaptations.speech_rate,
            include_audio=include_audio,
            inline_audio_base64=inline_audio_base64,
        )
        return ProactiveIntervention(
            message=message,
            speech=speech,
            frontend_actions=sanitized,
        )

    @staticmethod
    def _sanitize_frontend_actions(
        *,
        actions: list[FrontendAction],
        ui_context: UIContext | None,
        auto_listen_after_speech: bool,
    ) -> list[FrontendAction]:
        """Valida ações contra ui_context e reforça segurança contra alucinações do LLM."""
        allowed_actions = (
            set(ui_context.available_actions)
            if ui_context and ui_context.available_actions
            else None
        )
        valid_option_ids = (
            {opt.id for opt in ui_context.available_options}
            if ui_context and ui_context.available_options
            else None
        )

        sanitized: list[FrontendAction] = []
        seen_toggle_mic = False

        for action in actions:
            if allowed_actions is not None and action.type not in allowed_actions:
                continue

            if (
                action.type == FrontendActionType.SELECT_OPTION
                and valid_option_ids is not None
                and action.target_id not in valid_option_ids
            ):
                continue

            requires_confirmation = action.requires_confirmation
            if action.type in _IRREVERSIBLE_ACTIONS and action.confidence < 0.90:
                requires_confirmation = True

            if action.type == FrontendActionType.TOGGLE_MIC:
                seen_toggle_mic = True

            sanitized.append(
                action.model_copy(update={"requires_confirmation": requires_confirmation})
            )

        if (
            auto_listen_after_speech
            and not seen_toggle_mic
            and (allowed_actions is None or FrontendActionType.TOGGLE_MIC in allowed_actions)
        ):
            sanitized.append(
                FrontendAction(
                    type=FrontendActionType.TOGGLE_MIC,
                    target_id=None,
                    params={"listening": True, "after_speech": True},
                    requires_confirmation=False,
                    confidence=1.0,
                )
            )

        return sanitized

    @staticmethod
    def _moderate_activity_actions(
        *,
        actions: list[FrontendAction],
        ui_context: UIContext | None,
    ) -> tuple[list[FrontendAction], bool]:
        """Valida palavras/letras em ACTIVITY_ACTION e evita desvio indevido para Acessibilidade."""
        has_activity_action = any(
            a.type
            in (
                FrontendActionType.ACTIVITY_ACTION,
                FrontendActionType.SELECT_OPTION,
                FrontendActionType.SUBMIT_ANSWER,
                FrontendActionType.NEXT_QUESTION,
                FrontendActionType.PREVIOUS_QUESTION,
                FrontendActionType.REQUEST_HINT,
            )
            for a in actions
        )
        is_activity_screen = ui_context is not None and ui_context.current_screen in (
            "student_alphabet",
            "student_reading",
        )
        is_alphabet_screen = (
            ui_context is not None and ui_context.current_screen == "student_alphabet"
        )

        cleaned: list[FrontendAction] = []
        for action in actions:
            # Se já existe ação da atividade, bloqueia SET_PREFERENCE acidental no mesmo turno
            if (
                is_activity_screen
                and has_activity_action
                and action.type == FrontendActionType.SET_PREFERENCE
            ):
                continue

            if is_alphabet_screen and action.type == FrontendActionType.ACTIVITY_ACTION:
                params = dict(action.params)
                candidate = str(
                    params.get("word") or params.get("text") or params.get("letter") or ""
                ).strip()
                if candidate:
                    mod = validate_alphabet_lexical(candidate)
                    if not mod.allowed:
                        if mod.reason_code == "blocked_content":
                            safe_rest = [
                                item
                                for item in actions
                                if item.type == FrontendActionType.TOGGLE_MIC
                            ]
                            return safe_rest, True
                        continue
                    if params.get("word") is not None:
                        params["word"] = mod.display_text
                    if params.get("text") is not None:
                        params["text"] = mod.display_text
                    if params.get("letter") is not None and mod.kind == "letter":
                        params["letter"] = mod.display_text
                    action = action.model_copy(update={"params": params})

            cleaned.append(action)

        return cleaned, False

    @staticmethod
    def _build_welcome_message(adaptations: UIAdaptations) -> str:
        """Gera mensagem inicial respeitosa e alinhada ao nível calibrado."""
        if adaptations.interaction_mode == InteractionMode.VOZ_PRIMEIRO:
            return (
                "Olá! Eu sou a ClarIA. Deixei tudo pronto para a gente conversar por voz. "
                "Quando eu terminar de falar, pode responder normalmente."
            )
        if adaptations.interaction_mode == InteractionMode.HIBRIDO:
            return (
                "Olá! Eu sou a ClarIA. Preparei a tela com letras maiores e apoio em áudio. "
                "Você pode tocar na tela ou falar comigo quando preferir."
            )
        return (
            "Olá! Eu sou a ClarIA e vou acompanhar seus estudos. "
            "Se precisar de ajuda, leitura em voz alta ou dicas, é só me chamar."
        )
