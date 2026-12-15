"""Optional smoke test against the local model, using only repository fixtures."""

import os
import unittest
from datetime import UTC, datetime
from time import perf_counter

import httpx

from examples.demo import products
from integration_platform.agents.execution_agent import ExecutionAgent, Executor
from integration_platform.agents.reporting_agent import ReportingAgent
from integration_platform.agents.requirements_agent import RequirementsAgent
from integration_platform.agents.test_planner_agent import TestPlannerAgent as Planner
from integration_platform.config import Settings
from integration_platform.scenarios import HttpStep, Scenario


@unittest.skipUnless(os.getenv("RUN_LOCAL_OLLAMA") == "1", "requires local Ollama with qwen3:4b")
class Ollama(unittest.IsolatedAsyncioTestCase):
    async def test_local_workflow(self):
        config = Settings.load("config/bookstore.yaml")
        config.environment = "demo"
        config.business_context = "Проверить разные страницы каталога."
        config.processes = [
            Scenario(
                id="catalog",
                name="Пагинация",
                description="Загрузить две страницы каталога",
                steps=[
                    HttpStep(
                        service="products",
                        path="/products",
                        method="GET",
                        query={"page": p, "page_size": 10},
                        expected_status=200,
                        confidence="VERIFIED",
                    )
                    for p in (1, 2)
                ],
            )
        ]
        model = await RequirementsAgent().analyze("petstore.yaml")
        plan = await Planner().plan(model, config)
        start = perf_counter()
        started_at = datetime.now(UTC)
        results = await ExecutionAgent(
            Executor(config, transport=httpx.MockTransport(products))
        ).run(plan.scenarios)
        report = await ReportingAgent().report(
            config, model, plan, results, started_at, (perf_counter() - start) * 1000
        )
        self.assertFalse(model.incomplete, model.limitations)
        self.assertNotIn("Рекомендации планировщика недоступны", plan.limitations)
        self.assertTrue(report.explanation)
        self.assertEqual(report.counts["FAILED"], 1)
        self.assertEqual(report.counts["PASSED"], 4)
