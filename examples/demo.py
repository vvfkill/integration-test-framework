"""Run an isolated demonstration. One response deliberately violates the API contract."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import httpx

from integration_platform.agents.execution_agent import ExecutionAgent, Executor
from integration_platform.agents.reporting_agent import ReportingAgent
from integration_platform.agents.requirements_agent import RequirementsAgent
from integration_platform.agents.test_planner_agent import TestPlannerAgent
from integration_platform.config import Settings


def products(request: httpx.Request):
    if request.method != "GET" or request.url.path != "/api/products":
        raise AssertionError("Unexpected call in demo")
    total = "1" if request.url.params["page_size"] == "100" else 1
    return httpx.Response(
        200, json={"items": [{"id": 1, "name": "Книга", "price": 0}], "total": total}
    )


async def demo():
    config = Settings.load("config/bookstore.yaml")
    config.environment = "demo"
    model = await RequirementsAgent(None).analyze("petstore.yaml")
    plan = await TestPlannerAgent(None).plan(model, config)
    plan.limitations.append(
        "Демонстрация с HTTP-заглушкой. Для page_size=100 поле total намеренно возвращается строкой."
    )
    out = Path("reports/demo")
    out.mkdir(parents=True, exist_ok=True)
    model.save(out / "requirements.json")
    plan.save(out / "plan.yaml")
    executor = Executor(config, transport=httpx.MockTransport(products))
    started_at = datetime.now(UTC)
    start = perf_counter()
    results = await ExecutionAgent(executor).run(plan.scenarios)
    report = await ReportingAgent(None).report(
        config, model, plan, results, started_at, (perf_counter() - start) * 1000
    )
    report.write(out)
    print(report.counts)
    print(out / "report.md")


if __name__ == "__main__":
    asyncio.run(demo())
