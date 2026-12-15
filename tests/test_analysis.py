import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from integration_platform.agents.analysis_validator import AnalysisValidator
from integration_platform.agents.requirements_agent import (
    RequirementsAgent,
    run_agent_request,
)
from integration_platform.agents.test_planner_agent import TestPlannerAgent as Planner
from integration_platform.config import Binding, Settings
from integration_platform.models import Confidence, Requirements
from integration_platform.parsers.contract_facts import extract_contract_facts
from integration_platform.parsers.openapi_parser import (
    OpenAPIParseError,
    load_openapi_document,
    parse_openapi_document,
)
from integration_platform.parsers.openapi_resolver import resolve_json_pointer
from integration_platform.scenarios import Plan


class Analysis(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_files_never_invoke_model(self):
        advisor = AsyncMock()
        with (
            tempfile.TemporaryDirectory() as work,
            patch(
                "integration_platform.agents.tools.openapi_tools.OPENAPI_DIRECTORY",
                Path(work).resolve(),
            ),
        ):
            for name, content in [
                ("bad.yaml", "["),
                ("x.json", "{}"),
                ("x.yaml", "openapi: 3.0.0\npaths: {}"),
                ("missing.yaml", None),
                ("../secret.yaml", None),
            ]:
                if content:
                    (Path(work) / name).write_text(content)
                with self.assertRaises(OpenAPIParseError):
                    await RequirementsAgent(advisor).analyze(name)
        advisor.assert_not_awaited()
        self.assertIn("ошибка", await run_agent_request("Нет файла"))

    async def test_once_even_with_correction(self):
        advisor = AsyncMock(side_effect=["wrong", '{"findings":[]}'])
        with (
            patch(
                "integration_platform.parsers.contract_facts.parse_openapi_document",
                wraps=parse_openapi_document,
            ) as parse,
            patch(
                "integration_platform.agents.requirements_agent.load_openapi_document",
                wraps=load_openapi_document,
            ) as load,
        ):
            model = await RequirementsAgent(advisor).analyze("petstore.yaml")
        parse.assert_called_once()
        load.assert_called_once()
        self.assertEqual(advisor.await_count, 2)
        self.assertFalse(model.incomplete)
        self.assertEqual(model, Requirements.model_validate_json(model.model_dump_json()))
        other = await RequirementsAgent(None).analyze("petstore.yaml")
        self.assertEqual(model.verified, other.verified)
        doc = load_openapi_document("test_data/openapi/petstore.yaml")
        self.assertTrue(all(resolve_json_pointer(doc, r.source_pointer)[0] for r in other.verified))
        self.assertIn(
            "#/components/schemas/ProductCreate/properties/price/minimum",
            {r.source_pointer for r in model.verified},
        )

    async def test_failure_fallback(self):
        for advisor, calls in [
            (AsyncMock(return_value="{}"), 2),
            (AsyncMock(side_effect=TimeoutError), 1),
        ]:
            model = await RequirementsAgent(advisor).analyze("petstore.yaml")
            self.assertTrue(model.incomplete)
            self.assertGreater(len(model.verified), 0)
            self.assertEqual(advisor.await_count, calls)

    def test_evidence_and_classification(self):
        doc = load_openapi_document("test_data/openapi/petstore.yaml")
        validator = AnalysisValidator(doc, extract_contract_facts(doc))
        claim = {
            "context": "request_body",
            "property": "$body.price",
            "constraint": "minimum",
            "value": 0,
        }
        base = {
            "kind": "technical",
            "source_pointer": "#/components/schemas/ProductCreate/properties/price/minimum",
            "endpoint": "/products",
            "method": "POST",
            "description": "Непроверенный текст",
            "assertion": claim,
        }

        def check(**changes):
            return validator.validate(json.dumps({"findings": [{**base, **changes}]}))[0]

        self.assertEqual(check().status, Confidence.VERIFIED)
        self.assertNotEqual(check().description, base["description"])
        for wrong in [
            {"endpoint": "/ghost"},
            {"source_pointer": "#/ghost"},
            {"assertion": {**claim, "property": "$body.ghost"}},
            {"assertion": {**claim, "value": False}},
            {"assertion": {**claim, "value": 1}},
        ]:
            self.assertEqual(check(**wrong).status, Confidence.CONTRADICTED)
        self.assertEqual(check(kind="business", assertion=None).status, Confidence.UNVERIFIED)
        self.assertEqual(check(kind="assumption", assertion=None).status, Confidence.UNVERIFIED)
        self.assertEqual(check(source_pointer="#/info").status, Confidence.UNVERIFIED)
        for findings in [
            [base, base],
            [{**base, "kind": "question"}],
            [{}],
            [{**base, "kind": "new"}],
        ]:
            with self.assertRaises(ValueError):
                validator.validate(json.dumps({"findings": findings}))

    async def test_planner_boundaries_and_conditions(self):
        model = await RequirementsAgent(None).analyze("petstore.yaml")
        config = Settings.load("config/bookstore.yaml")
        plan = await Planner(None).plan(model, config)
        cases = {s.name: s for s in plan.scenarios}
        self.assertEqual(
            cases["POST /products · body.price.minimum.edge"].steps[0].body["price"], 0
        )
        self.assertNotIn("name", cases["POST /products · body.name.required"].steps[0].body)
        self.assertIsNone(cases["POST /products · body.name.required"].steps[0].expected_status)
        self.assertTrue(cases["POST /products · response.409"].limitations)
        self.assertEqual(
            cases["GET /products · query.page_size.maximum.adjacent"].steps[0].query["page_size"],
            101,
        )
        self.assertIn(
            "items", cases["GET /products · positive"].steps[0].response_schema["properties"]
        )
        config.operations["POST /products"] = Binding(
            expected={"body.name.required": 400}, before=["before"], after=["after"]
        )
        updated = await Planner(None).plan(model, config)
        cases = {s.name: s for s in updated.scenarios}
        self.assertEqual(cases["POST /products · body.name.required"].steps[0].expected_status, 400)
        self.assertEqual(
            [s.kind for s in cases["POST /products · positive"].steps], ["sql", "http", "sql"]
        )
        with tempfile.TemporaryDirectory() as folder:
            for ext in (".yaml", ".json"):
                path = Path(folder) / ("plan" + ext)
                plan.save(path)
                self.assertEqual(plan, Plan.load(path))

    async def test_reference_chains_override_and_missing_ref(self):
        doc = {
            "openapi": "3.1.0",
            "info": {"title": "A", "version": "1"},
            "paths": {
                "/a": {
                    "parameters": [{"$ref": "#/components/parameters/base"}],
                    "get": {
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "schema": {"type": "integer", "minimum": 2},
                            }
                        ],
                        "responses": {"200": {"$ref": "#/components/responses/alias"}},
                    },
                }
            },
            "components": {
                "parameters": {
                    "base": {
                        "name": "q",
                        "in": "query",
                        "schema": {"type": "integer", "minimum": 1},
                    }
                },
                "responses": {
                    "alias": {"$ref": "#/components/responses/actual"},
                    "actual": {
                        "description": "OK",
                        "content": {"application/json": {"schema": {"type": "integer"}}},
                    },
                },
            },
        }
        advisor = AsyncMock(return_value='{"findings":[]}')
        with (
            tempfile.TemporaryDirectory() as work,
            patch(
                "integration_platform.agents.tools.openapi_tools.OPENAPI_DIRECTORY",
                Path(work).resolve(),
            ),
        ):
            path = Path(work) / "api.json"
            path.write_text(json.dumps(doc))
            model = await RequirementsAgent(advisor).analyze(path.name)
            self.assertEqual(model.operations[0].responses["200"], {"type": "integer"})
            self.assertEqual(
                [r.assertion.value for r in model.verified if r.assertion.constraint == "minimum"],
                [2],
            )
            self.assertIn(
                "#/components/responses/actual/content/application~1json/schema/type",
                {r.source_pointer for r in model.verified},
            )
            del doc["components"]["responses"]["actual"]
            path.write_text(json.dumps(doc))
            partial = await RequirementsAgent(advisor).analyze(path.name)
            self.assertTrue(partial.incomplete)
            advisor.assert_awaited_once()

    async def test_explicit_response_fixture_and_unverified_status(self):
        model = await RequirementsAgent(None).analyze("petstore.yaml")
        config = Settings.load("config/bookstore.yaml")
        config.operations["GET /products/{product_id}"] = Binding(
            response_inputs={"404": {"path_params": {"product_id": 100}}}
        )
        for r in model.verified:
            if r.assertion.constraint == "status_code" and r.assertion.value == "201":
                r.status = Confidence.UNVERIFIED
        cases = {s.name: s for s in (await Planner(None).plan(model, config)).scenarios}
        self.assertIsNone(cases["POST /products · positive"].steps[0].expected_status)
        explicit = cases["GET /products/{product_id} · response.404"]
        self.assertEqual(explicit.steps[0].expected_status, 404)
        self.assertFalse(explicit.limitations)
        self.assertEqual(explicit.steps[0].path_params["product_id"], 100)

    async def test_internal_path_item_and_invalid_schema(self):
        doc = {
            "openapi": "3.1.0",
            "info": {"title": "A", "version": "1"},
            "paths": {"/catalog": {"$ref": "#/components/pathItems/catalog"}},
            "components": {
                "pathItems": {"catalog": {"get": {"responses": {"200": {"description": "OK"}}}}}
            },
        }
        advisor = AsyncMock(return_value='{"findings":[]}')
        with (
            tempfile.TemporaryDirectory() as work,
            patch(
                "integration_platform.agents.tools.openapi_tools.OPENAPI_DIRECTORY",
                Path(work).resolve(),
            ),
        ):
            path = Path(work) / "api.json"
            path.write_text(json.dumps(doc))
            model = await RequirementsAgent(advisor).analyze(path.name)
            self.assertEqual(model.operations[0].key, "GET /catalog")
            self.assertEqual(
                model.operations[0].source_pointer, "#/components/pathItems/catalog/get"
            )
            self.assertTrue(
                all(resolve_json_pointer(doc, r.source_pointer)[0] for r in model.verified)
            )
            doc["components"]["pathItems"]["catalog"]["get"]["responses"]["200"]["content"] = {
                "application/json": {"schema": {"type": "wrong"}}
            }
            path.write_text(json.dumps(doc))
            with self.assertRaises(OpenAPIParseError):
                await RequirementsAgent(advisor).analyze(path.name)
            advisor.assert_awaited_once()
