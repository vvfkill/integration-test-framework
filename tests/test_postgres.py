"""Opt-in integration test. Only a temporary cluster on a private Unix socket is used."""

import asyncio
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import psycopg

from integration_platform.agents.data_integrity_agent import DataIntegrityAgent
from integration_platform.config import Settings
from integration_platform.models import Status


@unittest.skipUnless(os.getenv("RUN_TEMP_POSTGRES") == "1", "requires initdb and pg_ctl")
class PostgreSQL(unittest.IsolatedAsyncioTestCase):
    async def test_real_read_only_queries(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as work:
            data = work + "/pg"
            await asyncio.to_thread(
                subprocess.run,
                [
                    "initdb",
                    "-D",
                    data,
                    "-U",
                    "admin",
                    "-A",
                    "trust",
                    "--no-sync",
                    "--encoding=UTF8",
                    "--locale=C",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            await asyncio.to_thread(
                subprocess.run,
                [
                    "pg_ctl",
                    "-D",
                    data,
                    "-o",
                    f"-c listen_addresses='' -k {work} -p 55387",
                    "-l",
                    work + "/log",
                    "-w",
                    "start",
                ],
                check=True,
            )
            try:
                dsn = f"host={work} port=55387 dbname=postgres"
                with psycopg.connect(dsn, user="admin") as conn:
                    conn.execute("CREATE ROLE it_reader LOGIN")
                    conn.execute("CREATE TABLE sample (id int, value text)")
                    conn.execute("INSERT INTO sample VALUES (1,'a'),(2,'b'),(2,'b')")
                    conn.execute(
                        "CREATE VIEW tx AS SELECT current_setting('transaction_read_only') AS mode"
                    )
                    conn.execute("GRANT SELECT ON sample, tx TO it_reader")
                common = {
                    "database": "main",
                    "namespace": "public",
                    "table": "sample",
                    "filters": {"id": "${id}"},
                }
                config = Settings(
                    system="example",
                    environment="test",
                    services={"api": "http://localhost"},
                    primary="api",
                    databases={"main": {"reader": "it_reader", "dsn_env": "IT_READER_DSN"}},
                    rules={
                        "read_only": {
                            **common,
                            "table": "tx",
                            "filters": {},
                            "check": "fields",
                            "expected": {"mode": "on"},
                        },
                        "value": {**common, "check": "fields", "expected": {"value": "a"}},
                        "count": {**common, "check": "count", "count": 2},
                        "exists": {**common, "check": "exists"},
                        "absent": {**common, "check": "absent"},
                        "duplicates": {**common, "check": "unique", "unique_by": ["id"]},
                        "before": {**common, "check": "snapshot", "capture": {"value": "old"}},
                        "after": {**common, "check": "fields", "expected": {"value": "${old}"}},
                    },
                )
                agent = DataIntegrityAgent(config)
                with patch.dict(os.environ, IT_READER_DSN=dsn + " user=it_reader"):
                    for name, num in [
                        ("read_only", 1),
                        ("value", 1),
                        ("count", 2),
                        ("exists", 1),
                        ("absent", 3),
                        ("duplicates", 1),
                    ]:
                        self.assertEqual(
                            (await agent.check(name, {"id": num})).status, Status.PASSED, name
                        )
                    self.assertEqual(
                        (await agent.check("duplicates", {"id": 2})).status, Status.FAILED
                    )
                    variables = {"id": 1}
                    await agent.check("before", variables)
                    self.assertEqual(variables["old"], "a")
                    self.assertEqual((await agent.check("after", variables)).status, Status.PASSED)
                with patch.dict(os.environ, IT_READER_DSN=dsn + " user=admin"):
                    self.assertEqual(
                        (await agent.check("exists", {"id": 1})).status, Status.BLOCKED
                    )
            finally:
                await asyncio.to_thread(
                    subprocess.run, ["pg_ctl", "-D", data, "-m", "fast", "-w", "stop"], check=True
                )
