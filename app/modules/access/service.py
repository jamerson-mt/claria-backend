"""Casos de uso e regras de negócio do módulo Access (domínio operacional escolar).

Fronteira arquitetural: este serviço é 100% isolado de app.modules.agent e app.adapters.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.modules.access.models import (
    AccessUser,
    AuthSession,
    Classroom,
    ClassroomTeacher,
    Student,
    TabletPairing,
)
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
    TabletStatus,
    TabletStatusResponse,
    TeacherCreateRequest,
    UnpairStudentRequest,
    UserRole,
    UserSummary,
    WaitingTabletResponse,
)

ALL_PAIRING_CODES = [f"{number:02d}" for number in range(1, 100)]
DEFAULT_SCHOOL_NAME = "Escola ClarIA"


class AccessError(Exception):
    """Exceção base de regras de negócio do módulo Access."""


class UnauthorizedError(AccessError):
    """Credenciais inválidas ou sessão expirada."""


class ForbiddenError(AccessError):
    """Usuário autenticado sem permissão para esta operação."""


class NotFoundError(AccessError):
    """Recurso escolar não encontrado."""


class ConflictError(AccessError):
    """Conflito de estado ou unicidade na operação escolar."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def hash_password(password: str) -> str:
    """Gera hash seguro PBKDF2-HMAC-SHA256 com salt aleatório usando apenas stdlib."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica senha em tempo constante contra hash armazenado."""
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    _, salt, expected_hex = parts
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(digest.hex(), expected_hex)


def _sanitize_tags(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        tag = raw.strip()
        if not tag:
            continue
        tag = tag[:60]
        lowered = tag.lower()
        if lowered not in seen:
            seen.add(lowered)
            cleaned.append(tag)
    return cleaned[:12]


def _user_to_summary(user: AccessUser) -> UserSummary:
    return UserSummary(
        id=user.id,
        name=user.name,
        email=user.email,
        role=UserRole(user.role),
        school_name=user.school_name,
    )


def _student_to_response(
    student: Student,
    active_pairing: TabletPairing | None = None,
) -> StudentResponse:
    return StudentResponse(
        id=student.id,
        classroom_id=student.classroom_id,
        preferred_name=student.preferred_name,
        full_name=student.full_name,
        age_group=student.age_group,
        difficulties=list(student.difficulties_json or []),
        preferences=list(student.preferences_json or []),
        calibrated=bool(student.calibrated),
        paired_code=active_pairing.code if active_pairing else None,
        pairing_id=active_pairing.id if active_pairing else None,
    )


async def bootstrap_production_admin(db: AsyncSession) -> bool:
    """Cria o primeiro gestor escolar real em produção usando variáveis de ambiente.

    Idempotente: só cria quando a tabela `access_users` está vazia e
    `BOOTSTRAP_ADMIN_EMAIL` + `BOOTSTRAP_ADMIN_PASSWORD` estão preenchidos.
    """
    settings = get_settings()
    email = settings.bootstrap_admin_email.strip().lower()
    password = settings.bootstrap_admin_password.strip()
    if not email or not password:
        return False

    existing = await db.scalar(select(AccessUser.id).limit(1))
    if existing is not None:
        return False

    admin = AccessUser(
        name=settings.bootstrap_admin_name.strip() or "Gestão Escolar",
        email=email,
        password_hash=hash_password(password),
        role=UserRole.ADMIN.value,
        school_name=settings.bootstrap_school_name.strip() or DEFAULT_SCHOOL_NAME,
    )
    db.add(admin)
    await db.commit()
    return True


async def seed_default_data(db: AsyncSession) -> None:
    """Popula dados iniciais de desenvolvimento (escola, gestor, professores, turmas e alunos).

    Idempotente: só insere quando a tabela `access_users` está vazia.
    """
    existing = await db.scalar(select(AccessUser.id).limit(1))
    if existing is not None:
        return

    admin = AccessUser(
        id="user-admin-claria",
        name="Coord. Ana Paula",
        email="gestor@claria.edu.br",
        password_hash=hash_password("claria123"),
        role=UserRole.ADMIN.value,
        school_name=DEFAULT_SCHOOL_NAME,
    )
    teacher_mariana = AccessUser(
        id="user-prof-mariana",
        name="Prof. Mariana Costa",
        email="professora@claria.edu.br",
        password_hash=hash_password("claria123"),
        role=UserRole.TEACHER.value,
        school_name=DEFAULT_SCHOOL_NAME,
    )
    teacher_rafael = AccessUser(
        id="user-prof-rafael",
        name="Prof. Rafael Almeida",
        email="professor@claria.edu.br",
        password_hash=hash_password("claria123"),
        role=UserRole.TEACHER.value,
        school_name=DEFAULT_SCHOOL_NAME,
    )

    class_a = Classroom(
        id="turma-eja-a",
        name="EJA — Turma A (Noite)",
        shift="noite",
        code="EJA-A",
        school_name=DEFAULT_SCHOOL_NAME,
    )
    class_b = Classroom(
        id="turma-eja-b",
        name="EJA — Turma B (Tarde)",
        shift="tarde",
        code="EJA-B",
        school_name=DEFAULT_SCHOOL_NAME,
    )

    db.add_all([admin, teacher_mariana, teacher_rafael, class_a, class_b])
    await db.flush()

    links = [
        ClassroomTeacher(classroom_id=class_a.id, teacher_id=teacher_mariana.id),
        ClassroomTeacher(classroom_id=class_b.id, teacher_id=teacher_mariana.id),
        ClassroomTeacher(classroom_id=class_b.id, teacher_id=teacher_rafael.id),
    ]

    students = [
        Student(
            id="dona-maria",
            classroom_id=class_a.id,
            preferred_name="Dona Maria",
            full_name="Maria das Graças Oliveira",
            age_group="60+",
            difficulties_json=["Baixa visão", "Prefere áudio"],
            preferences_json=[],
            calibrated=False,
        ),
        Student(
            id="seu-jose",
            classroom_id=class_a.id,
            preferred_name="Seu José",
            full_name="José Ferreira Santos",
            age_group="60+",
            difficulties_json=["Dificuldade motora"],
            preferences_json=["ler-maior"],
            calibrated=True,
        ),
        Student(
            id="carlos-eduardo",
            classroom_id=class_a.id,
            preferred_name="Carlos Eduardo",
            full_name="Carlos Eduardo Lima",
            age_group="30–59",
            difficulties_json=[],
            preferences_json=["ler-maior"],
            calibrated=True,
        ),
        Student(
            id="ana-lucia",
            classroom_id=class_a.id,
            preferred_name="Ana Lúcia",
            full_name="Ana Lúcia Pereira",
            age_group="30–59",
            difficulties_json=["Não alfabetizado"],
            preferences_json=[],
            calibrated=False,
        ),
        Student(
            id="seu-antonio",
            classroom_id=class_b.id,
            preferred_name="Seu Antônio",
            full_name="Antônio Ferreira da Silva",
            age_group="60+",
            difficulties_json=["Prefere áudio"],
            preferences_json=[],
            calibrated=False,
        ),
        Student(
            id="luciana-mendes",
            classroom_id=class_b.id,
            preferred_name="Luciana",
            full_name="Luciana Mendes Rocha",
            age_group="30–59",
            difficulties_json=[],
            preferences_json=["ouvir"],
            calibrated=True,
        ),
    ]

    db.add_all(links)
    db.add_all(students)
    await db.commit()


class AccessService:
    """Orquestrador dos casos de uso operacionais de acesso escolar e pareamento."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # -----------------------------------------------------------------------
    # Autenticação
    # -----------------------------------------------------------------------

    async def _prune_expired_auth_sessions(self) -> None:
        """Remove tokens de autenticação já expirados para evitar sessões zumbis."""
        now = _utcnow()
        await self._db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))

    async def login(self, request: LoginRequest) -> LoginResponse:
        await self._prune_expired_auth_sessions()
        email = request.email.strip().lower()
        user = await self._db.scalar(
            select(AccessUser).where(AccessUser.email == email, AccessUser.active.is_(True))
        )
        if user is None or not verify_password(request.password, user.password_hash):
            raise UnauthorizedError(
                "E-mail ou senha incorretos. Confira seus dados e tente novamente."
            )

        if request.expected_role == UserRole.ADMIN and user.role != UserRole.ADMIN.value:
            raise ForbiddenError("Esta conta não possui acesso de Gestão Escolar.")

        settings = get_settings()
        ttl_minutes = max(1, settings.auth_session_ttl_minutes)
        token = secrets.token_urlsafe(32)
        expires_at = _utcnow() + timedelta(minutes=ttl_minutes)
        auth_session = AuthSession(token=token, user_id=user.id, expires_at=expires_at)
        self._db.add(auth_session)
        await self._db.commit()

        return LoginResponse(
            access_token=token,
            expires_at=expires_at,
            user=_user_to_summary(user),
        )

    async def get_user_by_token(self, token: str) -> AccessUser:
        auth_session = await self._db.scalar(
            select(AuthSession)
            .options(selectinload(AuthSession.user))
            .where(AuthSession.token == token)
        )
        if auth_session is None or auth_session.user is None or not auth_session.user.active:
            raise UnauthorizedError("Sessão inválida. Faça login novamente.")

        if _ensure_utc(auth_session.expires_at) <= _utcnow():
            await self._db.delete(auth_session)
            await self._db.commit()
            raise UnauthorizedError("Sessão expirada. Faça login novamente.")

        return auth_session.user

    async def logout(self, token: str) -> None:
        await self._prune_expired_auth_sessions()
        await self._db.execute(delete(AuthSession).where(AuthSession.token == token))
        await self._db.commit()

    # -----------------------------------------------------------------------
    # Helpers internos de permissão e montagem de resumo
    # -----------------------------------------------------------------------

    async def _get_classroom_or_raise(self, classroom_id: str) -> Classroom:
        classroom = await self._db.scalar(
            select(Classroom)
            .options(
                selectinload(Classroom.teacher_links).selectinload(ClassroomTeacher.teacher),
                selectinload(Classroom.students),
            )
            .where(Classroom.id == classroom_id, Classroom.active.is_(True))
        )
        if classroom is None:
            raise NotFoundError("Turma não encontrada.")
        return classroom

    async def _assert_classroom_access(self, user: AccessUser, classroom: Classroom) -> None:
        if user.role == UserRole.ADMIN.value:
            return
        assigned_ids = {link.teacher_id for link in classroom.teacher_links}
        if user.id not in assigned_ids:
            raise ForbiddenError("Você não está vinculado a esta turma.")

    async def _build_classroom_summary(self, classroom: Classroom) -> ClassroomSummary:
        active_pairings = list(
            await self._db.scalars(
                select(TabletPairing).where(
                    TabletPairing.classroom_id == classroom.id,
                    TabletPairing.status.in_(
                        [TabletStatus.WAITING.value, TabletStatus.PAIRED.value]
                    ),
                )
            )
        )
        waiting_count = sum(1 for p in active_pairings if p.status == TabletStatus.WAITING.value)
        present_count = sum(
            1 for p in active_pairings if p.status == TabletStatus.PAIRED.value and p.student_id
        )
        teachers = [
            _user_to_summary(link.teacher)
            for link in classroom.teacher_links
            if link.teacher is not None and link.teacher.active
        ]
        teachers.sort(key=lambda t: t.name.lower())

        return ClassroomSummary(
            id=classroom.id,
            name=classroom.name,
            shift=classroom.shift,
            code=classroom.code,
            school_name=classroom.school_name,
            total_students=len(classroom.students),
            present_count=present_count,
            waiting_tablets_count=waiting_count,
            teachers=teachers,
        )

    async def _expire_stale_pairings(
        self,
        classroom_id: str | None = None,
        *,
        commit: bool = True,
    ) -> int:
        """Encerra números aguardando expirados/inativos e sessões pareadas antigas."""
        settings = get_settings()
        now = _utcnow()
        waiting_max_cutoff = now - timedelta(minutes=max(1, settings.tablet_waiting_ttl_minutes))
        waiting_idle_cutoff = now - timedelta(seconds=max(10, settings.tablet_waiting_idle_seconds))
        paired_cutoff = now - timedelta(minutes=max(1, settings.tablet_paired_ttl_minutes))

        query = select(TabletPairing).where(
            TabletPairing.status.in_([TabletStatus.WAITING.value, TabletStatus.PAIRED.value])
        )
        if classroom_id:
            query = query.where(TabletPairing.classroom_id == classroom_id)

        candidates = list(await self._db.scalars(query))
        expired_count = 0

        for pairing in candidates:
            last_seen = _ensure_utc(pairing.last_seen_at)
            created_at = _ensure_utc(pairing.created_at)

            if pairing.status == TabletStatus.WAITING.value:
                if created_at <= waiting_max_cutoff or last_seen <= waiting_idle_cutoff:
                    pairing.status = TabletStatus.RELEASED.value
                    pairing.student_id = None
                    pairing.updated_at = now
                    expired_count += 1
            elif pairing.status == TabletStatus.PAIRED.value:
                paired_ref = _ensure_utc(pairing.paired_at) if pairing.paired_at else created_at
                if paired_ref <= paired_cutoff or last_seen <= paired_cutoff:
                    pairing.status = TabletStatus.RELEASED.value
                    pairing.updated_at = now
                    expired_count += 1

        if expired_count > 0:
            if commit:
                await self._db.commit()
            else:
                await self._db.flush()

        return expired_count

    async def _generate_pairing_code(
        self,
        classroom_id: str,
        exclude_codes: set[str] | None = None,
    ) -> str:
        """Gera código único de 2 dígitos sem reutilizar números ativos ou usados recentemente."""
        settings = get_settings()
        now = _utcnow()
        cooldown_cutoff = now - timedelta(minutes=max(1, settings.tablet_code_cooldown_minutes))

        # 1. Bloqueia qualquer código atualmente ativo (WAITING ou PAIRED) em qualquer turma
        active_codes = set(
            await self._db.scalars(
                select(TabletPairing.code).where(
                    TabletPairing.status.in_(
                        [TabletStatus.WAITING.value, TabletStatus.PAIRED.value]
                    ),
                )
            )
        )

        # 2. Bloqueia códigos liberados recentemente (cooldown) para evitar colisão entre alunos
        recent_rows = list(
            await self._db.scalars(
                select(TabletPairing).where(
                    TabletPairing.status == TabletStatus.RELEASED.value,
                )
            )
        )
        recent_codes: set[str] = set()
        last_used_by_code: dict[str, datetime] = {}
        for row in recent_rows:
            ref_time = _ensure_utc(row.updated_at or row.created_at)
            prev = last_used_by_code.get(row.code)
            if prev is None or ref_time > prev:
                last_used_by_code[row.code] = ref_time
            if ref_time >= cooldown_cutoff and (
                row.classroom_id == classroom_id or row.student_id is not None
            ):
                recent_codes.add(row.code)

        blocked = set(active_codes) | recent_codes | (exclude_codes or set())
        fresh_pool = [candidate for candidate in ALL_PAIRING_CODES if candidate not in blocked]
        if fresh_pool:
            return secrets.choice(fresh_pool)

        # Fallback seguro caso todos os 99 códigos tenham sido usados na última hora:
        # escolhe entre os inativos o menos recentemente utilizado (nunca um código ativo)
        hard_blocked = set(active_codes) | (exclude_codes or set())
        inactive_pool = [
            candidate for candidate in ALL_PAIRING_CODES if candidate not in hard_blocked
        ]
        if inactive_pool:
            inactive_pool.sort(
                key=lambda code: last_used_by_code.get(
                    code, datetime.min.replace(tzinfo=UTC)
                )
            )
            return inactive_pool[0]

        raise ConflictError("Limite de tablets simultâneos atingido nesta turma.")

    async def _pairing_to_tablet_status(
        self, pairing: TabletPairing, classroom_name: str
    ) -> TabletStatusResponse:
        student_payload: StudentResponse | None = None
        if pairing.status == TabletStatus.PAIRED.value and pairing.student_id:
            student = pairing.student
            if student is None:
                student = await self._db.get(Student, pairing.student_id)
            if student is not None:
                student_payload = _student_to_response(student, active_pairing=pairing)

        return TabletStatusResponse(
            pairing_id=pairing.id,
            device_id=pairing.device_id,
            classroom_id=pairing.classroom_id,
            classroom_name=classroom_name,
            code=pairing.code,
            status=TabletStatus(pairing.status),
            student=student_payload,
            updated_at=pairing.updated_at,
        )

    # -----------------------------------------------------------------------
    # Fluxo Público do Tablet do Aluno (Zero-Atrito)
    # -----------------------------------------------------------------------

    async def list_public_classrooms(self) -> list[PublicClassroomSummary]:
        classrooms = list(
            await self._db.scalars(
                select(Classroom)
                .where(Classroom.active.is_(True))
                .order_by(Classroom.name.asc())
            )
        )
        return [
            PublicClassroomSummary(
                id=c.id,
                name=c.name,
                shift=c.shift,
                code=c.code,
                school_name=c.school_name,
            )
            for c in classrooms
        ]

    async def register_tablet(self, request: TabletRegisterRequest) -> TabletStatusResponse:
        device_id = request.device_id.strip()
        classroom = await self._get_classroom_or_raise(request.classroom_id)
        now = _utcnow()
        await self._expire_stale_pairings(commit=False)

        existing_active = list(
            await self._db.scalars(
                select(TabletPairing)
                .options(selectinload(TabletPairing.student))
                .where(
                    TabletPairing.device_id == device_id,
                    TabletPairing.status.in_(
                        [TabletStatus.WAITING.value, TabletStatus.PAIRED.value]
                    ),
                )
                .order_by(TabletPairing.created_at.desc())
            )
        )

        # Mantém pareamento ativo se o dispositivo já estiver registrado nesta mesma turma
        if existing_active and existing_active[0].classroom_id == classroom.id:
            current = existing_active[0]
            current.last_seen_at = now
            for stale in existing_active[1:]:
                stale.status = TabletStatus.RELEASED.value
            await self._db.commit()
            await self._db.refresh(current)
            return await self._pairing_to_tablet_status(current, classroom.name)

        # Caso o tablet esteja trocando de turma, libera sessões anteriores
        exclude_codes: set[str] = set()
        for old in existing_active:
            old.status = TabletStatus.RELEASED.value
            old.updated_at = now
            exclude_codes.add(old.code)

        last_released_code = await self._db.scalar(
            select(TabletPairing.code)
            .where(
                TabletPairing.device_id == device_id,
                TabletPairing.classroom_id == classroom.id,
                TabletPairing.status == TabletStatus.RELEASED.value,
            )
            .order_by(TabletPairing.updated_at.desc())
            .limit(1)
        )
        if last_released_code:
            exclude_codes.add(last_released_code)

        await self._db.flush()
        code = await self._generate_pairing_code(classroom.id, exclude_codes=exclude_codes)
        pairing = TabletPairing(
            device_id=device_id,
            classroom_id=classroom.id,
            code=code,
            status=TabletStatus.WAITING.value,
            last_seen_at=now,
        )
        self._db.add(pairing)
        await self._db.commit()
        await self._db.refresh(pairing)
        return await self._pairing_to_tablet_status(pairing, classroom.name)

    async def release_tablet_pairing(self, pairing_id: str) -> None:
        """Permite ao próprio aluno desvincular sua conta do tablet, encerrando o número."""
        pairing = await self._db.get(TabletPairing, pairing_id)
        if pairing is None:
            raise NotFoundError("Sessão do tablet não encontrada.")

        now = _utcnow()
        if pairing.status != TabletStatus.RELEASED.value:
            pairing.status = TabletStatus.RELEASED.value
            pairing.last_seen_at = now
            pairing.updated_at = now
            await self._db.commit()

    async def get_tablet_status_by_pairing(self, pairing_id: str) -> TabletStatusResponse:
        await self._expire_stale_pairings(commit=False)
        pairing = await self._db.scalar(
            select(TabletPairing)
            .options(selectinload(TabletPairing.student), selectinload(TabletPairing.classroom))
            .where(TabletPairing.id == pairing_id)
        )
        if pairing is None:
            raise NotFoundError("Pareamento de tablet não encontrado.")

        # Se este pareamento foi encerrado pelo professor (unpair com rotação),
        # entrega apenas o novo código WAITING criado depois para este mesmo device_id.
        # Nunca associa automaticamente a uma sessão PAIRED existente.
        if pairing.status == TabletStatus.RELEASED.value:
            replacement = await self._db.scalar(
                select(TabletPairing)
                .options(selectinload(TabletPairing.student), selectinload(TabletPairing.classroom))
                .where(
                    TabletPairing.device_id == pairing.device_id,
                    TabletPairing.classroom_id == pairing.classroom_id,
                    TabletPairing.status == TabletStatus.WAITING.value,
                    TabletPairing.created_at > pairing.created_at,
                )
                .order_by(TabletPairing.created_at.desc())
            )
            if replacement is not None:
                pairing = replacement

        if pairing.status in (TabletStatus.WAITING.value, TabletStatus.PAIRED.value):
            pairing.last_seen_at = _utcnow()
        await self._db.commit()
        classroom_name = pairing.classroom.name if pairing.classroom else ""
        return await self._pairing_to_tablet_status(pairing, classroom_name)

    async def get_tablet_status_by_device(
        self, device_id: str, classroom_id: str | None = None
    ) -> TabletStatusResponse:
        await self._expire_stale_pairings(classroom_id=classroom_id, commit=True)
        query = (
            select(TabletPairing)
            .options(selectinload(TabletPairing.student), selectinload(TabletPairing.classroom))
            .where(
                TabletPairing.device_id == device_id.strip(),
                TabletPairing.status.in_([TabletStatus.WAITING.value, TabletStatus.PAIRED.value]),
            )
            .order_by(TabletPairing.created_at.desc())
        )
        if classroom_id:
            query = query.where(TabletPairing.classroom_id == classroom_id)

        pairing = await self._db.scalar(query)
        if pairing is None:
            raise NotFoundError("Nenhum registro ativo encontrado para este tablet.")

        pairing.last_seen_at = _utcnow()
        await self._db.commit()
        classroom_name = pairing.classroom.name if pairing.classroom else ""
        return await self._pairing_to_tablet_status(pairing, classroom_name)

    async def sync_student_calibration(
        self, student_id: str, request: StudentCalibrationSyncRequest
    ) -> StudentResponse:
        student = await self._db.get(Student, student_id)
        if student is None:
            raise NotFoundError("Estudante não encontrado.")

        student.calibrated = request.calibrated
        student.preferences_json = _sanitize_tags(request.preferences)
        await self._db.commit()
        await self._db.refresh(student)

        active_pairing = await self._db.scalar(
            select(TabletPairing).where(
                TabletPairing.student_id == student.id,
                TabletPairing.status == TabletStatus.PAIRED.value,
            )
        )
        return _student_to_response(student, active_pairing=active_pairing)

    # -----------------------------------------------------------------------
    # Fluxo do Professor (Minhas Turmas, Chamada ao Vivo & Dificuldades)
    # -----------------------------------------------------------------------

    async def list_teacher_classrooms(self, user: AccessUser) -> list[ClassroomSummary]:
        await self._expire_stale_pairings(commit=True)
        query = (
            select(Classroom)
            .options(
                selectinload(Classroom.teacher_links).selectinload(ClassroomTeacher.teacher),
                selectinload(Classroom.students),
            )
            .where(Classroom.active.is_(True))
            .order_by(Classroom.name.asc())
        )
        if user.role != UserRole.ADMIN.value:
            query = query.join(ClassroomTeacher).where(ClassroomTeacher.teacher_id == user.id)

        classrooms = list(await self._db.scalars(query))
        return [await self._build_classroom_summary(c) for c in classrooms]

    async def get_live_classroom(
        self, classroom_id: str, user: AccessUser
    ) -> LiveClassSessionResponse:
        classroom = await self._get_classroom_or_raise(classroom_id)
        await self._assert_classroom_access(user, classroom)
        await self._expire_stale_pairings(classroom_id=classroom.id, commit=True)

        active_pairings = list(
            await self._db.scalars(
                select(TabletPairing)
                .where(
                    TabletPairing.classroom_id == classroom.id,
                    TabletPairing.status.in_(
                        [TabletStatus.WAITING.value, TabletStatus.PAIRED.value]
                    ),
                )
                .order_by(TabletPairing.created_at.asc())
            )
        )

        waiting_tablets = [
            WaitingTabletResponse(
                pairing_id=p.id,
                device_id=p.device_id,
                classroom_id=p.classroom_id,
                code=p.code,
                created_at=p.created_at,
                last_seen_at=p.last_seen_at,
            )
            for p in active_pairings
            if p.status == TabletStatus.WAITING.value
        ]

        paired_by_student: dict[str, TabletPairing] = {
            p.student_id: p
            for p in active_pairings
            if p.status == TabletStatus.PAIRED.value and p.student_id
        }

        students = [
            _student_to_response(student, active_pairing=paired_by_student.get(student.id))
            for student in sorted(classroom.students, key=lambda s: s.preferred_name.lower())
        ]

        summary = await self._build_classroom_summary(classroom)
        return LiveClassSessionResponse(
            classroom=summary,
            waiting_tablets=waiting_tablets,
            students=students,
            present_count=len(paired_by_student),
            total_students=len(students),
        )

    async def pair_tablet(
        self, classroom_id: str, request: PairTabletRequest, user: AccessUser
    ) -> LiveClassSessionResponse:
        classroom = await self._get_classroom_or_raise(classroom_id)
        await self._assert_classroom_access(user, classroom)
        await self._expire_stale_pairings(classroom_id=classroom.id, commit=False)

        pairing = await self._db.scalar(
            select(TabletPairing).where(
                TabletPairing.id == request.pairing_id,
                TabletPairing.classroom_id == classroom.id,
            )
        )
        if pairing is None:
            raise NotFoundError("Tablet não encontrado nesta turma.")
        if pairing.status != TabletStatus.WAITING.value or pairing.student_id is not None:
            raise ConflictError(
                "Este número expirou ou não está mais aguardando pareamento. "
                "Peça um novo número na tela do aluno."
            )

        student = await self._db.scalar(
            select(Student).where(
                Student.id == request.student_id,
                Student.classroom_id == classroom.id,
            )
        )
        if student is None:
            raise NotFoundError("Aluno não encontrado nesta turma.")

        already_paired = await self._db.scalar(
            select(TabletPairing.id).where(
                TabletPairing.classroom_id == classroom.id,
                TabletPairing.student_id == student.id,
                TabletPairing.status == TabletStatus.PAIRED.value,
            )
        )
        if already_paired is not None:
            raise ConflictError(f"{student.preferred_name} já está vinculado a um tablet.")

        now = _utcnow()
        pairing.status = TabletStatus.PAIRED.value
        pairing.student_id = student.id
        pairing.paired_by_teacher_id = user.id
        pairing.paired_at = now
        pairing.last_seen_at = now
        await self._db.commit()

        return await self.get_live_classroom(classroom.id, user)

    async def unpair_student(
        self, classroom_id: str, request: UnpairStudentRequest, user: AccessUser
    ) -> LiveClassSessionResponse:
        classroom = await self._get_classroom_or_raise(classroom_id)
        await self._assert_classroom_access(user, classroom)
        await self._expire_stale_pairings(classroom_id=classroom.id, commit=False)

        pairing = await self._db.scalar(
            select(TabletPairing).where(
                TabletPairing.classroom_id == classroom.id,
                TabletPairing.student_id == request.student_id,
                TabletPairing.status == TabletStatus.PAIRED.value,
            )
        )
        if pairing is None:
            raise NotFoundError("Este aluno não está vinculado a nenhum tablet no momento.")

        previous_code = pairing.code
        device_id = pairing.device_id
        now = _utcnow()
        pairing.status = TabletStatus.RELEASED.value
        pairing.updated_at = now
        await self._db.flush()

        fresh_code = await self._generate_pairing_code(
            classroom.id, exclude_codes={previous_code}
        )
        replacement = TabletPairing(
            device_id=device_id,
            classroom_id=classroom.id,
            code=fresh_code,
            status=TabletStatus.WAITING.value,
            last_seen_at=now,
        )
        self._db.add(replacement)
        await self._db.commit()

        return await self.get_live_classroom(classroom.id, user)

    async def update_student_difficulties(
        self,
        classroom_id: str,
        student_id: str,
        request: StudentUpdateDifficultiesRequest,
        user: AccessUser,
    ) -> StudentResponse:
        classroom = await self._get_classroom_or_raise(classroom_id)
        await self._assert_classroom_access(user, classroom)

        student = await self._db.scalar(
            select(Student).where(Student.id == student_id, Student.classroom_id == classroom.id)
        )
        if student is None:
            raise NotFoundError("Aluno não encontrado nesta turma.")

        student.difficulties_json = _sanitize_tags(request.difficulties)
        await self._db.commit()
        await self._db.refresh(student)

        active_pairing = await self._db.scalar(
            select(TabletPairing).where(
                TabletPairing.student_id == student.id,
                TabletPairing.status == TabletStatus.PAIRED.value,
            )
        )
        return _student_to_response(student, active_pairing=active_pairing)

    # -----------------------------------------------------------------------
    # Fluxo do Gestor Escolar / Administrador (MVP)
    # -----------------------------------------------------------------------

    def _assert_admin(self, user: AccessUser) -> None:
        if user.role != UserRole.ADMIN.value:
            raise ForbiddenError("Operação restrita à Gestão Escolar (Administrador).")

    async def get_admin_overview(self, user: AccessUser) -> AdminOverviewResponse:
        self._assert_admin(user)
        await self._expire_stale_pairings(commit=True)

        teachers = list(
            await self._db.scalars(
                select(AccessUser)
                .where(AccessUser.role == UserRole.TEACHER.value, AccessUser.active.is_(True))
                .order_by(AccessUser.name.asc())
            )
        )
        classrooms = list(
            await self._db.scalars(
                select(Classroom)
                .options(
                    selectinload(Classroom.teacher_links).selectinload(ClassroomTeacher.teacher),
                    selectinload(Classroom.students),
                )
                .where(Classroom.active.is_(True))
                .order_by(Classroom.name.asc())
            )
        )

        details: list[AdminClassroomDetail] = []
        total_students = 0
        for classroom in classrooms:
            summary = await self._build_classroom_summary(classroom)
            active_pairings = list(
                await self._db.scalars(
                    select(TabletPairing).where(
                        TabletPairing.classroom_id == classroom.id,
                        TabletPairing.status == TabletStatus.PAIRED.value,
                    )
                )
            )
            paired_map = {p.student_id: p for p in active_pairings if p.student_id}
            student_list = [
                _student_to_response(s, active_pairing=paired_map.get(s.id))
                for s in sorted(classroom.students, key=lambda s: s.preferred_name.lower())
            ]
            total_students += len(student_list)
            details.append(
                AdminClassroomDetail(
                    **summary.model_dump(),
                    students=student_list,
                )
            )

        return AdminOverviewResponse(
            school_name=user.school_name,
            total_classrooms=len(details),
            total_teachers=len(teachers),
            total_students=total_students,
            teachers=[_user_to_summary(t) for t in teachers],
            classrooms=details,
        )

    async def create_teacher(
        self, request: TeacherCreateRequest, user: AccessUser
    ) -> UserSummary:
        self._assert_admin(user)
        email = request.email.strip().lower()
        existing = await self._db.scalar(select(AccessUser.id).where(AccessUser.email == email))
        if existing is not None:
            raise ConflictError("Já existe um usuário cadastrado com este e-mail.")

        teacher = AccessUser(
            name=request.name.strip(),
            email=email,
            password_hash=hash_password(request.password),
            role=UserRole.TEACHER.value,
            school_name=user.school_name,
        )
        self._db.add(teacher)
        await self._db.commit()
        await self._db.refresh(teacher)
        return _user_to_summary(teacher)

    async def list_teachers(self, user: AccessUser) -> list[UserSummary]:
        self._assert_admin(user)
        teachers = list(
            await self._db.scalars(
                select(AccessUser)
                .where(AccessUser.role == UserRole.TEACHER.value, AccessUser.active.is_(True))
                .order_by(AccessUser.name.asc())
            )
        )
        return [_user_to_summary(t) for t in teachers]

    async def create_classroom(
        self, request: ClassroomCreateRequest, user: AccessUser
    ) -> AdminClassroomDetail:
        self._assert_admin(user)
        normalized_code = request.code.strip().upper()
        existing = await self._db.scalar(
            select(Classroom.id).where(Classroom.code == normalized_code)
        )
        if existing is not None:
            raise ConflictError(f"Já existe uma turma com o código '{normalized_code}'.")

        classroom = Classroom(
            name=request.name.strip(),
            shift=request.shift.value,
            code=normalized_code,
            school_name=user.school_name,
        )
        self._db.add(classroom)
        await self._db.flush()

        if request.teacher_ids:
            valid_teachers = list(
                await self._db.scalars(
                    select(AccessUser.id).where(
                        AccessUser.id.in_(request.teacher_ids),
                        AccessUser.role == UserRole.TEACHER.value,
                        AccessUser.active.is_(True),
                    )
                )
            )
            for teacher_id in valid_teachers:
                self._db.add(ClassroomTeacher(classroom_id=classroom.id, teacher_id=teacher_id))

        await self._db.commit()
        loaded = await self._get_classroom_or_raise(classroom.id)
        summary = await self._build_classroom_summary(loaded)
        return AdminClassroomDetail(**summary.model_dump(), students=[])

    async def update_classroom_teachers(
        self,
        classroom_id: str,
        request: ClassroomUpdateTeachersRequest,
        user: AccessUser,
    ) -> ClassroomSummary:
        self._assert_admin(user)
        classroom = await self._get_classroom_or_raise(classroom_id)

        await self._db.execute(
            delete(ClassroomTeacher).where(ClassroomTeacher.classroom_id == classroom.id)
        )

        if request.teacher_ids:
            valid_teachers = list(
                await self._db.scalars(
                    select(AccessUser.id).where(
                        AccessUser.id.in_(request.teacher_ids),
                        AccessUser.role == UserRole.TEACHER.value,
                        AccessUser.active.is_(True),
                    )
                )
            )
            for teacher_id in set(valid_teachers):
                self._db.add(ClassroomTeacher(classroom_id=classroom.id, teacher_id=teacher_id))

        await self._db.commit()
        reloaded = await self._get_classroom_or_raise(classroom.id)
        return await self._build_classroom_summary(reloaded)

    async def enroll_student(
        self,
        classroom_id: str,
        request: StudentCreateRequest,
        user: AccessUser,
    ) -> StudentResponse:
        self._assert_admin(user)
        classroom = await self._get_classroom_or_raise(classroom_id)

        student = Student(
            classroom_id=classroom.id,
            preferred_name=request.preferred_name.strip(),
            full_name=request.full_name.strip() if request.full_name else None,
            age_group=request.age_group.value,
            difficulties_json=_sanitize_tags(request.difficulties),
            preferences_json=["ouvir"],
            calibrated=False,
        )
        self._db.add(student)
        await self._db.commit()
        await self._db.refresh(student)
        return _student_to_response(student)

    async def remove_student(self, student_id: str, user: AccessUser) -> None:
        self._assert_admin(user)
        student = await self._db.get(Student, student_id)
        if student is None:
            raise NotFoundError("Aluno não encontrado.")

        active_pairings = list(
            await self._db.scalars(
                select(TabletPairing).where(
                    TabletPairing.student_id == student.id,
                    TabletPairing.status == TabletStatus.PAIRED.value,
                )
            )
        )
        for pairing in active_pairings:
            pairing.status = TabletStatus.RELEASED.value
            pairing.student_id = None

        await self._db.delete(student)
        await self._db.commit()
