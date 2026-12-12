from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, LargeBinary, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import JsonType, enum_type
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import JobRunStatus, UserRole


class AppUser(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "app_users"

    username: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    totp_secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    role: Mapped[UserRole] = mapped_column(
        enum_type(UserRole, "app_user_role"), nullable=False, default=UserRole.ADMIN
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_logs"

    actor: Mapped[str | None] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(120), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(120))
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AppSetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "app_settings"
    __table_args__ = (UniqueConstraint("key", name="uq_app_settings_key"),)

    key: Mapped[str] = mapped_column(String(120), nullable=False)
    value: Mapped[dict[str, Any] | list[Any] | str | int | float | bool | None] = mapped_column(
        JsonType, nullable=False
    )


class JobRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "job_runs"

    job_type: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[JobRunStatus] = mapped_column(
        enum_type(JobRunStatus, "job_run_status"),
        nullable=False,
        default=JobRunStatus.RUNNING,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    triggered_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    stats: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    error_summary: Mapped[str | None] = mapped_column(Text)

    @property
    def id_value(self) -> UUID:
        return self.id
