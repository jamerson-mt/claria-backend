"""Rotas HTTP do módulo Agent para calibragem, interações pedagógicas e telemetria MAPE-K."""

from collections import deque
from time import monotonic
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import (
    AdapterConfigurationError,
    AdapterExecutionError,
    AIAdapterBundle,
    get_ai_adapters,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.modules.agent.pedagogic_service import PedagogicService
from app.modules.agent.schemas import (
    AgentInteractionResponse,
    AgentInteractRequest,
    AlphabetValidateRequest,
    AlphabetValidateResponse,
    CalibrationRequest,
    CalibrationResponse,
    SpeakRequest,
    SpeechPayload,
    StudentProfileResponse,
    TelemetryBatchRequest,
    TelemetryResponse,
    VoiceInteractPayload,
)

router = APIRouter()

_RATE_LIMIT_WINDOW_SECONDS = 60.0
_RATE_LIMIT_BUCKETS: dict[str, deque[float]] = {}


def enforce_agent_rate_limit(request: Request) -> None:
    """Limita requisições excessivas nas rotas de IA para proteger custos em produção."""
    settings = get_settings()
    if settings.app_env == "test" or settings.agent_rate_limit_per_minute <= 0:
        return

    forwarded_for = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_key = forwarded_for or (request.client.host if request.client else "unknown")
    now = monotonic()
    bucket = _RATE_LIMIT_BUCKETS.setdefault(client_key, deque())
    cutoff = now - _RATE_LIMIT_WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.popleft()

    if len(bucket) >= settings.agent_rate_limit_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas requisições em sequência. Aguarde alguns segundos e tente novamente.",
        )
    bucket.append(now)


RateLimitDep = Annotated[None, Depends(enforce_agent_rate_limit)]


def get_pedagogic_service(
    db: Annotated[AsyncSession, Depends(get_db)],
    adapters: Annotated[AIAdapterBundle, Depends(get_ai_adapters)],
) -> PedagogicService:
    """Fábrica FastAPI de injeção do PedagogicService com adapters desacoplados."""
    return PedagogicService(db=db, adapters=adapters)


PedagogicServiceDep = Annotated[PedagogicService, Depends(get_pedagogic_service)]


def _raise_adapter_http_error(exc: Exception) -> None:
    if isinstance(exc, AdapterConfigurationError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if isinstance(exc, AdapterExecutionError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    raise exc


@router.post("/calibrate", response_model=CalibrationResponse)
async def calibrate_student(
    request: CalibrationRequest,
    service: PedagogicServiceDep,
) -> CalibrationResponse:
    """Calibra (ou recalibra) o perfil adaptativo inicial do estudante na EJA."""
    try:
        return await service.calibrate_student(request)
    except (AdapterConfigurationError, AdapterExecutionError) as exc:
        _raise_adapter_http_error(exc)
        raise


@router.get("/profile/{student_id}", response_model=StudentProfileResponse)
async def get_student_profile(
    student_id: str,
    service: PedagogicServiceDep,
) -> StudentProfileResponse:
    """Retorna o estado atual da base de conhecimento MAPE-K do estudante."""
    profile = await service.get_student_profile(student_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Perfil adaptativo não encontrado para o estudante '{student_id}'.",
        )
    return profile


@router.post("/telemetry", response_model=TelemetryResponse)
async def ingest_telemetry(
    request: TelemetryBatchRequest,
    service: PedagogicServiceDep,
) -> TelemetryResponse:
    """Recebe telemetria do frontend, executa o ciclo MAPE-K e devolve adaptações."""
    try:
        return await service.process_telemetry(request)
    except (AdapterConfigurationError, AdapterExecutionError) as exc:
        _raise_adapter_http_error(exc)
        raise


@router.post("/interact", response_model=AgentInteractionResponse)
async def interact_text(
    request: AgentInteractRequest,
    service: PedagogicServiceDep,
    _rate_limit: RateLimitDep,
) -> AgentInteractionResponse:
    """Processa uma interação textual com retorno unificado (adaptações, ações e voz)."""
    try:
        return await service.interact_text(request)
    except (AdapterConfigurationError, AdapterExecutionError) as exc:
        _raise_adapter_http_error(exc)
        raise


@router.post("/interact/voice", response_model=AgentInteractionResponse)
async def interact_voice(
    audio: Annotated[
        UploadFile,
        File(
            description=(
                "Áudio gravado no app React Native ou web (m4a/mp4/wav/aac/3gp/ogg/webm)"
            )
        ),
    ],
    payload: Annotated[
        str,
        Form(
            description=(
                "JSON compatível com VoiceInteractPayload "
                "(student_id, ui_context, telemetry)."
            )
        ),
    ],
    service: PedagogicServiceDep,
    _rate_limit: RateLimitDep,
) -> AgentInteractionResponse:
    """Recebe áudio do aluno, transcreve com Whisper local e devolve ações/adaptações/voz."""
    try:
        parsed_payload = VoiceInteractPayload.model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

    max_bytes = max(1, get_settings().max_voice_upload_mb) * 1024 * 1024
    audio_bytes = await audio.read(max_bytes + 1)
    if len(audio_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="O áudio enviado excede o tamanho máximo permitido.",
        )
    try:
        return await service.interact_voice(
            audio_bytes=audio_bytes,
            filename=audio.filename or "audio.m4a",
            content_type=audio.content_type,
            payload=parsed_payload,
        )
    except (AdapterConfigurationError, AdapterExecutionError) as exc:
        _raise_adapter_http_error(exc)
        raise


@router.get("/audio/{audio_id}")
async def get_generated_audio(
    audio_id: str,
    service: PedagogicServiceDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    """Entrega o áudio TTS em cache com suporte real a HTTP Range (ExoPlayer/AVPlayer)."""
    cached = service.get_cached_audio(audio_id)
    if cached is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Áudio não encontrado ou expirado.",
        )

    data = cached.audio_bytes
    total = len(data)
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=300",
    }

    if range_header and range_header.startswith("bytes="):
        spec = range_header.removeprefix("bytes=").split(",")[0].strip()
        start_str, _, end_str = spec.partition("-")
        try:
            start = int(start_str) if start_str else 0
            end = int(end_str) if end_str else total - 1
        except ValueError:
            start, end = 0, total - 1
        if 0 <= start < total:
            end = min(end, total - 1)
            chunk = data[start : end + 1]
            return Response(
                content=chunk,
                status_code=status.HTTP_206_PARTIAL_CONTENT,
                media_type=cached.mime_type,
                headers={
                    **base_headers,
                    "Content-Range": f"bytes {start}-{end}/{total}",
                    "Content-Length": str(len(chunk)),
                },
            )

    return Response(
        content=data,
        media_type=cached.mime_type,
        headers={
            **base_headers,
            "Content-Length": str(total),
        },
    )


@router.post("/alphabet/validate", response_model=AlphabetValidateResponse)
async def validate_alphabet_word(
    request: AlphabetValidateRequest,
    service: PedagogicServiceDep,
    _rate_limit: RateLimitDep,
) -> AlphabetValidateResponse:
    """Valida e modera uma letra ou palavra digitada na atividade de Alfabeto."""
    return await service.validate_alphabet_input(request)


@router.post("/speak/prepare", response_model=SpeechPayload)
async def prepare_speech(
    request: SpeakRequest,
    service: PedagogicServiceDep,
    _rate_limit: RateLimitDep,
) -> SpeechPayload:
    """Sintetiza a voz Layla no backend (com cache) e devolve audio_url pronto para o app."""
    try:
        return await service.prepare_speech(request)
    except (AdapterConfigurationError, AdapterExecutionError) as exc:
        _raise_adapter_http_error(exc)
        raise


@router.post("/speak")
async def speak_text(
    request: SpeakRequest,
    service: PedagogicServiceDep,
    _rate_limit: RateLimitDep,
) -> StreamingResponse:
    """Endpoint seguro de streaming TTS via backend (ElevenLabs ou Mock), sem expor chaves."""
    stream = service.stream_speech(request)
    try:
        first_chunk = await anext(stream, None)
    except (AdapterConfigurationError, AdapterExecutionError) as exc:
        _raise_adapter_http_error(exc)
        raise

    async def _chunk_iterator():
        if first_chunk:
            yield first_chunk
        async for chunk in stream:
            yield chunk

    return StreamingResponse(_chunk_iterator(), media_type=service.tts_mime_type)
