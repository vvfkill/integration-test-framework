import argparse
import asyncio
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import yaml

from .agents.execution_agent import ExecutionAgent, Executor
from .agents.llm import qwen
from .agents.reporting_agent import ReportingAgent
from .agents.requirements_agent import RequirementsAgent
from .agents.test_planner_agent import TestPlannerAgent
from .config import Settings
from .models import Requirements
from .scenarios import Plan


async def run(args):
    advisor = None if args.offline else qwen
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    config = Settings.load(args.config)
    if args.plan:
        model = Requirements.load(args.requirements)
        plan = Plan.load(args.plan)
    else:
        model = await RequirementsAgent(advisor).analyze(args.spec)
        plan = await TestPlannerAgent(advisor).plan(model, config)
        model.save(out / "requirements.json")
        plan.save(out / "plan.yaml")
        plan.save(out / "plan.json")
    print(f"Требований и выводов {len(model.requirements)}, сценариев {len(plan.scenarios)}")
    if not args.execute:
        return 0
    started_at = datetime.now(UTC)
    start = perf_counter()
    results = await ExecutionAgent(Executor(config)).run(plan.scenarios)
    report = await ReportingAgent(advisor).report(
        config, model, plan, results, started_at, (perf_counter() - start) * 1000
    )
    report.write(out)
    print(report.counts)
    return int(bool(report.counts["FAILED"] or report.counts["ERROR"] or not report.executed))


def main():
    parser = argparse.ArgumentParser(
        description="Анализ, планирование и запуск интеграционных проверок"
    )
    parser.add_argument("--spec", default="petstore.yaml")
    parser.add_argument("--config", default="config/bookstore.yaml", type=Path)
    parser.add_argument("--output", default=Path("reports"), type=Path)
    parser.add_argument("--offline", action="store_true", help="Отключить Ollama")
    parser.add_argument("--execute", action="store_true", help="Выполнить план")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--requirements", type=Path)
    args = parser.parse_args()
    if bool(args.plan) != bool(args.requirements):
        parser.error("--plan и --requirements используются вместе")
    try:
        raise SystemExit(asyncio.run(run(args)))
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(
            f"Ошибка входных данных ({type(exc).__name__}). Проверьте конфигурацию, спецификацию и план."
        )


if __name__ == "__main__":
    main()
