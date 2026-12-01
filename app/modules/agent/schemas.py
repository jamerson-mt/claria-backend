"""Contratos Pydantic de calibragem, telemetria e respostas pedagógicas do Agente ClarIA."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LiteracyLevel(StrEnum):
    """Nível de leitura e escrita diagnosticado na calibragem da EJA."""

    INICIANTE = "iniciante"
    INTERMEDIARIO = "intermediario"
    AVANCADO = "avancado"


class InteractionMode(StrEnum):
    """Modalidade ativa de interação do estudante com a interface."""

    TRADICIONAL = "tradicional"
    HIBRIDO = "hibrido"
    VOZ_PRIMEIRO = "voz_primeiro"


class TextComplexity(StrEnum):
    """Complexidade textual aplicada às respostas pedagógicas."""

    PADRAO = "padrao"
    SIMPLES = "simples"
    MUITO_SIMPLES = "muito_simples"


class PedagogicStrategy(StrEnum):
    """Estratégia pedagógica escolhida pelo MAPE-K para o momento atual."""

    DIRECT = "direct"
    GUIDED_HINT = "guided_hint"
    STEP_BY_STEP = "step_by_step"
    CONCRETE_EXAMPLE = "concrete_example"


class InputModality(StrEnum):
    """Canal pelo qual o turno atual chegou ao agente."""

    TEXT = "text"
    VOICE = "voice"
    SYSTEM = "system"


class TelemetryEventType(StrEnum):
    """Eventos comportamentais enviados pelo frontend para o ciclo MAPE-K."""

    QUESTION_ANSWERED = "QUESTION_ANSWERED"
    MISCLICK = "MISCLICK"
    AUDIO_REPLAY = "AUDIO_REPLAY"
    SIMPLIFY_REQUESTED = "SIMPLIFY_REQUESTED"
    HELP_REQUESTED = "HELP_REQUESTED"
    INACTIVITY_TIMEOUT = "INACTIVITY_TIMEOUT"
    VOICE_INTERACTION = "VOICE_INTERACTION"
    MODALITY_SWITCH = "MODALITY_SWITCH"


class FrontendActionType(StrEnum):
    """Catálogo fechado de comandos executáveis pelo ActionDispatcher do frontend."""

    SELECT_OPTION = "SELECT_OPTION"
    SUBMIT_ANSWER = "SUBMIT_ANSWER"
    NEXT_QUESTION = "NEXT_QUESTION"
    PREVIOUS_QUESTION = "PREVIOUS_QUESTION"
    REPEAT_AUDIO = "REPEAT_AUDIO"
    REQUEST_HINT = "REQUEST_HINT"
    NAVIGATE = "NAVIGATE"
    SCROLL = "SCROLL"
    HIGHLIGHT_ELEMENT = "HIGHLIGHT_ELEMENT"
    TOGGLE_MIC = "TOGGLE_MIC"
    SET_PREFERENCE = "SET_PREFERENCE"
    ACTIVITY_ACTION = "ACTIVITY_ACTION"
    EXIT_ACTIVITY = "EXIT_ACTIVITY"


class UIOption(BaseModel):
    """Alternativa visível na tela atual enviada pelo frontend."""

    id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=32)
    text: str = Field(default="", max_length=500)


class UIContext(BaseModel):
    """Contexto semântico da tela atual para o agente executar ações sem acoplamento ao DOM."""

    current_screen: str = Field(default="activity_view", max_length=64)
    question_id: str | None = Field(default=None, max_length=128)
    question_prompt: str | None = Field(default=None, max_length=2000)
    available_options: list[UIOption] = Field(default_factory=list)
    available_actions: list[FrontendActionType] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class UIAdaptations(BaseModel):
    """Conjunto de diretrizes de interface e acessibilidade calculadas pelo MAPE-K."""

    interaction_mode: InteractionMode
    scaffolding_level: int = Field(ge=0, le=3)
    font_scale: float = Field(ge=1.0, le=1.6)
    high_contrast: bool
    simplified_layout: bool
    auto_read_aloud: bool
    auto_listen_after_speech: bool
    speech_rate: float = Field(ge=0.75, le=1.25)
    text_complexity: TextComplexity
    show_voice_button: bool = True
    highlight_element_id: str | None = None


class FrontendAction(BaseModel):
    """Ação tipada e validada que o frontend deve executar (ex.: via comando de voz)."""

    type: FrontendActionType
    target_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class LLMActionParams(BaseModel):
    """Parâmetros tipados para Structured Output estrito no Gemini."""

    label: str | None = None
    route: str | None = None
    direction: Literal["up", "down"] | None = None
    listening: bool | None = None
    after_speech: bool | None = None
    selected_option_id: str | None = None
    enabled: bool | None = None
    theme: Literal["light", "dark"] | None = None
    # Parâmetros reutilizáveis para controle dinâmico dentro de atividades (ACTIVITY_ACTION)
    command: str | None = None
    letter: str | None = None
    word: str | None = None
    text: str | None = None
    auto_run: bool | None = None


class LLMFrontendAction(BaseModel):
    """Representação de ação usada no JSON Schema do Structured Output do LLM."""

    type: FrontendActionType
    target_id: str | None = None
    params: LLMActionParams = Field(default_factory=LLMActionParams)
    requires_confirmation: bool = False
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)

    def to_frontend_action(self) -> FrontendAction:
        """Converte para o contrato público FrontendAction removendo campos nulos."""
        clean_params = self.params.model_dump(exclude_none=True)
        return FrontendAction(
            type=self.type,
            target_id=self.target_id,
            params=clean_params,
            requires_confirmation=self.requires_confirmation,
            confidence=self.confidence,
        )


class StructuredLLMOutput(BaseModel):
    """Schema JSON obrigatório retornado pelo LLM (Gemini ou Mock)."""

    corrected_transcript: str | None = Field(
        default=None,
        description=(
            "Quando a entrada for por voz, reescreva aqui a frase do estudante em português "
            "correto, corrigindo erros de fala rápida, acentuação, pontuação e nomes como "
            "ClarIA, mantendo exatamente a intenção original."
        ),
    )
    assistant_message: str = Field(
        description="Mensagem pedagógica curta, clara e respeitosa para exibição na tela."
    )
    speech_text: str = Field(
        description="Texto limpo para síntese de voz (sem markdown, pausas naturais)."
    )
    should_speak: bool = Field(
        description="Indica se a ClarIA deve narrar esta resposta em áudio para o aluno."
    )
    frontend_actions: list[LLMFrontendAction] = Field(
        default_factory=list,
        description="Lista ordenada de ações de interface derivadas da intenção do aluno.",
    )
    pedagogic_note: str = Field(
        default="",
        description="Resumo breve interno da estratégia pedagógica aplicada neste turno.",
    )


class SpeechPayload(BaseModel):
    """Dados de fala calculados pelo backend (audio_url para players nativos + base64 opcional)."""

    should_speak: bool
    text: str
    rate: float = Field(ge=0.75, le=1.25)
    voice_id: str | None = None
    audio_mime_type: str | None = None
    audio_url: str | None = None
    audio_base64: str | None = None
    speak_endpoint: str = "/api/v1/agent/speak"


class PedagogicMetadata(BaseModel):
    """Metadados explicáveis da decisão pedagógica e do ciclo MAPE-K."""

    prompt_version: str
    scaffolding_level: int = Field(ge=0, le=3)
    pedagogic_strategy: PedagogicStrategy
    detected_symptoms: list[str] = Field(default_factory=list)
    adaptation_reasons: list[str] = Field(default_factory=list)
    llm_provider: str | None = None
    stt_provider: str | None = None
    tts_provider: str | None = None


class TelemetryEventInput(BaseModel):
    """Evento de telemetria comportamental enviado pelo frontend."""

    event_type: TelemetryEventType
    response_time_ms: int | None = Field(default=None, ge=0)
    is_correct: bool | None = None
    attempts: int | None = Field(default=None, ge=1)
    click_error_count: int | None = Field(default=None, ge=1)
    replay_count: int | None = Field(default=None, ge=1)
    idle_time_ms: int | None = Field(default=None, ge=0)
    screen: str | None = Field(default=None, max_length=64)
    target_expected: str | None = Field(default=None, max_length=128)
    transcript_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    preferred_mode: InteractionMode | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class CalibrationRequest(BaseModel):
    """Payload da calibragem inicial (ou recalibragem) do estudante na EJA."""

    student_id: str = Field(min_length=1, max_length=128)
    literacy_level: LiteracyLevel = LiteracyLevel.INTERMEDIARIO
    preferred_modality: InteractionMode = InteractionMode.TRADICIONAL
    font_scale: float | None = Field(default=None, ge=1.0, le=1.6)
    high_contrast: bool | None = None
    speech_rate: float | None = Field(default=None, ge=0.75, le=1.25)
    auto_read_aloud: bool | None = None
    learning_goal: str | None = Field(default=None, max_length=255)
    include_audio: bool = True
    inline_audio_base64: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class CalibrationResponse(BaseModel):
    """Resposta da calibragem inicial com adaptações e boas-vindas em texto/áudio."""

    student_id: str
    calibration_completed: bool
    welcome_message: str
    ui_adaptations: UIAdaptations
    speech: SpeechPayload
    pedagogic_metadata: PedagogicMetadata


class StudentProfileResponse(BaseModel):
    """Estado atual da base de conhecimento (Knowledge MAPE-K) do estudante."""

    model_config = ConfigDict(from_attributes=True)

    student_id: str
    literacy_level: LiteracyLevel
    preferred_modality: InteractionMode
    calibration_completed: bool
    learning_goal: str | None
    consecutive_errors: int
    consecutive_successes: int
    recent_misclick_count: int
    recent_audio_replay_count: int
    avg_response_time_ms: float
    ui_adaptations: UIAdaptations
    pedagogic_strategy: PedagogicStrategy
    updated_at: datetime


class TelemetryBatchRequest(BaseModel):
    """Envio isolado ou em lote de eventos de telemetria comportamental."""

    student_id: str = Field(min_length=1, max_length=128)
    session_id: str | None = None
    events: list[TelemetryEventInput] = Field(min_length=1)
    ui_context: UIContext | None = None
    include_audio: bool = True
    inline_audio_base64: bool = True


class ProactiveIntervention(BaseModel):
    """Intervenção acolhedora disparada pelo agente quando detecta bloqueio ou fadiga."""

    message: str
    speech: SpeechPayload
    frontend_actions: list[FrontendAction] = Field(default_factory=list)


class TelemetryResponse(BaseModel):
    """Resposta imediata do motor MAPE-K após processar telemetria."""

    student_id: str
    adapted: bool
    detected_symptoms: list[str]
    adaptation_reasons: list[str]
    ui_adaptations: UIAdaptations
    pedagogic_strategy: PedagogicStrategy
    proactive_intervention: ProactiveIntervention | None = None


class AgentInteractRequest(BaseModel):
    """Requisição de turno por texto (ou acionamento programático) ao Agente ClarIA."""

    student_id: str = Field(min_length=1, max_length=128)
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)
    ui_context: UIContext | None = None
    telemetry: list[TelemetryEventInput] = Field(default_factory=list)
    subject_context: str | None = Field(default=None, max_length=255)
    include_audio: bool = True
    inline_audio_base64: bool = True


class VoiceInteractPayload(BaseModel):
    """Metadados JSON enviados no campo 'payload' do multipart em /interact/voice."""

    student_id: str = Field(min_length=1, max_length=128)
    session_id: str | None = None
    ui_context: UIContext | None = None
    telemetry: list[TelemetryEventInput] = Field(default_factory=list)
    subject_context: str | None = Field(default=None, max_length=255)
    language: str = Field(default="pt", min_length=2, max_length=10)
    include_audio: bool = True
    inline_audio_base64: bool = True


class AgentInteractionResponse(BaseModel):
    """JSON unificado devolvido ao frontend em todas as interações (texto ou voz)."""

    session_id: str
    interaction_id: str | None = None
    input_modality: InputModality
    transcript: str | None = None
    raw_transcript: str | None = None
    corrected_transcript: str | None = None
    transcript_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    assistant_message: str
    ui_adaptations: UIAdaptations
    frontend_actions: list[FrontendAction] = Field(default_factory=list)
    speech: SpeechPayload
    pedagogic_metadata: PedagogicMetadata


class SpeakRequest(BaseModel):
    """Requisição sob demanda para streaming seguro de TTS via backend."""

    text: str = Field(min_length=1, max_length=2000)
    student_id: str | None = None
    voice_id: str | None = None
    speech_rate: float | None = Field(default=None, ge=0.75, le=1.25)


class AlphabetSpellingLetter(BaseModel):
    """Unidade de soletração com letra exibida e pronúncia fonética PT-BR."""

    char: str
    display: str
    phonetic: str
    is_letter: bool


class AlphabetValidateRequest(BaseModel):
    """Entrada personalizada de letra ou palavra para a atividade de Alfabeto."""

    text: str = Field(min_length=1, max_length=64)
    student_id: str | None = None


class AlphabetValidateResponse(BaseModel):
    """Resposta moderada e normalizada pronta para exibição e soletração no app."""

    allowed: bool
    kind: Literal["letter", "word", "invalid"]
    normalized_text: str = ""
    display_text: str = ""
    phonetic_letter: str | None = None
    spelling: list[AlphabetSpellingLetter] = Field(default_factory=list)
    reason_code: str | None = None
    message: str | None = None


class AlphabetSafetyJudge(BaseModel):
    """Schema interno usado pelo LLM para moderação semântica de palavras customizadas."""

    allowed: bool = Field(
        description=(
            "True apenas se a palavra/termo em PT-BR for apropriado e seguro para "
            "uma atividade escolar de alfabetização (sem palavrões, ofensas, sexo explícito, "
            "drogas ilícitas, crime, violência grave, autolesão ou discurso de ódio)."
        )
    )
    category: str = Field(
        default="safe",
        max_length=40,
        description="Categoria curta: safe, profanity, sexual, drugs, violence, hate ou invalid.",
    )
