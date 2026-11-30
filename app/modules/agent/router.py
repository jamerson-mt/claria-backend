"""Rotas HTTP do módulo Agent para calibragem, interações pedagógicas e telemetria MAPE-K."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import (
    AdapterConfigurationError,
    AdapterExecutionError,
    AIAdapterBundle,
    get_ai_adapters,
)
from app.core.database import get_db
from app.modules.agent.pedagogic_service import PedagogicService
from app.modules.agent.schemas import (
    AgentInteractionResponse,
    AgentInteractRequest,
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
) -> AgentInteractionResponse:
    """Recebe áudio do aluno, transcreve com Whisper local e devolve ações/adaptações/voz."""
    try:
        parsed_payload = VoiceInteractPayload.model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

    audio_bytes = await audio.read()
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
) -> Response:
    """Entrega o áudio TTS em cache por URI direta para ExoPlayer/AVPlayer (React Native)."""
    cached = service.get_cached_audio(audio_id)
    if cached is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Áudio não encontrado ou expirado.",
        )
    return Response(
        content=cached.audio_bytes,
        media_type=cached.mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=300",
        },
    )


@router.post("/speak/prepare", response_model=SpeechPayload)
async def prepare_speech(
    request: SpeakRequest,
    service: PedagogicServiceDep,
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
