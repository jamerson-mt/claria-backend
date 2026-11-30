"""Modelos ORM do SQLAlchemy para perfis calibrados, eventos de telemetria e sessões do agente."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class StudentAdaptiveProfile(Base):
    """Base de conhecimento (Knowledge do MAPE-K) persistida por estudante."""

    __tablename__ = "agent_student_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    student_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)

    literacy_level: Mapped[str] = mapped_column(String(32), default="intermediario", nullable=False)
    preferred_modality: Mapped[str] = mapped_column(
        String(32), default="tradicional", nullable=False
    )
    interaction_mode: Mapped[str] = mapped_column(String(32), default="tradicional", nullable=False)
    scaffolding_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    font_scale: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    high_contrast: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    simplified_layout: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_read_aloud: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_listen_after_speech: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    speech_rate: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    text_complexity: Mapped[str] = mapped_column(String(32), default="padrao", nullable=False)
    pedagogic_strategy: Mapped[str] = mapped_column(String(32), default="direct", nullable=False)

    consecutive_errors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consecutive_successes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    recent_misclick_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    recent_audio_replay_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    recent_inactivity_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_response_time_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    response_samples: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    learning_goal: Mapped[str | None] = mapped_column(String(255), nullable=True)
    calibration_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class AgentSession(Base):
    """Sessão conversacional do estudante com o Agente ClarIA."""

    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    student_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    last_llm_interaction_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    subject_context: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    messages: Mapped[list["AgentMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="AgentMessage.created_at",
    )


class AgentMessage(Base):
    """Histórico de turnos de interação (texto/voz) e ações retornadas ao frontend."""

    __tablename__ = "agent_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    input_modality: Mapped[str] = mapped_column(String(16), default="text", nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    ui_adaptations_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    frontend_actions_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    speech_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    session: Mapped[AgentSession] = relationship(back_populates="messages")


class TelemetryEventRecord(Base):
    """Registro auditável dos eventos de telemetria e decisões tomadas pelo MAPE-K."""

    __tablename__ = "agent_telemetry_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    student_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    symptoms_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    adaptation_applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reasons_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
