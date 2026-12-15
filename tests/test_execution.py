import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import psycopg

from integration_platform.agents.data_integrity_agent import DataIntegrityAgent, query
from integration_platform.agents.execution_agent import ExecutionAgent, Executor
from integration_platform.agents.reporting_agent import ReportingAgent
from integration_platform.agents.requirements_agent import RequirementsAgent
from integration_platform.agents.test_planner_agent import TestPlannerAgent as Planner
from integration_platform.config import Rule, Settings
from integration_platform.models import Category, Status
from integration_platform.scenarios import HttpStep, Plan, Scenario, SQLStep


def settings(**extra):
    return Settings(
        system="example",
        environment="test",
        services={"a": "https://a.test/api", "b": "https://b.test"},
        primary="a",
        **extra,
    )


def http(**kwargs):
    return HttpStep(
        **{
            "method": "GET",
            "service": "a",
            "path": "/list",
            "confidence": "VERIFIED",
            "expected_status": 200,
            **kwargs,
        }
    )


def case(*steps, **kwargs):
    return Scenario(id="scenario", name="A & B", description="test", steps=list(steps), **kwargs)


def rule(**kwargs):
    return Rule(
        **{
            "database": "db",
            "namespace": "public",
            "table": "products",
            "filters": {"id": "${id}"},
            "check": "exists",
            **kwargs,
        }
    )


class Execution(unittest.IsolatedAsyncioTestCase):
    async def test_workflow_and_planner(self):
        def handler(req):
            if req.url.host == "a.test":
                self.assertEqual(req.url.path, "/api/list")
                return httpx.Response(200, json={"id": 5, "secret": "should-not-appear"})
            self.assertEqual(str(req.url), "https://b.test/items/5?q=5")
            self.assertEqual(req.headers["X-Test"], "item-5")
            self.assertEqual(json.loads(req.content), {"id": 5})
            return httpx.Response(201, json={"item": {"id": 5}})

        scenario = case(
            http(extract={"id": "#/id"}),
            http(
                service="b",
                method="POST",
                path="/items/{id}",
                path_params={"id": "${id}"},
                query={"q": "${id}"},
                headers={"X-Test": "item-${id}"},
                body={"id": "${id}"},
                expected_status=201,
                fields={"#/item/id": "${id}"},
            ),
        )
        config = settings(processes=[scenario])
        model = await RequirementsAgent(None).analyze("petstore.yaml")
        advisor = AsyncMock(
            return_value='{"proposals":[{"process":"scenario","order":[1,2],"rationale":"проверка"},{"process":"unknown","order":[1,3],"rationale":"нет"}]}'
        )
        plan = await Planner(advisor).plan(model, config)
        self.assertEqual(len(plan.suggestions), 1)
        result = await Executor(config, transport=httpx.MockTransport(handler)).execute(
            plan.scenarios[-1]
        )
        self.assertEqual(result.status, Status.PASSED)
        self.assertNotIn("should-not-appear", result.model_dump_json())

    async def test_preflight_safety(self):
        for invalid in [
            {"path": "https://elsewhere.test"},
            {"path": "//other"},
            {"path": "/api/%2e%2e"},
            {"path": "/../"},
            {"headers": {"Host": "x"}},
            {"response_schema": {"$ref": "https://example.test"}},
            {"path": "/{id}"},
            {"expected_status": 700},
        ]:
            with self.assertRaises(ValueError):
                http(**invalid)
        config = settings()
        config.environment = "prod"
        executor = Executor(
            config, transport=httpx.MockTransport(lambda req: self.fail("unexpected request"))
        )
        for step in [
            http(confidence="UNVERIFIED"),
            http(expected_status=None),
            http(method="DELETE"),
            http(service="other"),
            http(query={"x": "${unknown}"}),
            SQLStep(rule="missing"),
            http(path="/{id}", path_params={"id": ".."}),
        ]:
            result = await executor.execute(case(http(), step))
            self.assertEqual(result.status, Status.BLOCKED)
        self.assertEqual(
            (await executor.execute(case(http(), setup=["delete"]))).status, Status.BLOCKED
        )
        self.assertEqual(
            (await executor.execute(case(http(), enabled=False))).status, Status.SKIPPED
        )

    async def test_failures_cleanup_and_dependencies(self):
        cleanup = AsyncMock()
        setup = AsyncMock()
        for step, response, status, category in [
            (
                http(),
                httpx.Response(302, headers={"Location": "https://bad.test"}),
                Status.FAILED,
                Category.API,
            ),
            (
                http(fields={"#/id": 1}),
                httpx.Response(200, json={"id": True}),
                Status.FAILED,
                Category.API,
            ),
            (
                http(response_schema={"type": "object", "required": ["id"]}),
                httpx.Response(200, json={}),
                Status.FAILED,
                Category.API,
            ),
            (
                http(extract={"id": "#/x"}),
                httpx.Response(200, json={}),
                Status.ERROR,
                Category.SCENARIO,
            ),
            (http(), httpx.ReadTimeout("timeout"), Status.ERROR, Category.INFRA),
            (http(), httpx.ConnectError("network"), Status.ERROR, Category.INFRA),
        ]:

            def respond(request, response=response):
                if isinstance(response, Exception):
                    raise response
                return response

            transport = httpx.MockTransport(respond)
            result = await Executor(
                settings(), transport=transport, hooks={"clean": cleanup, "seed": setup}
            ).execute(case(step, http(), setup=["seed"], cleanup=["clean"]))
            self.assertEqual((result.status, result.steps[1].category), (status, category))
            self.assertEqual(result.steps[2].status, Status.SKIPPED)
            self.assertEqual(result.steps[3].status, Status.PASSED)
        self.assertEqual(cleanup.await_count, 6)

    async def test_db_mapping_and_eventual_consistency(self):
        db = {"reader": "reader", "dsn_env": "FAKE_DSN"}
        config = settings(
            databases={"db": db, "replica": db},
            rules={
                "read": rule(check="snapshot", capture={"price": "before"}),
                "match": rule(
                    database="replica",
                    check="fields",
                    expected={"price": "${before}", "id": "${api_id}"},
                    timeout=1,
                    interval=0.01,
                ),
            },
        )
        reader = AsyncMock(side_effect=[[(10,)], [], [(10, 5)]])
        integrity = DataIntegrityAgent(config, reader)
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"id": 5}))
        result = await Executor(config, transport=transport, integrity=integrity).execute(
            case(
                SQLStep(rule="read"),
                http(extract={"api_id": "#/id"}),
                SQLStep(rule="match"),
                data={"id": 5},
            )
        )
        self.assertEqual(result.status, Status.PASSED)
        self.assertEqual(reader.await_count, 3)
        sql, params, _ = query(config.rules["read"], {"id": "unsafe input"})
        self.assertNotIn("unsafe input", sql.as_string())
        self.assertEqual(params, ["unsafe input"])
        for name, values in [("unknown", {}), ("read", {}), ("read", {"id": 5})]:
            with patch.dict(os.environ, clear=True):
                self.assertEqual(
                    (await DataIntegrityAgent(config).check(name, values)).status, Status.BLOCKED
                )
        reader.side_effect = psycopg.OperationalError("sensitive exception")
        error = await integrity.check("read", {"id": 5})
        self.assertEqual(error.status, Status.ERROR)
        self.assertNotIn("sensitive", error.model_dump_json())

    async def test_reporting(self):
        config = settings()
        model = await RequirementsAgent(None).analyze("petstore.yaml")
        generated = await Planner(None).plan(model, config)

        def handler(req):
            if req.url.path.endswith("error"):
                raise httpx.ReadTimeout("unavailable")
            return httpx.Response(200, json={"items": [], "total": 0})

        group = [
            generated.scenarios[0],
            case(http(expected_status=404)),
            case(http(path="/error")),
            case(http(), enabled=False),
            case(http(expected_status=None)),
        ]
        for i, s in enumerate(group):
            s.id = str(i)
        plan = Plan(scenarios=group)
        results = await ExecutionAgent(
            Executor(config, transport=httpx.MockTransport(handler))
        ).run(group)
        advisor = AsyncMock(return_value='{"explanation":"ok","counts":{"PASSED":999}}')
        report = await ReportingAgent(advisor).report(
            config, model, plan, results, datetime.now(UTC), 33.5
        )
        self.assertEqual(report.executed, 3)
        self.assertTrue(all(n == 1 for n in report.counts.values()))
        self.assertIsNone(report.explanation)
        self.assertEqual(len(report.diagnostics), 3)
        self.assertTrue(report.covered)
        self.assertEqual(report.diagnostics[0].evidence, "#/results/1/steps/0")
        with tempfile.TemporaryDirectory() as folder:
            report.write(folder)
            root = ET.parse(Path(folder) / "junit.xml").getroot()
            self.assertEqual(root.attrib["skipped"], "2")
            self.assertEqual(len(root.findall("testcase/failure")), 1)
            self.assertEqual(len(root.findall("testcase/error")), 1)
            self.assertIn("HTTP 404", (Path(folder) / "report.md").read_text())
            self.assertEqual(report, type(report).load(Path(folder) / "report.json"))

    async def test_missing_database_settings_block_before_write(self):
        config = settings(
            databases={"db": {"reader": "reader", "dsn_env": "MISSING_DSN"}},
            rules={"check": rule(filters={})},
        )
        executor = Executor(
            config, transport=httpx.MockTransport(lambda req: self.fail("unexpected mutation"))
        )
        with patch.dict(os.environ, clear=True):
            result = await executor.execute(case(http(method="POST"), SQLStep(rule="check")))
        self.assertEqual(result.status, Status.BLOCKED)
        self.assertEqual(result.steps[0].category, Category.CONFIG)

    async def test_response_limits_and_secrets(self):
        async def handler(request):
            return httpx.Response(200, json={"message": "Bearer opaque", "api_key": "opaque"})

        executor = Executor(settings(), transport=httpx.MockTransport(handler))
        result = await executor.execute(case(http()))
        self.assertNotIn("opaque", result.model_dump_json())
        executor.transport = httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"x" * 2_000_001)
        )
        self.assertEqual((await executor.execute(case(http()))).status, Status.ERROR)
