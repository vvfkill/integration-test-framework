"""Данные запуска и переходы между этапами. Статус проверки хранится отдельно."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from pydantic import Field, StrictBool

from .agents.failure_analysis_agent import Diagnosis
from .agents.reporting_agent import Report
from .models import Model, Requirements, ScenarioResult
from .scenarios import Plan


def now():
    return datetime.now(UTC)


def new_id():
    return uuid4().hex


class State(StrEnum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL = {State.COMPLETED, State.FAILED, State.CANCELLED}


class Stage(StrEnum):
    ANALYSIS = "ANALYSIS"
    PLANNING = "PLANNING"
    EXECUTION = "EXECUTION"
    DIAGNOSTICS = "DIAGNOSTICS"
    REPORTING = "REPORTING"


class Mode(StrEnum):
    STEP_BY_STEP = "step_by_step"
    AUTOMATIC = "automatic"


class Event(Model):
    run_id: str
    sequence: int
    timestamp: datetime = Field(default_factory=now)
    stage: Stage
    component: str
    type: str
    state: State
    message: str
    duration_ms: float | None = None
    scenario_id: str | None = None


class Run(Model):
    id: str = Field(default_factory=new_id)
    project_id: str
    specification_id: str
    environment: str
    mode: Mode = Mode.STEP_BY_STEP
    offline: bool = False
    stage: Stage = Stage.ANALYSIS
    state: State = State.CREATED
    started_at: datetime = Field(default_factory=now)
    finished_at: datetime | None = None
    sequence: int = 0
    calls: list[Event] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    artifacts: dict[str, str] = Field(default_factory=dict)
    requirements: Requirements | None = None
    plan: Plan | None = None
    eligible: dict[str, str] = Field(default_factory=dict)
    approved: list[str] = Field(default_factory=list)
    remember: StrictBool = False
    results: list[ScenarioResult] = Field(default_factory=list)
    diagnostics: list[Diagnosis] | None = None
    report: Report | None = None


class Approval(Model):
    stage: Stage
    scenario_ids: list[str] = Field(default_factory=list)
    remember: StrictBool = False


class Conflict(Exception):
    """Переход невозможен в текущем состоянии."""
