import asyncio
import unittest

import httpx

from examples.demo import products
from integration_platform.agents.execution_agent import Executor
from integration_platform.config import Settings
from integration_platform.orchestrator import Orchestrator
from integration_platform.parsers.openapi_parser import load_openapi_document
from integration_platform.workflow import Approval, Conflict, Mode, Run, Stage, State


class Workflow(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.config = Settings.load("config/bookstore.yaml")
        self.doc = load_openapi_document("test_data/openapi/petstore.yaml")
        self.run_args = {
            "project_id": "project",
            "specification_id": "version",
            "environment": "local",
            "offline": True,
        }
        self.worker = Orchestrator(
            lambda run, event: self.events.append(event),
            executor_factory=lambda config: Executor(
                config, transport=httpx.MockTransport(products)
            ),
        )

    async def test_confirmation_and_automatic(self):
        run = Run(**self.run_args)
        await self.worker.advance(run, self.config, self.doc, set())
        self.assertEqual((run.state, run.stage), (State.WAITING_FOR_APPROVAL, Stage.PLANNING))
        self.worker.approve(run, Approval(stage="PLANNING"))
        await self.worker.advance(run, self.config, self.doc, set())
        self.assertFalse(run.results)
        self.assertEqual(len(run.eligible), 4)
        with self.assertRaises(Conflict):
            self.worker.approve(run, Approval(stage="EXECUTION", scenario_ids=["unknown"]))
        key = list(run.eligible)[-1]
        approval = Approval(stage="EXECUTION", scenario_ids=[key], remember=True)
        self.worker.approve(run, approval)
        with self.assertRaises(Conflict):
            self.worker.approve(run, approval)
        await self.worker.advance(run, self.config, self.doc, set())
        self.assertEqual(run.state, State.COMPLETED)
        self.assertEqual(run.report.counts["FAILED"], 1)
        self.assertEqual(run.report.executed, 1)
        self.assertEqual([e.sequence for e in self.events], list(range(1, run.sequence + 1)))
        self.assertEqual(Run.model_validate_json(run.model_dump_json()), run)
        for expected in [1, 0]:
            automatic = Run(**self.run_args, mode=Mode.AUTOMATIC)
            await self.worker.advance(automatic, self.config, self.doc, {run.eligible[key]})
            self.assertEqual(automatic.report.executed, expected)
            self.config.timeout += 1

    async def test_cancel_conflict_and_invalid_input(self):
        async def hold(*args):
            await asyncio.sleep(10)

        self.worker.advisor = hold
        run = Run(**self.run_args)
        run.offline = False
        task = asyncio.create_task(self.worker.advance(run, self.config, self.doc, set()))
        await asyncio.sleep(0)
        with self.assertRaises(Conflict):
            await self.worker.advance(run, self.config, self.doc, set())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(run.state, State.CANCELLED)
        invalid = Run(**self.run_args)
        await self.worker.advance(invalid, self.config, {}, set())
        self.assertEqual(invalid.state, State.FAILED)
        self.assertTrue(invalid.errors)
