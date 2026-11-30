"""Motor do ciclo autônomo MAPE-K (Monitor, Analyze, Plan, Execute, Knowledge) para adaptação."""

from dataclasses import dataclass, field

from app.modules.agent.models import StudentAdaptiveProfile
from app.modules.agent.schemas import (
    CalibrationRequest,
    InteractionMode,
    LiteracyLevel,
    PedagogicStrategy,
    TelemetryEventInput,
    TelemetryEventType,
    TextComplexity,
    UIAdaptations,
)

_RESPONSE_TIME_THRESHOLDS_MS: dict[LiteracyLevel, int] = {
    LiteracyLevel.INICIANTE: 45_000,
    LiteracyLevel.INTERMEDIARIO: 30_000,
    LiteracyLevel.AVANCADO: 20_000,
}

_MODALITY_FLOOR_LEVEL: dict[InteractionMode, int] = {
    InteractionMode.TRADICIONAL: 0,
    InteractionMode.HIBRIDO: 2,
    InteractionMode.VOZ_PRIMEIRO: 3,
}


@dataclass(slots=True)
class MonitoredMetrics:
    """Indicadores consolidados pela fase Monitor."""

    events_processed: int = 0
    latest_response_time_ms: int | None = None
    has_wrong_answer: bool = False
    has_correct_answer: bool = False
    added_misclicks: int = 0
    added_audio_replays: int = 0
    simplify_requested: bool = False
    help_requested: bool = False
    inactivity_detected: bool = False
    explicit_mode_switch: InteractionMode | None = None


@dataclass(slots=True)
class AdaptationSymptoms:
    """Sintomas classificados pela fase Analyze."""

    high_cognitive_load: bool = False
    motor_or_ui_friction: bool = False
    reading_difficulty: bool = False
    inactivity_or_block: bool = False
    high_mastery: bool = False

    def as_labels(self) -> list[str]:
        """Retorna a lista de rótulos textuais dos sintomas ativos."""
        labels: list[str] = []
        if self.high_cognitive_load:
            labels.append("high_cognitive_load")
        if self.motor_or_ui_friction:
            labels.append("motor_or_ui_friction")
        if self.reading_difficulty:
            labels.append("reading_difficulty")
        if self.inactivity_or_block:
            labels.append("inactivity_or_block")
        if self.high_mastery:
            labels.append("high_mastery")
        return labels


@dataclass(slots=True)
class AdaptationPlan:
    """Plano calculado pela fase Plan antes de ser aplicado ao Knowledge."""

    target_scaffolding_level: int
    target_interaction_mode: InteractionMode
    target_font_scale: float
    target_high_contrast: bool
    target_simplified_layout: bool
    target_auto_read_aloud: bool
    target_auto_listen_after_speech: bool
    target_speech_rate: float
    target_text_complexity: TextComplexity
    target_strategy: PedagogicStrategy
    highlight_element_id: str | None = None
    needs_proactive_intervention: bool = False
    proactive_trigger: str | None = None
    adapted: bool = False
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MAPEKResult:
    """Saída consolidada de uma execução completa do ciclo MAPE-K."""

    adapted: bool
    detected_symptoms: list[str]
    adaptation_reasons: list[str]
    ui_adaptations: UIAdaptations
    pedagogic_strategy: PedagogicStrategy
    needs_proactive_intervention: bool = False
    proactive_trigger: str | None = None


class MAPEKEngine:
    """Motor determinístico do ciclo MAPE-K com escalada progressiva do 0 ao 1."""

    def initialize_from_calibration(
        self,
        profile: StudentAdaptiveProfile,
        request: CalibrationRequest,
    ) -> MAPEKResult:
        """Aplica a calibragem inicial no Knowledge do estudante e calcula o perfil base."""
        profile.literacy_level = request.literacy_level.value
        profile.preferred_modality = request.preferred_modality.value
        profile.learning_goal = request.learning_goal
        profile.calibration_completed = True
        profile.metadata_json = dict(request.metadata)

        # Reinicia contadores transitórios de telemetria ao recalibrar
        profile.consecutive_errors = 0
        profile.consecutive_successes = 0
        profile.recent_misclick_count = 0
        profile.recent_audio_replay_count = 0
        profile.recent_inactivity_count = 0

        # Filosofia 0 -> 1: começa no nível mais leve adequado ao perfil calibrado
        base_level = _MODALITY_FLOOR_LEVEL[request.preferred_modality]
        if request.literacy_level == LiteracyLevel.INICIANTE:
            base_level = max(base_level, 2)
        elif (
            request.literacy_level == LiteracyLevel.INTERMEDIARIO
            and request.auto_read_aloud is True
        ):
            base_level = max(base_level, 1)

        reasons: list[str] = [
            f"Calibragem inicial: nivel={request.literacy_level.value}, "
            f"modalidade={request.preferred_modality.value}, suporte={base_level}/3."
        ]

        self._apply_level_defaults(profile, base_level)

        # Sobrescreve com preferências explícitas informadas na calibragem
        if request.font_scale is not None:
            profile.font_scale = round(max(1.0, min(1.6, request.font_scale)), 2)
        if request.high_contrast is not None:
            profile.high_contrast = request.high_contrast
        if request.speech_rate is not None:
            profile.speech_rate = round(max(0.75, min(1.25, request.speech_rate)), 2)
        if request.auto_read_aloud is not None:
            profile.auto_read_aloud = request.auto_read_aloud

        return MAPEKResult(
            adapted=True,
            detected_symptoms=[],
            adaptation_reasons=reasons,
            ui_adaptations=self.to_ui_adaptations(profile),
            pedagogic_strategy=PedagogicStrategy(profile.pedagogic_strategy),
            needs_proactive_intervention=False,
        )

    def run_cycle(
        self,
        profile: StudentAdaptiveProfile,
        events: list[TelemetryEventInput],
    ) -> MAPEKResult:
        """Executa sequencialmente Monitor -> Analyze -> Plan -> Execute sobre o Knowledge."""
        if not events:
            return MAPEKResult(
                adapted=False,
                detected_symptoms=[],
                adaptation_reasons=[],
                ui_adaptations=self.to_ui_adaptations(profile),
                pedagogic_strategy=PedagogicStrategy(profile.pedagogic_strategy),
            )

        metrics = self.monitor(profile, events)
        symptoms = self.analyze(profile, metrics)
        plan = self.plan(profile, metrics, symptoms)
        return self.execute(profile, plan, symptoms)

    def monitor(
        self,
        profile: StudentAdaptiveProfile,
        events: list[TelemetryEventInput],
    ) -> MonitoredMetrics:
        """Fase Monitor: consolida telemetria recente e atualiza contadores no Knowledge."""
        metrics = MonitoredMetrics(events_processed=len(events))

        for event in events:
            if event.response_time_ms is not None:
                metrics.latest_response_time_ms = event.response_time_ms
                total = profile.avg_response_time_ms * profile.response_samples
                profile.response_samples += 1
                profile.avg_response_time_ms = round(
                    (total + event.response_time_ms) / profile.response_samples,
                    2,
                )

            if event.event_type == TelemetryEventType.QUESTION_ANSWERED:
                if event.is_correct is False:
                    metrics.has_wrong_answer = True
                    profile.consecutive_errors += 1
                    profile.consecutive_successes = 0
                elif event.is_correct is True:
                    metrics.has_correct_answer = True
                    profile.consecutive_successes += 1
                    profile.consecutive_errors = 0
                    profile.recent_inactivity_count = 0
                    # Reduz gradualmente fricções antigas quando o estudante responde bem
                    profile.recent_misclick_count = max(0, profile.recent_misclick_count - 1)
                    profile.recent_audio_replay_count = max(
                        0, profile.recent_audio_replay_count - 1
                    )

            elif event.event_type == TelemetryEventType.MISCLICK:
                added = event.click_error_count or 1
                metrics.added_misclicks += added
                profile.recent_misclick_count += added

            elif event.event_type == TelemetryEventType.AUDIO_REPLAY:
                added = event.replay_count or 1
                metrics.added_audio_replays += added
                profile.recent_audio_replay_count += added

            elif event.event_type == TelemetryEventType.SIMPLIFY_REQUESTED:
                metrics.simplify_requested = True

            elif event.event_type == TelemetryEventType.HELP_REQUESTED:
                metrics.help_requested = True

            elif event.event_type == TelemetryEventType.INACTIVITY_TIMEOUT:
                if event.idle_time_ms is None or event.idle_time_ms >= 15_000:
                    metrics.inactivity_detected = True
                    profile.recent_inactivity_count += 1

            elif (
                event.event_type == TelemetryEventType.MODALITY_SWITCH
                and event.preferred_mode is not None
            ):
                metrics.explicit_mode_switch = event.preferred_mode

        return metrics

    def analyze(
        self,
        profile: StudentAdaptiveProfile,
        metrics: MonitoredMetrics,
    ) -> AdaptationSymptoms:
        """Fase Analyze: identifica sintomas de carga cognitiva, fricção motora ou leitura."""
        literacy = LiteracyLevel(profile.literacy_level)
        slow_threshold = _RESPONSE_TIME_THRESHOLDS_MS[literacy]
        slow_response = (
            metrics.latest_response_time_ms is not None
            and metrics.latest_response_time_ms > slow_threshold
        )

        high_cognitive_load = (
            profile.consecutive_errors >= 2
            or metrics.simplify_requested
            or (metrics.has_wrong_answer and slow_response)
        )
        motor_or_ui_friction = profile.recent_misclick_count >= 3
        reading_difficulty = (
            profile.recent_audio_replay_count >= 2
            or metrics.help_requested
            or (slow_response and not metrics.has_correct_answer)
        )
        inactivity_or_block = metrics.inactivity_detected or profile.recent_inactivity_count >= 2

        has_any_barrier = (
            high_cognitive_load
            or motor_or_ui_friction
            or reading_difficulty
            or inactivity_or_block
        )

        high_mastery = (
            not has_any_barrier
            and metrics.has_correct_answer
            and profile.consecutive_successes >= 3
            and profile.recent_misclick_count == 0
            and not slow_response
        )

        return AdaptationSymptoms(
            high_cognitive_load=high_cognitive_load,
            motor_or_ui_friction=motor_or_ui_friction,
            reading_difficulty=reading_difficulty,
            inactivity_or_block=inactivity_or_block,
            high_mastery=high_mastery,
        )

    def plan(
        self,
        profile: StudentAdaptiveProfile,
        metrics: MonitoredMetrics,
        symptoms: AdaptationSymptoms,
    ) -> AdaptationPlan:
        """Fase Plan: traduz sintomas em ajustes concretos (escalada 0->3 ou autonomia)."""
        level = profile.scaffolding_level
        mode = InteractionMode(profile.interaction_mode)
        font_scale = profile.font_scale
        high_contrast = profile.high_contrast
        simplified_layout = profile.simplified_layout
        auto_read_aloud = profile.auto_read_aloud
        auto_listen = profile.auto_listen_after_speech
        speech_rate = profile.speech_rate
        complexity = TextComplexity(profile.text_complexity)
        strategy = PedagogicStrategy(profile.pedagogic_strategy)

        highlight_element_id: str | None = None
        needs_proactive = False
        proactive_trigger: str | None = None
        reasons: list[str] = []

        # Troca explícita de modalidade escolhida pelo próprio estudante
        if metrics.explicit_mode_switch is not None:
            mode = metrics.explicit_mode_switch
            profile.preferred_modality = mode.value
            level = max(level, _MODALITY_FLOOR_LEVEL[mode])
            reasons.append(f"Modalidade alterada explicitamente para '{mode.value}'.")

        # 1. Fricção motora / erros de clique repetidos
        if symptoms.motor_or_ui_friction:
            level = min(3, max(level + 1, 2))
            font_scale = round(min(1.6, font_scale + 0.2), 2)
            simplified_layout = True
            high_contrast = True
            if mode == InteractionMode.TRADICIONAL:
                mode = InteractionMode.HIBRIDO
            elif mode == InteractionMode.HIBRIDO and profile.recent_misclick_count >= 5:
                mode = InteractionMode.VOZ_PRIMEIRO
            highlight_element_id = "voice_input_button"
            needs_proactive = True
            proactive_trigger = "motor_or_ui_friction"
            reasons.append(
                "Erros repetidos de clique detectados: fonte ampliada, layout simplificado "
                "e estímulo à interação por voz."
            )

        # 2. Dificuldade de leitura / repetições de áudio
        if symptoms.reading_difficulty:
            level = min(3, max(level + 1, 2))
            auto_read_aloud = True
            speech_rate = round(max(0.80, speech_rate - 0.05), 2)
            complexity = self._step_down_complexity(complexity)
            if mode == InteractionMode.TRADICIONAL:
                mode = InteractionMode.HIBRIDO
            reasons.append(
                "Sinal de dificuldade de leitura/áudio: leitura automática ativada, "
                "velocidade reduzida e texto simplificado."
            )

        # 3. Carga cognitiva alta / erros consecutivos / pedido de simplificação
        if symptoms.high_cognitive_load:
            level = min(3, level + 1)
            complexity = self._step_down_complexity(complexity)
            strategy = self._escalate_strategy(strategy)
            needs_proactive = True
            proactive_trigger = proactive_trigger or "high_cognitive_load"
            reasons.append(
                f"Carga cognitiva elevada: estratégia ajustada para '{strategy.value}' "
                f"e suporte elevado para nível {level}/3."
            )

        # 4. Inatividade prolongada / bloqueio
        if symptoms.inactivity_or_block:
            auto_read_aloud = True
            needs_proactive = True
            proactive_trigger = "inactivity_or_block"
            if level >= 2:
                level = 3
                mode = InteractionMode.VOZ_PRIMEIRO
                auto_listen = True
            else:
                level = min(3, level + 1)
            reasons.append(
                "Inatividade prolongada detectada: intervenção proativa acolhedora "
                "com suporte por áudio."
            )

        # Garante invariantes do nível 3 (Voz-Primeiro / Hands-Free)
        if level >= 3 or mode == InteractionMode.VOZ_PRIMEIRO:
            level = 3
            mode = InteractionMode.VOZ_PRIMEIRO
            font_scale = max(font_scale, 1.4)
            high_contrast = True
            simplified_layout = True
            auto_read_aloud = True
            auto_listen = True
            speech_rate = min(speech_rate, 0.85)
            complexity = TextComplexity.MUITO_SIMPLES

        # 5. Promoção suave de autonomia quando o aluno demonstra domínio consistente
        if symptoms.high_mastery:
            preferred_floor = _MODALITY_FLOOR_LEVEL[InteractionMode(profile.preferred_modality)]
            if level > preferred_floor:
                level -= 1
                if level == 0:
                    mode = InteractionMode.TRADICIONAL
                    simplified_layout = False
                    auto_listen = False
                    auto_read_aloud = False
                    font_scale = max(1.0, round(font_scale - 0.1, 2))
                    complexity = TextComplexity.PADRAO
                    strategy = PedagogicStrategy.DIRECT
                elif level == 1:
                    mode = InteractionMode.TRADICIONAL
                    auto_listen = False
                    complexity = TextComplexity.SIMPLES
                    strategy = PedagogicStrategy.DIRECT
                elif level == 2:
                    mode = InteractionMode.HIBRIDO
                    auto_listen = False
                    strategy = PedagogicStrategy.GUIDED_HINT
                reasons.append(
                    f"Desempenho consistente ({profile.consecutive_successes} acertos seguidos): "
                    f"suporte reduzido suavemente para nível {level}/3 promovendo autonomia."
                )

        adapted = (
            level != profile.scaffolding_level
            or mode.value != profile.interaction_mode
            or font_scale != profile.font_scale
            or high_contrast != profile.high_contrast
            or simplified_layout != profile.simplified_layout
            or auto_read_aloud != profile.auto_read_aloud
            or auto_listen != profile.auto_listen_after_speech
            or speech_rate != profile.speech_rate
            or complexity.value != profile.text_complexity
            or strategy.value != profile.pedagogic_strategy
        )

        return AdaptationPlan(
            target_scaffolding_level=level,
            target_interaction_mode=mode,
            target_font_scale=round(max(1.0, min(1.6, font_scale)), 2),
            target_high_contrast=high_contrast,
            target_simplified_layout=simplified_layout,
            target_auto_read_aloud=auto_read_aloud,
            target_auto_listen_after_speech=auto_listen,
            target_speech_rate=round(max(0.75, min(1.25, speech_rate)), 2),
            target_text_complexity=complexity,
            target_strategy=strategy,
            highlight_element_id=highlight_element_id,
            needs_proactive_intervention=needs_proactive,
            proactive_trigger=proactive_trigger,
            adapted=adapted,
            reasons=reasons,
        )

    def execute(
        self,
        profile: StudentAdaptiveProfile,
        plan: AdaptationPlan,
        symptoms: AdaptationSymptoms,
    ) -> MAPEKResult:
        """Fase Execute: persiste o plano no Knowledge e gera o payload UIAdaptations."""
        profile.scaffolding_level = plan.target_scaffolding_level
        profile.interaction_mode = plan.target_interaction_mode.value
        profile.font_scale = plan.target_font_scale
        profile.high_contrast = plan.target_high_contrast
        profile.simplified_layout = plan.target_simplified_layout
        profile.auto_read_aloud = plan.target_auto_read_aloud
        profile.auto_listen_after_speech = plan.target_auto_listen_after_speech
        profile.speech_rate = plan.target_speech_rate
        profile.text_complexity = plan.target_text_complexity.value
        profile.pedagogic_strategy = plan.target_strategy.value

        # Ao escalar por fricção ou domínio, reinicia janelas consumidas para evitar loop infinito
        if symptoms.motor_or_ui_friction:
            profile.recent_misclick_count = 0
        if symptoms.reading_difficulty and profile.recent_audio_replay_count >= 2:
            profile.recent_audio_replay_count = 0
        if symptoms.inactivity_or_block:
            profile.recent_inactivity_count = 0
        if symptoms.high_mastery and plan.adapted:
            profile.consecutive_successes = 0

        ui_adaptations = self.to_ui_adaptations(
            profile,
            highlight_element_id=plan.highlight_element_id,
        )

        return MAPEKResult(
            adapted=plan.adapted,
            detected_symptoms=symptoms.as_labels(),
            adaptation_reasons=plan.reasons,
            ui_adaptations=ui_adaptations,
            pedagogic_strategy=plan.target_strategy,
            needs_proactive_intervention=plan.needs_proactive_intervention,
            proactive_trigger=plan.proactive_trigger,
        )

    @staticmethod
    def to_ui_adaptations(
        profile: StudentAdaptiveProfile,
        *,
        highlight_element_id: str | None = None,
    ) -> UIAdaptations:
        """Converte o estado persistido do perfil no contrato UIAdaptations do frontend."""
        return UIAdaptations(
            interaction_mode=InteractionMode(profile.interaction_mode),
            scaffolding_level=profile.scaffolding_level,
            font_scale=round(profile.font_scale, 2),
            high_contrast=profile.high_contrast,
            simplified_layout=profile.simplified_layout,
            auto_read_aloud=profile.auto_read_aloud,
            auto_listen_after_speech=profile.auto_listen_after_speech,
            speech_rate=round(profile.speech_rate, 2),
            text_complexity=TextComplexity(profile.text_complexity),
            show_voice_button=True,
            highlight_element_id=highlight_element_id,
        )

    @staticmethod
    def _apply_level_defaults(profile: StudentAdaptiveProfile, level: int) -> None:
        """Define o preset coerente para cada nível da régua 0..3."""
        profile.scaffolding_level = max(0, min(3, level))
        if level == 0:
            profile.interaction_mode = InteractionMode.TRADICIONAL.value
            profile.font_scale = 1.0
            profile.high_contrast = False
            profile.simplified_layout = False
            profile.auto_read_aloud = False
            profile.auto_listen_after_speech = False
            profile.speech_rate = 1.0
            profile.text_complexity = TextComplexity.PADRAO.value
            profile.pedagogic_strategy = PedagogicStrategy.DIRECT.value
        elif level == 1:
            profile.interaction_mode = InteractionMode.TRADICIONAL.value
            profile.font_scale = 1.2
            profile.high_contrast = False
            profile.simplified_layout = False
            profile.auto_read_aloud = False
            profile.auto_listen_after_speech = False
            profile.speech_rate = 0.95
            profile.text_complexity = TextComplexity.SIMPLES.value
            profile.pedagogic_strategy = PedagogicStrategy.GUIDED_HINT.value
        elif level == 2:
            profile.interaction_mode = InteractionMode.HIBRIDO.value
            profile.font_scale = 1.25
            profile.high_contrast = False
            profile.simplified_layout = True
            profile.auto_read_aloud = True
            profile.auto_listen_after_speech = False
            profile.speech_rate = 0.90
            profile.text_complexity = TextComplexity.MUITO_SIMPLES.value
            profile.pedagogic_strategy = PedagogicStrategy.STEP_BY_STEP.value
        else:
            profile.interaction_mode = InteractionMode.VOZ_PRIMEIRO.value
            profile.font_scale = 1.4
            profile.high_contrast = True
            profile.simplified_layout = True
            profile.auto_read_aloud = True
            profile.auto_listen_after_speech = True
            profile.speech_rate = 0.85
            profile.text_complexity = TextComplexity.MUITO_SIMPLES.value
            profile.pedagogic_strategy = PedagogicStrategy.CONCRETE_EXAMPLE.value

    @staticmethod
    def _step_down_complexity(current: TextComplexity) -> TextComplexity:
        if current == TextComplexity.PADRAO:
            return TextComplexity.SIMPLES
        return TextComplexity.MUITO_SIMPLES

    @staticmethod
    def _escalate_strategy(current: PedagogicStrategy) -> PedagogicStrategy:
        order = [
            PedagogicStrategy.DIRECT,
            PedagogicStrategy.GUIDED_HINT,
            PedagogicStrategy.STEP_BY_STEP,
            PedagogicStrategy.CONCRETE_EXAMPLE,
        ]
        idx = order.index(current)
        return order[min(len(order) - 1, idx + 1)]
