"""Проверка локального API с демонстрационным транспортом проекта."""

import asyncio
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from examples.demo import products
from integration_platform.agents.execution_agent import Executor
from integration_platform.api import create_app


class Backend(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = folder.name
        self.spec = Path("test_data/openapi/petstore.yaml").read_bytes()

    @asynccontextmanager
    async def client(self):
        app = create_app(
            self.directory,
            executor_factory=lambda config: Executor(
                config, transport=httpx.MockTransport(products)
            ),
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
            ) as client,
        ):
            yield client

    async def wait(self, c, url, state):
        async with asyncio.timeout(5):
            while True:
                data = (await c.get(url)).json()
                if data["state"] == state:
                    return data
                self.assertNotEqual(data["state"], "FAILED", data)
                await asyncio.sleep(0.01)

    async def test_full_workflow_and_restart(self):
        async with self.client() as c:
            self.assertEqual((await c.get("/docs")).status_code, 200)
            self.assertEqual((await c.get("/api/health")).json()["status"], "ok")
            project = (
                await c.post("/api/projects", json={"name": "Тест", "environment": "local"})
            ).json()
            path = "/api/projects/" + project["id"]
            self.assertEqual((await c.patch(path, json={"name": "Стенд"})).json()["name"], "Стенд")
            spec = (
                await c.post(path + "/specifications", files={"file": ("catalog.yaml", self.spec)})
            ).json()
            body = {"specification_id": spec["id"], "offline": True}
            url = "/api/runs/" + (await c.post(path + "/runs", json=body)).json()["id"]
            self.assertEqual((await self.wait(c, url, "WAITING_FOR_APPROVAL"))["stage"], "PLANNING")
            self.assertTrue((await c.get(url + "/requirements")).json()["requirements"])
            await c.post(url + "/approve", json={"stage": "PLANNING"})
            self.assertEqual(
                (await self.wait(c, url, "WAITING_FOR_APPROVAL"))["stage"], "EXECUTION"
            )
        async with self.client() as c:
            plan = (await c.get(url + "/scenarios")).json()
            self.assertEqual(len(plan["eligible_ids"]), 4)
            approval = {
                "stage": "EXECUTION",
                "scenario_ids": plan["eligible_ids"],
                "remember": True,
            }
            self.assertEqual((await c.post(url + "/approve", json=approval)).status_code, 202)
            self.assertEqual((await c.post(url + "/approve", json=approval)).status_code, 409)
            run = await self.wait(c, url, "COMPLETED")
            self.assertEqual((await c.get(url + "/reports")).json()["executed"], 4)
            self.assertEqual(len((await c.get(url + "/results")).json()), 29)
            self.assertTrue((await c.get(url + "/diagnostics")).json())
            self.assertIn("$.total", (await c.get(run["artifacts"]["markdown"])).text)
            self.assertEqual(
                ET.fromstring((await c.get(run["artifacts"]["junit"])).content).get("failures"), "1"
            )
            events = (await c.get(url + "/events")).json()
            self.assertEqual([e["sequence"] for e in events], list(range(1, run["sequence"] + 1)))
            stream = await c.get(
                url + "/events",
                headers={"Accept": "text/event-stream", "Last-Event-ID": str(run["sequence"] - 1)},
            )
            self.assertIn("event: completed", stream.text)
            self.assertEqual(stream.text.count("data: "), 1)
        async with self.client() as c:
            self.assertEqual((await c.get(url)).json(), run)
            auto = (
                "/api/runs/"
                + (await c.post(path + "/runs", json={**body, "mode": "automatic"})).json()["id"]
            )
            await self.wait(c, auto, "COMPLETED")
            self.assertEqual((await c.get(auto + "/reports")).json()["executed"], 4)
            pending = "/api/runs/" + (await c.post(path + "/runs", json=body)).json()["id"]
            await self.wait(c, pending, "WAITING_FOR_APPROVAL")
            self.assertEqual((await c.post(pending + "/cancel")).json()["state"], "CANCELLED")

    async def test_security_and_uploads(self):
        async with self.client() as c:
            for headers in [{"Host": "other.example"}, {"Origin": "https://other.example"}]:
                self.assertEqual((await c.get("/api/projects", headers=headers)).status_code, 403)
            valid = {"name": "Проект", "environment": "local"}
            self.assertEqual(
                (
                    await c.post(
                        "/api/projects", json={**valid, "services": {"fake": "http://127.0.0.1"}}
                    )
                ).status_code,
                422,
            )
            path = "/api/projects/" + (await c.post("/api/projects", json=valid)).json()["id"]
            for name, data, code in [
                ("../a.yaml", self.spec, 422),
                ("bad.yaml", b"[]", 422),
                ("bad.yaml", b"x: &a [*a]", 422),
                ("x.yaml", b"0" * 1_000_001, 413),
            ]:
                self.assertEqual(
                    (
                        await c.post(path + "/specifications", files={"file": (name, data)})
                    ).status_code,
                    code,
                )
            self.assertFalse((await c.get(path + "/specifications")).json())
            self.assertEqual((await c.get("/api/runs/unknown")).status_code, 404)
