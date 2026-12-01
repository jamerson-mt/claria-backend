"""Implementação determinística de mock dos adapters de IA para uso offline e testes."""

import difflib
import io
import re
import unicodedata
import uuid
import wave
from collections.abc import AsyncIterator
from typing import Any

from app.adapters.interfaces import (
    LLMGenerationRequest,
    LLMGenerationResult,
    STTTranscriptionResult,
    TModel,
    TTSSynthesisResult,
)


def _normalize_text(value: str) -> str:
    """Remove acentos e normaliza espaços/caixa para correspondência determinística."""
    normalized = unicodedata.normalize("NFKD", value)
    without_accents = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", without_accents).strip().lower()


def _build_silent_wav(duration_ms: int = 120, sample_rate: int = 16000) -> bytes:
    """Gera um arquivo WAV PCM válido mínimo em memória para testes e modo offline."""
    num_frames = int(sample_rate * (duration_ms / 1000.0))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b"\x00\x00" * num_frames)
    return buffer.getvalue()


class MockLLMAdapter:
    """Adapter determinístico de LLM que respeita o schema estruturado e o ui_context."""

    async def generate_structured(
        self,
        request: LLMGenerationRequest[TModel],
    ) -> LLMGenerationResult[TModel]:
        ctx = request.context
        raw_message = str(ctx.get("student_message") or request.user_input)
        normalized = _normalize_text(raw_message)

        ui_context: dict[str, Any] = ctx.get("ui_context") or {}
        available_options: list[dict[str, Any]] = ui_context.get("available_options") or []
        available_actions: set[str] = set(ui_context.get("available_actions") or [])

        scaffolding_level = int(ctx.get("scaffolding_level", 0))
        auto_read_aloud = bool(ctx.get("auto_read_aloud", False))
        auto_listen = bool(ctx.get("auto_listen_after_speech", False))
        input_modality = str(ctx.get("input_modality", "text"))
        current_screen = str(ui_context.get("current_screen") or "")

        actions: list[dict[str, Any]] = []
        assistant_message = ""
        speech_text = ""
        pedagogic_note = f"mock_scaffolding_level_{scaffolding_level}"

        if current_screen.startswith("student_"):
            assistant_message, speech_text, actions = self._handle_student_screen(
                raw_message=raw_message,
                normalized=normalized,
                current_screen=current_screen,
                ui_context=ui_context,
                available_options=available_options,
                available_actions=available_actions,
            )
            should_speak = True
            if (
                auto_listen
                and not any(a["type"] in ("NAVIGATE", "EXIT_ACTIVITY") for a in actions)
                and (not available_actions or "TOGGLE_MIC" in available_actions)
            ):
                actions.append(
                    {
                        "type": "TOGGLE_MIC",
                        "target_id": None,
                        "params": {"listening": True, "after_speech": True},
                        "requires_confirmation": False,
                        "confidence": 1.0,
                    }
                )

            payload = {
                "assistant_message": assistant_message,
                "speech_text": speech_text,
                "should_speak": should_speak,
                "frontend_actions": actions,
                "pedagogic_note": f"mock_student_screen_{current_screen}",
            }
            parsed = request.response_schema.model_validate(payload)
            return LLMGenerationResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                interaction_id=f"mock-int-{uuid.uuid4().hex[:12]}",
                provider="mock:llm",
            )

        matched_option = self._match_option(normalized, available_options)
        wants_confirm = any(
            token in normalized
            for token in ("confirma", "confirmar", "envia", "enviar", "pode mandar", "sim")
        )

        if matched_option and (not available_actions or "SELECT_OPTION" in available_actions):
            opt_id = str(matched_option["id"])
            opt_label = str(matched_option.get("label", opt_id))
            opt_text = str(matched_option.get("text", "")).strip()

            actions.append(
                {
                    "type": "SELECT_OPTION",
                    "target_id": opt_id,
                    "params": {"label": opt_label},
                    "requires_confirmation": False,
                    "confidence": 0.96,
                }
            )

            if wants_confirm and (not available_actions or "SUBMIT_ANSWER" in available_actions):
                actions.append(
                    {
                        "type": "SUBMIT_ANSWER",
                        "target_id": ui_context.get("question_id"),
                        "params": {"selected_option_id": opt_id},
                        "requires_confirmation": False,
                        "confidence": 0.93,
                    }
                )
                label_desc = f"letra {opt_label} ({opt_text})" if opt_text else f"opção {opt_label}"
                assistant_message = f"Perfeito! Marquei e enviei a {label_desc} para você."
                speech_text = (
                    f"Perfeito! Marquei e enviei a letra {opt_label}, {opt_text}, para você."
                    if opt_text
                    else f"Perfeito! Marquei e enviei a opção {opt_label} para você."
                )
            else:
                if not available_actions or "SUBMIT_ANSWER" in available_actions:
                    actions.append(
                        {
                            "type": "SUBMIT_ANSWER",
                            "target_id": ui_context.get("question_id"),
                            "params": {"selected_option_id": opt_id},
                            "requires_confirmation": True,
                            "confidence": 0.85,
                        }
                    )
                label_desc = f"letra {opt_label} ({opt_text})" if opt_text else f"opção {opt_label}"
                assistant_message = (
                    f"Marquei a {label_desc} para você! Quer confirmar e enviar essa resposta?"
                )
                speech_text = (
                    f"Marquei a letra {opt_label}, {opt_text}, para você. "
                    "Quer confirmar e enviar essa resposta?"
                    if opt_text
                    else f"Marquei a opção {opt_label} para você. Quer confirmar e enviar?"
                )
        elif any(
            token in normalized
            for token in ("proxima", "avancar", "avanca", "pular", "seguinte")
        ):
            if not available_actions or "NEXT_QUESTION" in available_actions:
                actions.append(
                    {
                        "type": "NEXT_QUESTION",
                        "target_id": ui_context.get("question_id"),
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.95,
                    }
                )
            assistant_message = "Certo! Vamos para a próxima atividade."
            speech_text = assistant_message
        elif any(token in normalized for token in ("voltar", "anterior", "volta")):
            if not available_actions or "PREVIOUS_QUESTION" in available_actions:
                actions.append(
                    {
                        "type": "PREVIOUS_QUESTION",
                        "target_id": ui_context.get("question_id"),
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.94,
                    }
                )
            assistant_message = "Tudo bem! Voltando para a questão anterior."
            speech_text = assistant_message
        elif any(
            token in normalized
            for token in ("repete", "repetir", "ouvir de novo", "le de novo", "ler novamente")
        ):
            if not available_actions or "REPEAT_AUDIO" in available_actions:
                actions.append(
                    {
                        "type": "REPEAT_AUDIO",
                        "target_id": ui_context.get("question_id"),
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.97,
                    }
                )
            question_prompt = str(ui_context.get("question_prompt") or "").strip()
            if question_prompt:
                assistant_message = f"Claro! Vou ler novamente com calma: {question_prompt}"
            else:
                assistant_message = "Claro! Vou repetir a explicação com calma para você."
            speech_text = assistant_message
        elif any(
            token in normalized
            for token in ("nao entendi", "dica", "ajuda", "dificil", "explica", "simplifica")
        ):
            if not available_actions or "REQUEST_HINT" in available_actions:
                actions.append(
                    {
                        "type": "REQUEST_HINT",
                        "target_id": ui_context.get("question_id"),
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.92,
                    }
                )
            assistant_message = (
                "Sem problema, vamos juntos passo a passo! "
                "Leia a ideia principal com calma e pense em um exemplo do dia a dia. "
                "Se quiser, pode me responder falando."
            )
            speech_text = assistant_message
        elif wants_confirm and (not available_actions or "SUBMIT_ANSWER" in available_actions):
            actions.append(
                {
                    "type": "SUBMIT_ANSWER",
                    "target_id": ui_context.get("question_id"),
                    "params": {},
                    "requires_confirmation": False,
                    "confidence": 0.92,
                }
            )
            assistant_message = "Ótimo! Confirmei e enviei sua resposta."
            speech_text = assistant_message
        else:
            if scaffolding_level >= 2:
                assistant_message = (
                    "Entendi você! Vamos fazer com calma, um passo por vez. "
                    "Pode dizer a letra da resposta ou pedir uma dica quando quiser."
                )
            else:
                assistant_message = (
                    "Ótimo! Estou acompanhando seu raciocínio. "
                    "Me diga qual opção faz mais sentido ou se prefere ver uma dica."
                )
            speech_text = assistant_message

        should_speak = auto_read_aloud or input_modality == "voice" or scaffolding_level >= 2

        if auto_listen and (not available_actions or "TOGGLE_MIC" in available_actions):
            actions.append(
                {
                    "type": "TOGGLE_MIC",
                    "target_id": None,
                    "params": {"listening": True, "after_speech": True},
                    "requires_confirmation": False,
                    "confidence": 1.0,
                }
            )

        payload = {
            "assistant_message": assistant_message,
            "speech_text": speech_text,
            "should_speak": should_speak,
            "frontend_actions": actions,
            "pedagogic_note": pedagogic_note,
        }
        parsed = request.response_schema.model_validate(payload)
        return LLMGenerationResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            interaction_id=f"mock-int-{uuid.uuid4().hex[:12]}",
            provider="mock:llm",
        )

    @staticmethod
    def _match_option(
        normalized_message: str,
        available_options: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Tenta casar uma menção a letra/opção ou ao texto da alternativa."""
        # 1. Prioridade máxima: menção explícita com substantivo ("letra B", "opção A")
        for option in available_options:
            label = _normalize_text(str(option.get("label", "")))
            if label and re.search(
                rf"\b(?:letra|opcao|alternativa|item)\s+{re.escape(label)}\b",
                normalized_message,
            ):
                return option

        # 2. Verbo + rótulo, evitando confundir o artigo "a" antes de "letra/opção/alternativa"
        for option in available_options:
            label = _normalize_text(str(option.get("label", "")))
            if not label:
                continue
            if re.search(
                rf"\b(?:marca|marcar|escolho|escolhe)\s+{re.escape(label)}"
                rf"(?!\s+(?:letra|opcao|alternativa|item)\b)\b",
                normalized_message,
            ):
                return option

        # 3. Correspondência pelo texto da alternativa (ex.: "trinta e dois" / "32")
        for option in available_options:
            text = _normalize_text(str(option.get("text", "")))
            if text and len(text) >= 2 and re.search(rf"\b{re.escape(text)}\b", normalized_message):
                return option

        return None

    @staticmethod
    def _handle_student_screen(
        *,
        raw_message: str,
        normalized: str,
        current_screen: str,
        ui_context: dict[str, Any],
        available_options: list[dict[str, Any]],
        available_actions: set[str],
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Interpreta comandos de voz nas telas do aluno (início, ajustes e sessão)."""
        extra: dict[str, Any] = ui_context.get("extra") or {}
        student_name = str(extra.get("student_name") or "").strip()
        is_calibrated = bool(extra.get("is_calibrated", False))
        name_suffix = f", {student_name}" if student_name else ""
        option_ids = {str(opt.get("id", "")) for opt in available_options}

        words = re.findall(r"[a-z0-9]+", normalized)

        def can(action_type: str) -> bool:
            return not available_actions or action_type in available_actions

        def has_any(tokens: tuple[str, ...]) -> bool:
            for tok in tokens:
                if tok in normalized:
                    return True
                # Tolerância fonética para fala rápida (palavras isoladas >= 5 letras)
                if (
                    " " not in tok
                    and len(tok) >= 5
                    and words
                    and difflib.get_close_matches(tok, words, n=1, cutoff=0.80)
                ):
                    return True
            return False

        def select_or_highlight(target_id: str) -> list[dict[str, Any]]:
            result: list[dict[str, Any]] = []
            if target_id in option_ids and can("SELECT_OPTION"):
                result.append(
                    {
                        "type": "SELECT_OPTION",
                        "target_id": target_id,
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.96,
                    }
                )
            elif can("HIGHLIGHT_ELEMENT"):
                result.append(
                    {
                        "type": "HIGHLIGHT_ELEMENT",
                        "target_id": target_id,
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.94,
                    }
                )
            return result

        # 0. Contexto local prioritário da atividade Alfabeto e Palavras (antes de SET_PREFERENCE)
        if current_screen == "student_alphabet" and can("ACTIVITY_ACTION"):
            explicit_accessibility = has_any(
                (
                    "desativ",
                    "deslig",
                    "silenci",
                    "mudo",
                    "para de falar",
                    "tema claro",
                    "modo claro",
                    "tema escuro",
                    "modo escuro",
                    "aumentar a letra",
                    "aumenta a letra",
                    "letra maior",
                    "letra grande",
                    "texto maior",
                    "ajustes",
                    "configuracao",
                    "configuracoes",
                )
            )
            if not explicit_accessibility:
                # 0A. Ensinar / mostrar as vogais
                if has_any(("vogal", "vogais")):
                    msg = (
                        f"As cinco vogais são A, E, I, O e U{name_suffix}. "
                        "Vamos ouvir cada uma delas agora!"
                    )
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "vowels",
                                "params": {"command": "teach_vowels", "auto_run": True},
                                "requires_confirmation": False,
                                "confidence": 0.97,
                            }
                        ],
                    )

                # 0B. Ler todas as palavras da letra aberta
                if has_any(("ouvir todas", "ler todas", "le as palavras", "ler as palavras")):
                    msg = "Vou ler todas as palavras desta letra para você."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "read-all-words",
                                "params": {"command": "read_letter_words", "auto_run": True},
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                # 0C. Ouvir só a palavra inteira
                if has_any(("so a palavra", "palavra inteira", "diz a palavra")):
                    active_word = str(extra.get("active_word") or "").strip()
                    msg = "Vou falar a palavra inteira agora."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "speak-whole-word",
                                "params": {
                                    "command": "speak_word",
                                    "word": active_word or None,
                                    "auto_run": True,
                                },
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                # 0D. Abrir / conhecer uma letra específica ("quero conhecer a letra M")
                letter_pattern = (
                    r"\b(?:letra|conhecer a letra|abrir a letra|"
                    r"mostrar a letra|ver a letra)\s+([a-zç])\b"
                )
                letter_match = re.search(letter_pattern, raw_message.strip().lower())
                if letter_match:
                    chosen_letter = letter_match.group(1).upper()
                    msg = f"Vamos conhecer a letra {chosen_letter} e ver as palavras dela!"
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": f"letter-{chosen_letter}",
                                "params": {
                                    "command": "open_letter",
                                    "letter": chosen_letter,
                                    "auto_run": True,
                                },
                                "requires_confirmation": False,
                                "confidence": 0.97,
                            }
                        ],
                    )

                # 0E. Conhecer / ouvir / soletrar uma palavra específica
                word_match = re.search(
                    r"(?:soletra(?:r)?|como escreve|conhecer a palavra|ouvir a palavra|"
                    r"coloca(?:r)? a palavra|palavra)\s+(?:a\s+|o\s+)?([A-Za-zÀ-ÖØ-öø-ÿ-]+)",
                    raw_message.strip(),
                    flags=re.IGNORECASE,
                )
                if word_match:
                    chosen_word = word_match.group(1).strip()
                    msg = f"Vou colocar a palavra {chosen_word} aqui para soletrarmos juntos!"
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "custom-input",
                                "params": {
                                    "command": "spell_word",
                                    "word": chosen_word,
                                    "auto_run": True,
                                },
                                "requires_confirmation": False,
                                "confidence": 0.97,
                            }
                        ],
                    )

                # 0F. Voltar para todas as letras / alfabeto
                show_letters_tokens = (
                    "todas as letras",
                    "ver o alfabeto",
                    "mostrar alfabeto",
                    "outra letra",
                )
                if has_any(show_letters_tokens):
                    msg = "Mostrando as vogais e todas as letras do alfabeto."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "alphabet",
                                "params": {"command": "show_letters", "auto_run": True},
                                "requires_confirmation": False,
                                "confidence": 0.95,
                            }
                        ],
                    )

        # 0G. Contexto local prioritário da atividade Leitura e Compreensão
        if current_screen == "student_reading":
            explicit_accessibility_reading = has_any(
                (
                    "desativar o ouvir",
                    "desativa o ouvir",
                    "desligar voz",
                    "silenci",
                    "mudo",
                    "para de falar",
                    "tema claro",
                    "modo claro",
                    "tema escuro",
                    "modo escuro",
                    "aumentar a letra",
                    "aumenta a letra",
                    "letra maior",
                    "letra grande",
                    "texto maior",
                    "ajustes",
                    "configuracao",
                    "configuracoes",
                )
            )
            if not explicit_accessibility_reading:
                wants_off = has_any(("desativ", "deslig", "tira", "tirar", "sair do", "normal"))

                if has_any(("simplific", "mais facil", "resumir")) and can("ACTIVITY_ACTION"):
                    enabled_val = not wants_off
                    msg = (
                        "Ativei a leitura simplificada para deixar as frases mais diretas."
                        if enabled_val
                        else "Voltei para o texto original."
                    )
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "toggle-simplified",
                                "params": {
                                    "command": "toggle_simplified",
                                    "enabled": enabled_val,
                                },
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                if has_any(("divid", "bloco", "blocos", "etapa")) and can("ACTIVITY_ACTION"):
                    enabled_val = not wants_off
                    msg = (
                        "Dividi o texto em blocos numerados para facilitar a leitura."
                        if enabled_val
                        else "Juntei o texto em formato contínuo novamente."
                    )
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "toggle-chunks",
                                "params": {
                                    "command": "toggle_chunks",
                                    "enabled": enabled_val,
                                },
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                if has_any(("modo foco", "foco")) and can("ACTIVITY_ACTION"):
                    enabled_val = not wants_off
                    msg = (
                        "Ativei o modo foco para deixar a tela ainda mais limpa."
                        if enabled_val
                        else "Saí do modo foco."
                    )
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "toggle-focus",
                                "params": {
                                    "command": "toggle_focus",
                                    "enabled": enabled_val,
                                },
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                if has_any(("glossario", "significa", "o que e ")) and can("ACTIVITY_ACTION"):
                    msg = "Abri o glossário com o significado das palavras deste texto."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "glossary",
                                "params": {"command": "open_glossary", "text": raw_message.strip()},
                                "requires_confirmation": False,
                                "confidence": 0.95,
                            }
                        ],
                    )

                if has_any(("dica", "ajuda", "nao entendi", "explica")):
                    if has_any(("explica", "nao entendi")) and can("ACTIVITY_ACTION"):
                        msg = "Vou explicar a pergunta de um jeito bem claro."
                        return (
                            msg,
                            msg,
                            [
                                {
                                    "type": "ACTIVITY_ACTION",
                                    "target_id": "help-explain",
                                    "params": {"command": "explain_question"},
                                    "requires_confirmation": False,
                                    "confidence": 0.95,
                                }
                            ],
                        )
                    hint_action = (
                        [
                            {
                                "type": "REQUEST_HINT",
                                "target_id": "hint",
                                "params": {},
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ]
                        if can("REQUEST_HINT")
                        else []
                    )
                    msg = "Sem pressa! Vou te mostrar uma dica para localizar a resposta no texto."
                    return msg, msg, hint_action

                if has_any(("enunciado", "pergunta", "alternativa", "opcoes")) and can(
                    "ACTIVITY_ACTION"
                ):
                    msg = "Vou ler a pergunta e as alternativas agora."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "read-prompt",
                                "params": {"command": "read_prompt"},
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                read_text_tokens = (
                    "ler o texto",
                    "le o texto",
                    "ouvir o texto",
                    "ouvir texto",
                    "le para mim",
                    "le pra mim",
                    "ler para mim",
                    "ler pra mim",
                )
                if has_any(read_text_tokens) and can("ACTIVITY_ACTION"):
                    msg = "Vou ler o texto em voz alta acompanhando cada frase."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "ACTIVITY_ACTION",
                                "target_id": "read-text",
                                "params": {"command": "read_text"},
                                "requires_confirmation": False,
                                "confidence": 0.97,
                            }
                        ],
                    )

                if has_any(("proxima", "avancar", "seguir", "seguinte")) and can("NEXT_QUESTION"):
                    msg = "Avançando para a próxima questão."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "NEXT_QUESTION",
                                "target_id": None,
                                "params": {},
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                if has_any(("anterior", "questao anterior")) and can("PREVIOUS_QUESTION"):
                    msg = "Voltando para a questão anterior."
                    return (
                        msg,
                        msg,
                        [
                            {
                                "type": "PREVIOUS_QUESTION",
                                "target_id": None,
                                "params": {},
                                "requires_confirmation": False,
                                "confidence": 0.96,
                            }
                        ],
                    )

                # Selecionar alternativa A/B/C/D (e opcionalmente confirmar)
                opt_match = re.search(
                    r"\b(?:letra|opcao|alternativa)\s+([abcd])\b",
                    normalized,
                ) or re.search(
                    r"\b(?:marca(?:r)?|escolh(?:o|er))\s+(?:a\s+)?([abcd])(?:\b)(?!\s+(?:letra|opcao|alternativa)\b)",
                    normalized,
                )
                ordinal_map = {"primeira": "A", "segunda": "B", "terceira": "C", "quarta": "D"}
                chosen_opt: str | None = opt_match.group(1).upper() if opt_match else None
                if chosen_opt is None:
                    for ord_word, letter_id in ordinal_map.items():
                        if ord_word in normalized:
                            chosen_opt = letter_id
                            break

                wants_submit = has_any(("confirm", "enviar", "responder"))
                reading_actions: list[dict[str, Any]] = []
                if chosen_opt and f"opt_{chosen_opt}" in option_ids and can("SELECT_OPTION"):
                    reading_actions.append(
                        {
                            "type": "SELECT_OPTION",
                            "target_id": f"opt_{chosen_opt}",
                            "params": {"label": chosen_opt},
                            "requires_confirmation": False,
                            "confidence": 0.96,
                        }
                    )
                if wants_submit and can("SUBMIT_ANSWER"):
                    reading_actions.append(
                        {
                            "type": "SUBMIT_ANSWER",
                            "target_id": None,
                            "params": {},
                            "requires_confirmation": False,
                            "confidence": 0.96,
                        }
                    )
                if reading_actions:
                    if chosen_opt and wants_submit:
                        msg = f"Marquei e confirmei a alternativa {chosen_opt}."
                    elif chosen_opt:
                        msg = (
                            f"Marquei a alternativa {chosen_opt}{name_suffix}. "
                            "Diga confirmar ou toque em Confirmar resposta quando estiver pronto."
                        )
                    else:
                        msg = "Confirmando sua resposta agora."
                    return msg, msg, reading_actions

        # 1. Ativar / desativar preferências (ouvir, ler-maior, falar) e tema em qualquer tela
        disable_tokens = (
            "desativ",
            "deslig",
            "tira",
            "tirar",
            "remov",
            "para de",
            "sem ",
            "nao quero",
            "silenci",
            "mudo",
        )
        wants_disable = has_any(disable_tokens)
        wants_enable = has_any(("ativ", "lig", "coloc", "bot", "aument", "quero ", "deixa"))

        pref_actions: list[dict[str, Any]] = []
        pref_notes: list[str] = []
        stop_talking = has_any(("para de falar", "nao falar", "sem falar"))

        if can("SET_PREFERENCE"):
            ouvir_tokens = (
                "ouvir",
                "voz alta",
                "ler para mim",
                "para de falar",
                "nao falar",
                "silenci",
                "mudo",
                "narracao",
            )
            if has_any(ouvir_tokens) and (
                wants_disable or wants_enable or current_screen != "student_calibration"
            ):
                enabled_val = not wants_disable
                pref_actions.append(
                    {
                        "type": "SET_PREFERENCE",
                        "target_id": "ouvir",
                        "params": {"enabled": enabled_val},
                        "requires_confirmation": False,
                        "confidence": 0.96,
                    }
                )
                pref_notes.append(
                    "ativar a leitura em voz alta"
                    if enabled_val
                    else "desativar a fala automática"
                )

            large_tokens = (
                "ler maior",
                "letra maior",
                "letra grande",
                "texto maior",
                "texto grande",
                "aumentar letra",
                "aumentar a letra",
                "aumenta a letra",
                "aumenta letra",
            )
            if has_any(large_tokens) and (
                wants_disable or wants_enable or current_screen != "student_calibration"
            ):
                enabled_val = True if has_any(("aument",)) else not wants_disable
                pref_actions.append(
                    {
                        "type": "SET_PREFERENCE",
                        "target_id": "ler-maior",
                        "params": {"enabled": enabled_val},
                        "requires_confirmation": False,
                        "confidence": 0.96,
                    }
                )
                pref_notes.append(
                    "ativar letras maiores" if enabled_val else "voltar as letras ao tamanho padrão"
                )

            falar_tokens = ("falar com", "modo falar", "microfone automatico", "falar")
            if not stop_talking and has_any(falar_tokens) and (wants_disable or wants_enable):
                enabled_val = not wants_disable
                pref_actions.append(
                    {
                        "type": "SET_PREFERENCE",
                        "target_id": "falar",
                        "params": {"enabled": enabled_val},
                        "requires_confirmation": False,
                        "confidence": 0.95,
                    }
                )
                pref_notes.append(
                    "ativar a interação por voz"
                    if enabled_val
                    else "desativar a escuta automática"
                )

        light_tokens = (
            "tema claro",
            "modo claro",
            "fundo claro",
            "tela clara",
            "deixa claro",
            "cor clara",
        )
        dark_tokens = (
            "tema escuro",
            "modo escuro",
            "fundo escuro",
            "tela escura",
            "deixa escuro",
            "noturno",
        )
        if has_any(light_tokens) or normalized in ("claro", "branco"):
            if can("SET_PREFERENCE"):
                pref_actions.append(
                    {
                        "type": "SET_PREFERENCE",
                        "target_id": "theme",
                        "params": {"theme": "light"},
                        "requires_confirmation": False,
                        "confidence": 0.96,
                    }
                )
                pref_notes.append("mudar para o tema claro")
            else:
                msg = "Pronto! Mudei para o tema claro."
                return msg, msg, select_or_highlight("theme-light")
        elif has_any(dark_tokens) or normalized in ("escuro", "preto"):
            if can("SET_PREFERENCE"):
                pref_actions.append(
                    {
                        "type": "SET_PREFERENCE",
                        "target_id": "theme",
                        "params": {"theme": "dark"},
                        "requires_confirmation": False,
                        "confidence": 0.96,
                    }
                )
                pref_notes.append("ativar o tema escuro")
            else:
                msg = "Pronto! Ativei o tema escuro."
                return msg, msg, select_or_highlight("theme-dark")

        if pref_actions:
            summary = " e ".join(pref_notes)
            msg = f"Certo! Vou {summary} para você agora."
            return msg, msg, pref_actions

        # 2. Sair / desvincular conta
        exit_tokens = (
            "sair da conta",
            "desvincular",
            "encerrar",
            "trocar aluno",
            "trocar conta",
            "sair",
        )
        if has_any(exit_tokens):
            actions: list[dict[str, Any]] = []
            if can("EXIT_ACTIVITY"):
                actions.append(
                    {
                        "type": "EXIT_ACTIVITY",
                        "target_id": "unlink",
                        "params": {},
                        "requires_confirmation": True,
                        "confidence": 0.95,
                    }
                )
            msg = "Vou abrir a confirmação para sair da sua conta, tudo bem?"
            return msg, msg, actions

        # 3. Repetir orientação da tela
        repeat_tokens = (
            "repete",
            "repetir",
            "ouvir de novo",
            "fala de novo",
            "le de novo",
            "nao ouvi",
        )
        if has_any(repeat_tokens):
            actions = []
            if can("REPEAT_AUDIO"):
                actions.append(
                    {
                        "type": "REPEAT_AUDIO",
                        "target_id": current_screen,
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.97,
                    }
                )
            msg = "Claro! Vou repetir para você."
            return msg, msg, actions

        # 4. Comandos específicos da tela de Ajustes / Calibragem
        if current_screen == "student_calibration":
            apply_tokens = (
                "aplicar",
                "pronto",
                "salvar",
                "confirmar",
                "tudo certo",
                "pode continuar",
                "continuar",
                "estudar",
                "estudos",
            )
            if has_any(apply_tokens):
                msg = "Perfeito! Vou aplicar seus ajustes e abrir os estudos."
                return msg, msg, select_or_highlight("finish")
            larger_tokens = (
                "ler maior",
                "letra maior",
                "letra grande",
                "aumentar",
                "enxergar",
                "maior",
            )
            if has_any(larger_tokens):
                msg = "Certo! Ajustei o tamanho das letras."
                return msg, msg, select_or_highlight("ler-maior")
            if has_any(("ouvir", "voz alta", "ler para mim", "leitura automatica")):
                msg = "Certo! Ajustei o acompanhamento em voz alta."
                return msg, msg, select_or_highlight("ouvir")
            if has_any(("falar", "microfone", "comando de voz", "por voz")):
                msg = "Certo! Ajustei a interação por voz."
                return msg, msg, select_or_highlight("falar")
            if has_any(("voltar", "inicio", "anterior")):
                actions = (
                    [
                        {
                            "type": "NAVIGATE",
                            "target_id": "back",
                            "params": {"route": "back"},
                            "requires_confirmation": False,
                            "confidence": 0.95,
                        }
                    ]
                    if can("NAVIGATE")
                    else []
                )
                msg = "Tudo bem! Voltando para a tela anterior."
                return msg, msg, actions

        # 5. Comandos específicos da tela de Estudos (Sessão)
        if current_screen == "student_session":
            exp_tokens = (
                "experiencia",
                "alfabeto",
                "vogais",
                "vogal",
                "letras",
                "palavras",
                "soletrar",
                "soletracao",
                "alfabetizacao",
                "primeira",
            )
            if has_any(exp_tokens):
                msg = f"Perfeito! Abrindo Alfabeto e Palavras para você{name_suffix}."
                return msg, msg, select_or_highlight("experiencia")
            if has_any(("leitura", "texto", "textos", "compreensao", "segunda")):
                msg = f"Certo! Destaquei Leitura e Compreensão para você{name_suffix}."
                return msg, msg, select_or_highlight("leitura")
            adjust_tokens = (
                "ajuste",
                "ajustes",
                "configura",
                "calibrar",
                "preferencia",
                "letra maior",
                "aumentar letra",
            )
            if has_any(adjust_tokens):
                actions = (
                    [
                        {
                            "type": "NAVIGATE",
                            "target_id": "adjust",
                            "params": {"route": "/student/calibration"},
                            "requires_confirmation": False,
                            "confidence": 0.96,
                        }
                    ]
                    if can("NAVIGATE")
                    else []
                )
                msg = "Abrindo seus ajustes agora."
                return msg, msg, actions
            if has_any(("voltar", "inicio", "tela inicial")):
                actions = (
                    [
                        {
                            "type": "NAVIGATE",
                            "target_id": "welcome",
                            "params": {"route": "/student/welcome"},
                            "requires_confirmation": False,
                            "confidence": 0.95,
                        }
                    ]
                    if can("NAVIGATE")
                    else []
                )
                msg = "Voltando para a tela inicial."
                return msg, msg, actions

        # 6. Comandos específicos da tela de Boas-vindas
        if current_screen == "student_welcome":
            if has_any(("ajuste", "ajustes", "configura", "calibrar", "preferencia")):
                actions = (
                    [
                        {
                            "type": "NAVIGATE",
                            "target_id": "calibration",
                            "params": {"route": "/student/calibration"},
                            "requires_confirmation": False,
                            "confidence": 0.96,
                        }
                    ]
                    if can("NAVIGATE")
                    else []
                )
                msg = "Abrindo seus ajustes agora."
                return msg, msg, actions
            start_tokens = (
                "comecar",
                "continuar",
                "estudar",
                "estudos",
                "vamos",
                "iniciar",
                "avancar",
                "entrar",
                "sim",
            )
            if has_any(start_tokens):
                route = "/student/session" if is_calibrated else "/student/calibration"
                actions = (
                    [
                        {
                            "type": "NAVIGATE",
                            "target_id": "cta",
                            "params": {"route": route},
                            "requires_confirmation": False,
                            "confidence": 0.96,
                        }
                    ]
                    if can("NAVIGATE")
                    else []
                )
                msg = (
                    "Vamos lá! Abrindo seus estudos agora."
                    if is_calibrated
                    else "Vamos lá! Primeiro vamos deixar a tela do seu jeito."
                )
                return msg, msg, actions

        # 7. Ajuda contextual da tela atual
        help_tokens = (
            "ajuda",
            "nao entendi",
            "o que tem",
            "o que posso",
            "como funciona",
            "onde estou",
            "dica",
        )
        if has_any(help_tokens):
            actions = (
                [
                    {
                        "type": "REQUEST_HINT",
                        "target_id": current_screen,
                        "params": {},
                        "requires_confirmation": False,
                        "confidence": 0.94,
                    }
                ]
                if can("REQUEST_HINT")
                else []
            )
            if current_screen == "student_calibration":
                msg = (
                    "Aqui nos ajustes você pode dizer ouvir, ler maior, falar, "
                    "tema claro ou tema escuro. Quando terminar, diga aplicar."
                )
            elif current_screen == "student_session":
                msg = (
                    "Aqui estão seus estudos. Você pode dizer experiência, "
                    "leitura, ajustes, tema claro ou voltar."
                )
            else:
                msg = (
                    "Você está na tela inicial. Pode dizer começar para seguir, "
                    "ajustes para mudar a tela, ou sair da conta."
                )
            return msg, msg, actions

        # 8. Saudação / teste de microfone
        greeting_tokens = (
            "oi",
            "ola",
            "alo",
            "bom dia",
            "boa tarde",
            "boa noite",
            "tudo bem",
            "claria",
            "me ouvindo",
            "me ouve",
            "testando",
            "teste",
        )
        if has_any(greeting_tokens):
            msg = (
                f"Estou te ouvindo perfeitamente{name_suffix}! "
                "Pode me dizer o que você quer abrir ou ajustar agora."
            )
            return msg, msg, []

        # 9. Resposta acolhedora confirmando o que foi ouvido + sugestões curtas da tela
        screen_hints = {
            "student_welcome": "começar, ajustes ou repetir",
            "student_calibration": "ouvir, ler maior, falar, tema claro ou aplicar",
            "student_session": "experiência, leitura, ajustes ou voltar",
        }.get(current_screen, "ajuda ou voltar")
        clean_heard = raw_message.strip()
        msg = f"Eu ouvi: {clean_heard}. Se quiser controlar a tela, pode dizer {screen_hints}."
        return msg, msg, []


class MockTTSAdapter:
    """Adapter determinístico de TTS que produz áudio WAV válido em memória."""

    def __init__(self, default_voice_id: str = "mock-layla") -> None:
        self._default_voice_id = default_voice_id

    @property
    def mime_type(self) -> str:
        return "audio/wav"

    async def synthesize(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speech_rate: float = 1.0,
    ) -> TTSSynthesisResult:
        _ = (text, speech_rate)
        audio = _build_silent_wav()
        return TTSSynthesisResult(
            audio_bytes=audio,
            mime_type=self.mime_type,
            voice_id=voice_id or self._default_voice_id,
            provider="mock:tts",
        )

    async def stream(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speech_rate: float = 1.0,
    ) -> AsyncIterator[bytes]:
        result = await self.synthesize(text, voice_id=voice_id, speech_rate=speech_rate)
        yield result.audio_bytes


class MockSTTAdapter:
    """Adapter determinístico de STT para testes automatizados e desenvolvimento offline."""

    PREFIX = b"MOCK_TRANSCRIPT:"

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.m4a",
        content_type: str | None = None,
        language: str = "pt",
    ) -> STTTranscriptionResult:
        _ = (filename, content_type)
        if not audio_bytes:
            return STTTranscriptionResult(
                text="",
                language=language,
                confidence=0.0,
                duration_seconds=0.0,
                provider="mock:stt",
            )

        if audio_bytes.startswith(self.PREFIX):
            decoded = audio_bytes[len(self.PREFIX) :].decode("utf-8", errors="ignore").strip()
            return STTTranscriptionResult(
                text=decoded,
                language=language,
                confidence=0.98 if decoded else 0.0,
                duration_seconds=1.2,
                provider="mock:stt",
            )

        return STTTranscriptionResult(
            text="marca a letra B",
            language=language,
            confidence=0.95,
            duration_seconds=1.5,
            provider="mock:stt",
        )
