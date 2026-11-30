"""Modelos ORM do SQLAlchemy para o domínio operacional escolar (módulo Access).

Fronteira arquitetural: este arquivo NÃO importa nada de app.modules.agent nem de app.adapters.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class AccessUser(Base):
    """Usuário administrativo ou docente (Gestor Escolar / Professor)."""

    __tablename__ = "access_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # "admin" | "teacher"
    school_name: Mapped[str] = mapped_column(
        String(160), default="Escola Municipal ClarIA — EJA", nullable=False
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    classroom_links: Mapped[list["ClassroomTeacher"]] = relationship(
        back_populates="teacher",
        cascade="all, delete-orphan",
    )


class AuthSession(Base):
    """Sessão autenticada por Bearer token para professor ou gestor."""

    __tablename__ = "access_auth_sessions"

    token: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("access_users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped[AccessUser] = relationship()


class Classroom(Base):
    """Turma escolar da EJA gerida pela escola."""

    __tablename__ = "access_classrooms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    shift: Mapped[str] = mapped_column(String(32), default="noite", nullable=False)
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    school_name: Mapped[str] = mapped_column(
        String(160), default="Escola Municipal ClarIA — EJA", nullable=False
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    teacher_links: Mapped[list["ClassroomTeacher"]] = relationship(
        back_populates="classroom",
        cascade="all, delete-orphan",
    )
    students: Mapped[list["Student"]] = relationship(
        back_populates="classroom",
        cascade="all, delete-orphan",
        order_by="Student.preferred_name",
    )
    pairings: Mapped[list["TabletPairing"]] = relationship(
        back_populates="classroom",
        cascade="all, delete-orphan",
    )


class ClassroomTeacher(Base):
    """Vínculo N:N entre turmas e professores autorizados."""

    __tablename__ = "access_classroom_teachers"
    __table_args__ = (
        UniqueConstraint("classroom_id", "teacher_id", name="uq_classroom_teacher"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    classroom_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("access_classrooms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    teacher_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("access_users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    classroom: Mapped[Classroom] = relationship(back_populates="teacher_links")
    teacher: Mapped[AccessUser] = relationship(back_populates="classroom_links")


class Student(Base):
    """Estudante matriculado em uma turma da EJA."""

    __tablename__ = "access_students"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_uuid)
    classroom_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("access_classrooms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    preferred_name: Mapped[str] = mapped_column(String(100), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    age_group: Mapped[str] = mapped_column(String(16), default="30–59", nullable=False)
    difficulties_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preferences_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    calibrated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    classroom: Mapped[Classroom] = relationship(back_populates="students")


class TabletPairing(Base):
    """Registro de presença e pareamento em tempo real de um tablet compartilhado."""

    __tablename__ = "access_tablet_pairings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    device_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    classroom_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("access_classrooms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(4), index=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="waiting", index=True, nullable=False
    )  # "waiting" | "paired" | "released"

    student_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("access_students.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    paired_by_teacher_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("access_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    classroom: Mapped[Classroom] = relationship(back_populates="pairings")
    student: Mapped[Student | None] = relationship()
