"""Database engines and the app's own ORM tables (all prefixed, default `pa_`)."""
import datetime as dt
import uuid

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import T, settings


def _normalize_url(url: str) -> str:
    # Neon gives "postgresql://..." or "postgres://..."; SQLAlchemy needs the psycopg (v3) driver.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    # psycopg3 does not understand channel_binding in some builds; harmless to drop.
    return url.replace("&channel_binding=require", "").replace("?channel_binding=require&", "?")


engine = create_engine(_normalize_url(settings.database_url), pool_pre_ping=True, pool_recycle=240,
                       pool_size=8, max_overflow=8)
ro_engine = (
    create_engine(_normalize_url(settings.readonly_database_url), pool_pre_ping=True, pool_recycle=300)
    if settings.readonly_database_url
    else engine
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON}


class Conversation(Base):
    __tablename__ = T("conversations")
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    agent: Mapped[str] = mapped_column(String(40), default="planning", index=True)
    title: Mapped[str] = mapped_column(String(200), default="New chat")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    messages = relationship("Message", back_populates="conversation", order_by="Message.id",
                            cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = T("messages")
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey(f"{T('conversations')}.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    steps: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    conversation = relationship("Conversation", back_populates="messages")


class EntityMapping(Base):
    """Maps one canonical entity (e.g. demand_orders) to ANY table/view + column names."""
    __tablename__ = T("entity_mappings")
    entity: Mapped[str] = mapped_column(String(60), primary_key=True)
    table_name: Mapped[str] = mapped_column(String(200))
    column_map: Mapped[dict] = mapped_column(JSON, default=dict)   # canonical_field -> source column
    where_clause: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AppSetting(Base):
    __tablename__ = T("settings")
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class InboundOrder(Base):
    """Orders pushed in by other teams (e.g. supply chain) or typed in the UI."""
    __tablename__ = T("inbound_orders")
    order_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(80))
    quantity: Mapped[float] = mapped_column()
    due_date: Mapped[dt.date] = mapped_column()
    priority: Mapped[str | None] = mapped_column(String(20), nullable=True)
    plant_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    release_date: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="RELEASED")
    source: Mapped[str] = mapped_column(String(60), default="ui")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class PlanRun(Base):
    __tablename__ = T("plan_runs")
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")   # DRAFT | PUBLISHED
    params: Mapped[dict] = mapped_column(JSON)
    kpis: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)


class PipelineRun(Base):
    """Step-by-step execution record for the visible production planning pipeline."""
    __tablename__ = T("pipeline_runs")
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)
    trigger: Mapped[str] = mapped_column(String(80), default="manual")
    status: Mapped[str] = mapped_column(String(30), default="RUNNING", index=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey(f"{T('plan_runs')}.id", ondelete="SET NULL"), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class CycleRun(Base):
    """One closed-loop agent run: inputs -> plan -> monitor -> OEE -> re-plan, with each step's result."""
    __tablename__ = T("cycle_runs")
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="RUNNING", index=True)
    trigger: Mapped[str] = mapped_column(String(80), default="manual")
    steps: Mapped[list] = mapped_column(JSON, default=list)
    replan_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class IntegrationEvent(Base):
    """Inbound data-change events pushed by other teams' agents."""
    __tablename__ = T("integration_events")
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(60))
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class AlertAck(Base):
    __tablename__ = T("alert_acks")
    alert_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    acked_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    acked_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


def init_db() -> None:
    Base.metadata.create_all(engine)
