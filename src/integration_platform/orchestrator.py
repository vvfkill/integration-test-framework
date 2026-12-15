"""Детерминированная координация агентов и точек подтверждения."""

import asyncio
import hashlib
import json
from collections.abc import Callable
from time import perf_counter

from .agents.execution_agent import ExecutionAgent, Executor
from .agents.failure_analysis_agent import FailureAnalysisAgent
from .agents.llm import Advisor, qwen
from .agents.reporting_agent import ReportingAgent
from .agents.requirements_agent import RequirementsAgent
from .agents.test_planner_agent import TestPlannerAgent
from .config import Settings
from .models import ScenarioResult, Status
from .scenarios import Scenario
from .workflow import TERMINAL, Approval, Conflict, Event, Mode, Run, Stage, State, now

COMPONENTS = {
    Stage.ANALYSIS: "RequirementsAgent",
    Stage.PLANNING: "TestPlannerAgent",
    Stage.EXECUTION: "ExecutionAgent",
    Stage.DIAGNOSTICS: "FailureAnalysisAgent",
    Stage.REPORTING: "ReportingAgent",
}


def fingerprint(run: Run, config: Settings, scenario: Scenario):
    data = [
        run.project_id,
        run.specification_id,
        config.model_dump(mode="json"),
        scenario.model_dump(mode="json"),
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


class Orchestrator:
    def __init__(
        self,
        save: Callable[[Run, Event], None],
        advisor: Advisor | None = qwen,
        executor_factory=Executor,
    ):
        self.save = save
        self.advisor = advisor
        self.executor_factory = executor_factory
        self.active = set()

    def emit(self, run, kind, message, *, component="Orchestrator", duration=None, scenario=None):
        run.sequence += 1
        event = Event(
            run_id=run.id,
            sequence=run.sequence,
            stage=run.stage,
            component=component,
            type=kind,
            state=run.state,
            message=message,
            duration_ms=duration,
            scenario_id=scenario,
        )
        if kind in ("stage_started", "stage_completed", "error", "agent_call"):
            run.calls.append(event)
        self.save(run, event)

    def finish(self, run, state, message):
        if run.state in TERMINAL:
            raise Conflict("Запуск уже завершён")
        run.state = state
        run.finished_at = now()
        if state == State.FAILED:
            run.errors.append(message)
            self.emit(run, "error", message, component=COMPONENTS[run.stage])
        else:
            self.emit(run, "cancelled" if state == State.CANCELLED else "completed", message)

    def approve(self, run: Run, approval: Approval):
        if run.state != State.WAITING_FOR_APPROVAL or run.stage != approval.stage:
            raise Conflict("Подтверждение не соответствует ожидаемому этапу")
        ids = approval.scenario_ids
        if run.stage == Stage.EXECUTION:
            if not ids or len(ids) != len(set(ids)) or not set(ids) <= run.eligible.keys():
                raise Conflict("Укажите уникальные идентификаторы разрешённых сценариев")
            run.approved = [key for key in run.eligible if key in ids]
            run.remember = approval.remember
        elif ids or approval.remember:
            raise Conflict("Выбрать сценарии можно только после планирования")
        run.state = State.RUNNING
        self.emit(run, "approved", "Переход подтверждён пользователем")

    def wait(self, run):
        run.state = State.WAITING_FOR_APPROVAL
        self.emit(run, "waiting_for_approval", "Ожидается подтверждение следующего этапа")

    def validate(self, run, config, executor):
        for scenario in run.plan.scenarios:
            if not scenario.enabled:
                continue
            try:
                issue = executor.preflight(scenario)
            except (TypeError, ValueError, KeyError):
                issue = (None, "Некорректные данные или переменные")
            if issue:
                if not scenario.limitations:
                    scenario.limitations.append(issue[1])
            else:
                run.eligible[scenario.id] = fingerprint(run, config, scenario)

    async def advance(self, run: Run, config: Settings, document: dict, grants: set[str]):
        if run.id in self.active or run.state not in (State.CREATED, State.RUNNING):
            raise Conflict("Запуск уже обрабатывается или требует подтверждения")
        self.active.add(run.id)
        try:
            run.state = State.RUNNING
            async with asyncio.timeout(900):
                await self._process(run, config, document, grants)
        except asyncio.CancelledError:
            self.finish(run, State.CANCELLED, "Запуск отменён")
            raise
        except TimeoutError:
            self.finish(run, State.FAILED, "Превышено время выполнения этапов")
        except Conflict:
            raise
        except Exception:  # noqa: BLE001 - исключения агентов не должны раскрывать входные данные
            self.finish(run, State.FAILED, f"Ошибка этапа {run.stage.value}")
        finally:
            self.active.discard(run.id)

    async def _process(self, run, config, document, grants):
        async def advisor(name, *args, **kwargs):
            start = perf_counter()
            try:
                return await self.advisor(name, *args, **kwargs)
            finally:
                self.emit(
                    run,
                    "agent_call",
                    "Вызов локальной модели завершён",
                    component=name,
                    duration=(perf_counter() - start) * 1000,
                )

        llm = advisor if self.advisor and not run.offline else None
        executor = self.executor_factory(config)
        while True:
            stage = run.stage
            component = COMPONENTS[stage]
            start = perf_counter()
            self.emit(run, "stage_started", "Этап начат", component=component)
            if stage == Stage.ANALYSIS:
                run.requirements = await RequirementsAgent(llm).analyze_document(document)
                following = Stage.PLANNING
            elif stage == Stage.PLANNING:
                run.plan = await TestPlannerAgent(llm).plan(run.requirements, config)
                self.validate(run, config, executor)
                if run.mode == Mode.AUTOMATIC:
                    run.approved = [key for key, digest in run.eligible.items() if digest in grants]
                following = Stage.EXECUTION
            elif stage == Stage.EXECUTION:
                agent = ExecutionAgent(executor)
                for scenario in run.plan.scenarios:
                    await asyncio.sleep(0)
                    if scenario.id in run.approved:
                        if run.eligible.get(scenario.id) != fingerprint(run, config, scenario):
                            raise ValueError("Сценарий изменился после подтверждения")
                        self.emit(
                            run,
                            "test_started",
                            "Проверка начата",
                            component=component,
                            scenario=scenario.id,
                        )
                        (result,) = await agent.run([scenario])
                    else:
                        # Не передаём неутверждённые операции исполнителю, даже при смене настроек.
                        result = ScenarioResult(
                            id=scenario.id,
                            name=scenario.name,
                            steps=[],
                            duration_ms=0,
                            status=Status.BLOCKED if scenario.limitations else Status.SKIPPED,
                            limitations=scenario.limitations or ["Сценарий не выбран для запуска"],
                        )
                    run.results.append(result)
                    self.emit(
                        run,
                        "test_completed",
                        f"Результат проверки {result.status.value}",
                        component=component,
                        duration=result.duration_ms,
                        scenario=scenario.id,
                    )
                following = Stage.DIAGNOSTICS
            elif stage == Stage.DIAGNOSTICS:
                run.diagnostics = FailureAnalysisAgent().analyze(
                    run.plan, run.requirements, run.results
                )
                following = Stage.REPORTING
            else:
                run.report = await ReportingAgent(llm).report(
                    config,
                    run.requirements,
                    run.plan,
                    run.results,
                    run.started_at,
                    sum(r.duration_ms for r in run.results),
                    diagnostics=run.diagnostics,
                )
                run.artifacts = {
                    fmt: f"/api/runs/{run.id}/reports?format={fmt}"
                    for fmt in ("json", "markdown", "junit")
                }
                self.emit(run, "report_created", "Отчёт сформирован", component=component)
                following = None
            self.emit(
                run,
                "stage_completed",
                "Этап завершён",
                component=component,
                duration=(perf_counter() - start) * 1000,
            )
            if not following:
                self.finish(run, State.COMPLETED, "Обработка завершена")
                return
            run.stage = following
            if following == Stage.EXECUTION and not run.eligible:
                run.plan.limitations.append("Нет сценариев, прошедших предварительную проверку")
            elif run.mode == Mode.STEP_BY_STEP and following in (Stage.PLANNING, Stage.EXECUTION):
                self.wait(run)
                return
            elif following == Stage.EXECUTION and not run.approved:
                run.plan.limitations.append(
                    "Нет действующих разрешений на автоматическое выполнение"
                )
