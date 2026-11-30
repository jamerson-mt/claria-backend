"""Rotas HTTP do módulo Access para pareamento de tablets, turmas, alunos e chamadas.

Fronteira arquitetural: 100% isolado de app.modules.agent e app.adapters.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.access.models import AccessUser
from app.modules.access.schemas import (
    AdminClassroomDetail,
    AdminOverviewResponse,
    ClassroomCreateRequest,
    ClassroomSummary,
    ClassroomUpdateTeachersRequest,
    LiveClassSessionResponse,
    LoginRequest,
    LoginResponse,
    PairTabletRequest,
    PublicClassroomSummary,
    StudentCalibrationSyncRequest,
    StudentCreateRequest,
    StudentResponse,
    StudentUpdateDifficultiesRequest,
    TabletRegisterRequest,
    TabletStatusResponse,
    TeacherCreateRequest,
    UnpairStudentRequest,
    UserSummary,
)
from app.modules.access.service import (
    AccessService,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)

router = APIRouter()


def get_access_service(db: Annotated[AsyncSession, Depends(get_db)]) -> AccessService:
    """Fábrica FastAPI de injeção do AccessService."""
    return AccessService(db=db)


AccessServiceDep = Annotated[AccessService, Depends(get_access_service)]


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticação necessária. Envie o token Bearer.",
        )
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cabeçalho Authorization inválido. Use 'Bearer <token>'.",
        )
    return parts[1].strip()


def _handle_access_error(exc: Exception) -> None:
    if isinstance(exc, UnauthorizedError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    if isinstance(exc, ForbiddenError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    raise exc


async def get_current_user(
    service: AccessServiceDep,
    authorization: Annotated[str | None, Header()] = None,
) -> AccessUser:
    """Valida o Bearer token e retorna o usuário autenticado (professor ou gestor)."""
    token = _extract_bearer_token(authorization)
    try:
        return await service.get_user_by_token(token)
    except UnauthorizedError as exc:
        _handle_access_error(exc)
        raise


CurrentUserDep = Annotated[AccessUser, Depends(get_current_user)]


# ---------------------------------------------------------------------------
# Autenticação
# ---------------------------------------------------------------------------


@router.post("/auth/login", response_model=LoginResponse)
async def login(request: LoginRequest, service: AccessServiceDep) -> LoginResponse:
    """Autentica professor ou gestor escolar e emite sessão Bearer."""
    try:
        return await service.login(request)
    except (UnauthorizedError, ForbiddenError) as exc:
        _handle_access_error(exc)
        raise


@router.get("/auth/me", response_model=UserSummary)
async def get_me(current_user: CurrentUserDep) -> UserSummary:
    """Retorna o perfil do usuário autenticado na sessão atual."""
    return UserSummary.model_validate(current_user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    service: AccessServiceDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    """Encerra a sessão autenticada atual."""
    token = _extract_bearer_token(authorization)
    await service.logout(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Tablet do Aluno (Acesso Zero-Atrito)
# ---------------------------------------------------------------------------


@router.get("/public/classrooms", response_model=list[PublicClassroomSummary])
async def list_public_classrooms(service: AccessServiceDep) -> list[PublicClassroomSummary]:
    """Lista turmas ativas para vinculação do tablet compartilhado da sala."""
    return await service.list_public_classrooms()


@router.post("/tablets/register", response_model=TabletStatusResponse)
async def register_tablet(
    request: TabletRegisterRequest, service: AccessServiceDep
) -> TabletStatusResponse:
    """Registra (ou retoma) um tablet na turma e devolve seu número de 2 dígitos."""
    try:
        return await service.register_tablet(request)
    except (NotFoundError, ConflictError) as exc:
        _handle_access_error(exc)
        raise


@router.get("/tablets/{pairing_id}/status", response_model=TabletStatusResponse)
async def get_tablet_status(
    pairing_id: str, service: AccessServiceDep
) -> TabletStatusResponse:
    """Consulta em tempo real se o professor liberou o tablet (ou se gerou novo código)."""
    try:
        return await service.get_tablet_status_by_pairing(pairing_id)
    except NotFoundError as exc:
        _handle_access_error(exc)
        raise


@router.post("/tablets/{pairing_id}/release", status_code=status.HTTP_204_NO_CONTENT)
async def release_tablet_pairing(
    pairing_id: str, service: AccessServiceDep
) -> Response:
    """Desvincula o aluno diretamente pelo tablet, encerrando o número atual."""
    try:
        await service.release_tablet_pairing(pairing_id)
    except NotFoundError as exc:
        _handle_access_error(exc)
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tablets/device/{device_id}/status", response_model=TabletStatusResponse)
async def get_tablet_status_by_device(
    device_id: str,
    service: AccessServiceDep,
    classroom_id: Annotated[str | None, Query()] = None,
) -> TabletStatusResponse:
    """Consulta o estado ativo de pareamento usando o identificador persistido do dispositivo."""
    try:
        return await service.get_tablet_status_by_device(device_id, classroom_id=classroom_id)
    except NotFoundError as exc:
        _handle_access_error(exc)
        raise


@router.post("/students/{student_id}/calibration", response_model=StudentResponse)
async def sync_student_calibration(
    student_id: str,
    request: StudentCalibrationSyncRequest,
    service: AccessServiceDep,
) -> StudentResponse:
    """Atualiza o status de calibragem e preferências do aluno no registro da turma."""
    try:
        return await service.sync_student_calibration(student_id, request)
    except NotFoundError as exc:
        _handle_access_error(exc)
        raise


# ---------------------------------------------------------------------------
# Professor (Minhas Turmas, Chamada ao Vivo & Dificuldades)
# ---------------------------------------------------------------------------


@router.get("/teacher/classrooms", response_model=list[ClassroomSummary])
async def list_teacher_classrooms(
    current_user: CurrentUserDep, service: AccessServiceDep
) -> list[ClassroomSummary]:
    """Lista turmas atribuídas ao professor autenticado (ou todas, se gestor)."""
    return await service.list_teacher_classrooms(current_user)


@router.get("/classrooms/{classroom_id}/live", response_model=LiveClassSessionResponse)
async def get_live_classroom(
    classroom_id: str,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> LiveClassSessionResponse:
    """Retorna tablets aguardando na sala e alunos matriculados da turma em tempo real."""
    try:
        return await service.get_live_classroom(classroom_id, current_user)
    except (NotFoundError, ForbiddenError) as exc:
        _handle_access_error(exc)
        raise


@router.post("/classrooms/{classroom_id}/pair", response_model=LiveClassSessionResponse)
async def pair_tablet(
    classroom_id: str,
    request: PairTabletRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> LiveClassSessionResponse:
    """Libera um tablet aguardando vinculando-o ao aluno matriculado (fluxo em 2 toques)."""
    try:
        return await service.pair_tablet(classroom_id, request, current_user)
    except (NotFoundError, ForbiddenError, ConflictError) as exc:
        _handle_access_error(exc)
        raise


@router.post("/classrooms/{classroom_id}/unpair", response_model=LiveClassSessionResponse)
async def unpair_student(
    classroom_id: str,
    request: UnpairStudentRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> LiveClassSessionResponse:
    """Desvincula o aluno do tablet e rotaciona automaticamente para um novo código."""
    try:
        return await service.unpair_student(classroom_id, request, current_user)
    except (NotFoundError, ForbiddenError, ConflictError) as exc:
        _handle_access_error(exc)
        raise


@router.patch(
    "/classrooms/{classroom_id}/students/{student_id}/difficulties",
    response_model=StudentResponse,
)
async def update_student_difficulties(
    classroom_id: str,
    student_id: str,
    request: StudentUpdateDifficultiesRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> StudentResponse:
    """Adiciona ou atualiza dificuldades e sinais iniciais para a IA de um aluno matriculado."""
    try:
        return await service.update_student_difficulties(
            classroom_id, student_id, request, current_user
        )
    except (NotFoundError, ForbiddenError) as exc:
        _handle_access_error(exc)
        raise


# ---------------------------------------------------------------------------
# Gestor Escolar / Administrador (MVP)
# ---------------------------------------------------------------------------


@router.get("/admin/overview", response_model=AdminOverviewResponse)
async def get_admin_overview(
    current_user: CurrentUserDep, service: AccessServiceDep
) -> AdminOverviewResponse:
    """Retorna visão geral da escola (turmas, professores e matrículas) para o gestor."""
    try:
        return await service.get_admin_overview(current_user)
    except ForbiddenError as exc:
        _handle_access_error(exc)
        raise


@router.get("/admin/teachers", response_model=list[UserSummary])
async def list_teachers(
    current_user: CurrentUserDep, service: AccessServiceDep
) -> list[UserSummary]:
    """Lista professores cadastrados na escola."""
    try:
        return await service.list_teachers(current_user)
    except ForbiddenError as exc:
        _handle_access_error(exc)
        raise


@router.post(
    "/admin/teachers",
    response_model=UserSummary,
    status_code=status.HTTP_201_CREATED,
)
async def create_teacher(
    request: TeacherCreateRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> UserSummary:
    """Cadastra um novo professor na escola."""
    try:
        return await service.create_teacher(request, current_user)
    except (ForbiddenError, ConflictError) as exc:
        _handle_access_error(exc)
        raise


@router.post(
    "/admin/classrooms",
    response_model=AdminClassroomDetail,
    status_code=status.HTTP_201_CREATED,
)
async def create_classroom(
    request: ClassroomCreateRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> AdminClassroomDetail:
    """Cria uma nova turma e associa professores iniciais."""
    try:
        return await service.create_classroom(request, current_user)
    except (ForbiddenError, ConflictError) as exc:
        _handle_access_error(exc)
        raise


@router.patch("/admin/classrooms/{classroom_id}/teachers", response_model=ClassroomSummary)
async def update_classroom_teachers(
    classroom_id: str,
    request: ClassroomUpdateTeachersRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> ClassroomSummary:
    """Define quais professores estão adicionados à turma."""
    try:
        return await service.update_classroom_teachers(classroom_id, request, current_user)
    except (ForbiddenError, NotFoundError) as exc:
        _handle_access_error(exc)
        raise


@router.post(
    "/admin/classrooms/{classroom_id}/students",
    response_model=StudentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def enroll_student(
    classroom_id: str,
    request: StudentCreateRequest,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> StudentResponse:
    """Matricula um aluno em uma turma existente."""
    try:
        return await service.enroll_student(classroom_id, request, current_user)
    except (ForbiddenError, NotFoundError) as exc:
        _handle_access_error(exc)
        raise


@router.delete("/admin/students/{student_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_student(
    student_id: str,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
) -> Response:
    """Remove matrícula de um aluno (liberando eventual tablet pareado)."""
    try:
        await service.remove_student(student_id, current_user)
    except (ForbiddenError, NotFoundError) as exc:
        _handle_access_error(exc)
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)
