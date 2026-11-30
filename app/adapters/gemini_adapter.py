"""Adapter de integração com o Google Gemini para geração e adaptação pedagógica de texto."""

from typing import Any

from google import genai
from pydantic import ValidationError

from app.adapters.interfaces import (
    AdapterConfigurationError,
    AdapterExecutionError,
    LLMGenerationRequest,
    LLMGenerationResult,
    TModel,
)


def _default_thinking_level(model: str) -> str:
    """Seleciona o menor thinking_level compatível com o modelo para voz em tempo real."""
    lower = model.lower()
    if "flash-lite" in lower or "3.6-flash" in lower or "3-flash" in lower:
        return "minimal"
    return "low"


class GeminiLLMAdapter:
    """Adapter assíncrono usando a Google Gemini Interactions API com Structured Output."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        thinking_level: str | None = None,
    ) -> None:
        if not api_key.strip():
            raise AdapterConfigurationError(
                "GEMINI_API_KEY não configurada. Defina a chave no .env ou use USE_MOCK_AI=true."
            )
        self._model = model
        self._thinking_level = (thinking_level or _default_thinking_level(model)).strip().lower()
        self._client = genai.Client(
            api_key=api_key,
            http_options={"timeout": 20_000},
        )

    async def generate_structured(
        self,
        request: LLMGenerationRequest[TModel],
    ) -> LLMGenerationResult[TModel]:
        """Executa uma interação estruturada no Gemini e valida o JSON via Pydantic."""
        base_kwargs: dict[str, Any] = {
            "model": self._model,
            "system_instruction": request.system_instruction,
            "input": request.user_input,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": request.response_schema.model_json_schema(),
            },
            "generation_config": {
                "temperature": request.temperature,
                "thinking_level": self._thinking_level,
            },
        }
        kwargs = dict(base_kwargs)
        if request.previous_interaction_id:
            kwargs["previous_interaction_id"] = request.previous_interaction_id

        try:
            interaction = await self._client.aio.interactions.create(**kwargs)
        except Exception as exc:
            # Se o previous_interaction_id expirou ou veio de outro modelo, tenta turno limpo
            if request.previous_interaction_id:
                try:
                    interaction = await self._client.aio.interactions.create(**base_kwargs)
                except Exception as retry_exc:
                    raise AdapterExecutionError(
                        f"Falha ao chamar Gemini Interactions API ({self._model}): {retry_exc}"
                    ) from retry_exc
            else:
                raise AdapterExecutionError(
                    f"Falha ao chamar Gemini Interactions API ({self._model}): {exc}"
                ) from exc

        raw_text = (getattr(interaction, "output_text", None) or "").strip()
        if not raw_text:
            raise AdapterExecutionError(
                "Gemini Interactions API retornou resposta textual vazia."
            )

        try:
            parsed = request.response_schema.model_validate_json(raw_text)
        except ValidationError as exc:
            raise AdapterExecutionError(
                f"Saída JSON do Gemini não respeitou o schema esperado: {exc}"
            ) from exc

        return LLMGenerationResult(
            parsed=parsed,
            raw_text=raw_text,
            interaction_id=getattr(interaction, "id", None),
            provider=f"gemini:{self._model}",
        )
