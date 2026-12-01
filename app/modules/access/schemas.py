"""Contratos de entrada e saída (DTOs Pydantic) do módulo Access."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class UserRole(StrEnum):
    """Perfis de acesso autenticado da equipe escolar."""

    ADMIN = "admin"
    TEACHER = "teacher"


class ClassroomShift(StrEnum):
    """Turno escolar da turma."""

    MANHA = "manha"
    TARDE = "tarde"
    NOITE = "noite"


class AgeGroup(StrEnum):
    """Faixa etária do estudante (Ensino Fundamental e EJA)."""

    CHILD = "6–10"
    PRE_TEEN = "11–14"
    YOUNG_ADULT = "15–29"
    ADULT = "30–59"
    SENIOR = "60+"


class TabletStatus(StrEnum):
    """Estado do ciclo de pareamento do tablet compartilhado."""

    WAITING = "waiting"
    PAIRED = "paired"
    RELEASED = "released"


# ---------------------------------------------------------------------------
# Autenticação (Professor & Gestor Escolar)
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    """Credenciais de acesso para professor ou gestor escolar."""

    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=3, max_length=128)
    expected_role: UserRole | None = None


class UserSummary(BaseModel):
    """Resumo público de um usuário da equipe escolar."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: str
    role: UserRole
    school_name: str


class LoginResponse(BaseModel):
    """Resposta de autenticação com Bearer token e perfil do usuário."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserSummary


# ---------------------------------------------------------------------------
# Alunos & Dificuldades / Sinais Iniciais
# ---------------------------------------------------------------------------


class StudentResponse(BaseModel):
    """Representação completa do estudante na turma e no pareamento."""

    id: str
    classroom_id: str
    preferred_name: str
    full_name: str | None = None
    age_group: str
    difficulties: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    calibrated: bool = False
    paired_code: str | None = None
    pairing_id: str | None = None


class StudentCreateRequest(BaseModel):
    """Matrícula de novo aluno em uma turma pelo gestor escolar."""

    preferred_name: str = Field(min_length=2, max_length=100)
    full_name: str | None = Field(default=None, max_length=160)
    age_group: AgeGroup = AgeGroup.ADULT
    difficulties: list[str] = Field(default_factory=list, max_length=12)


class StudentUpdateDifficultiesRequest(BaseModel):
    """Atualização das dificuldades / sinais iniciais de acessibilidade pelo professor ou gestor."""

    difficulties: list[str] = Field(default_factory=list, max_length=12)


class StudentCalibrationSyncRequest(BaseModel):
    """Sincronização do status de calibragem concluída pelo estudante no tablet."""

    preferences: list[str] = Field(default_factory=list, max_length=12)
    calibrated: bool = True


# ---------------------------------------------------------------------------
# Turmas & Professores
# ---------------------------------------------------------------------------


class TeacherCreateRequest(BaseModel):
    """Cadastro de novo professor pelo gestor escolar."""

    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=6, max_length=128)


class PublicClassroomSummary(BaseModel):
    """Resumo público de turma para vinculação inicial de um tablet da sala."""

    id: str
    name: str
    shift: str
    code: str
    school_name: str


class ClassroomSummary(BaseModel):
    """Resumo de turma com contadores ao vivo para listagem do professor e do gestor."""

    id: str
    name: str
    shift: str
    code: str
    school_name: str
    total_students: int = 0
    present_count: int = 0
    waiting_tablets_count: int = 0
    teachers: list[UserSummary] = Field(default_factory=list)


class ClassroomCreateRequest(BaseModel):
    """Criação de turma pelo gestor escolar."""

    name: str = Field(min_length=2, max_length=120)
    shift: ClassroomShift = ClassroomShift.NOITE
    code: str = Field(min_length=2, max_length=24)
    teacher_ids: list[str] = Field(default_factory=list)


class ClassroomUpdateTeachersRequest(BaseModel):
    """Atualização da lista de professores atribuídos a uma turma."""

    teacher_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Pareamento em Tempo Real (Tablet do Aluno <-> Celular do Professor)
# ---------------------------------------------------------------------------


class TabletRegisterRequest(BaseModel):
    """Registro ou retomada de sessão de um tablet compartilhado em uma turma."""

    device_id: str = Field(min_length=3, max_length=128)
    classroom_id: str = Field(min_length=1, max_length=64)


class WaitingTabletResponse(BaseModel):
    """Chip de tablet aguardando liberação pelo professor na sala."""

    pairing_id: str
    device_id: str
    classroom_id: str
    code: str
    created_at: datetime
    last_seen_at: datetime


class TabletStatusResponse(BaseModel):
    """Estado atual consultado pelo tablet compartilhado em tempo real."""

    pairing_id: str
    device_id: str
    classroom_id: str
    classroom_name: str
    code: str
    status: TabletStatus
    student: StudentResponse | None = None
    updated_at: datetime


class PairTabletRequest(BaseModel):
    """Comando do professor para vincular um tablet aguardando a um aluno matriculado."""

    pairing_id: str = Field(min_length=1, max_length=64)
    student_id: str = Field(min_length=1, max_length=64)


class UnpairStudentRequest(BaseModel):
    """Comando do professor para desvincular um aluno e rotacionar o código do tablet."""

    student_id: str = Field(min_length=1, max_length=64)


class LiveClassSessionResponse(BaseModel):
    """Estado completo da tela Chamada ao Vivo do professor."""

    classroom: ClassroomSummary
    waiting_tablets: list[WaitingTabletResponse] = Field(default_factory=list)
    students: list[StudentResponse] = Field(default_factory=list)
    present_count: int = 0
    total_students: int = 0


# ---------------------------------------------------------------------------
# Painel do Gestor Escolar (Admin MVP)
# ---------------------------------------------------------------------------


class AdminClassroomDetail(ClassroomSummary):
    """Detalhe de turma no painel do gestor com lista de alunos matriculados."""

    students: list[StudentResponse] = Field(default_factory=list)


class AdminOverviewResponse(BaseModel):
    """Visão consolidada do MVP do Gestor Escolar."""

    school_name: str
    total_classrooms: int
    total_teachers: int
    total_students: int
    teachers: list[UserSummary] = Field(default_factory=list)
    classrooms: list[AdminClassroomDetail] = Field(default_factory=list)
