"""Generate executable cases from the contract and keep unknown expectations as drafts."""

import re
from copy import deepcopy
from math import ceil, floor

from jsonschema import Draft202012Validator
from pydantic import Field

from ..config import Binding, Settings
from ..models import Confidence, Model, Requirements, Text, stable_id
from ..scenarios import HttpStep, Inputs, Plan, Scenario, SQLStep
from .llm import Advisor, qwen

LOCATIONS = {"path": "path_params", "header": "headers", "query": "query"}


def sample(schema):
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]
    if "default" in schema:
        return schema["default"]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)
    if kind == "object" or "properties" in schema:
        return {
            key: sample(value)
            for key, value in schema.get("properties", {}).items()
            if key in schema.get("required", [])
        }
    if kind == "array":
        return [sample(schema.get("items", {})) for _ in range(min(schema.get("minItems", 1), 10))]
    if kind == "string":
        return "x" * min(schema.get("minLength", 1), schema.get("maxLength", 4096), 4096)
    if kind == "boolean":
        return True
    if kind in ("integer", "number"):
        low = max(
            schema.get("minimum", float("-inf")),
            floor(schema["exclusiveMinimum"]) + 1
            if "exclusiveMinimum" in schema
            else float("-inf"),
        )
        high = min(
            schema.get("maximum", float("inf")),
            ceil(schema["exclusiveMaximum"]) - 1 if "exclusiveMaximum" in schema else float("inf"),
        )
        return max(low, min(1, high))
    return None


def mutations(shape, required):
    if required:
        yield "required", None, False
    kind = shape.get("type")
    if isinstance(kind, str):
        yield "type", ("invalid" if kind != "string" else 42), False
    for name in (
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "exclusiveMinimum",
        "exclusiveMaximum",
    ):
        if name not in shape:
            continue
        limit = shape[name]
        direction = 1 if "min" in name.lower() else -1
        for offset in (0, -direction if not name.startswith("exclusive") else direction):
            value = limit + offset
            if name.endswith("Length"):
                if not 0 <= value <= 4096:
                    continue
                value = "x" * value
            valid = Draft202012Validator(shape).is_valid(value)
            yield name + (".edge" if not offset else ".adjacent"), value, valid


def base_inputs(op, binding):
    inputs = binding.inputs.model_dump()
    issues = list(op.limitations)
    targets = []
    for param in op.parameters:
        key = LOCATIONS.get(param.location)
        if not key:
            issues.append(f"Не поддерживается {param.location}")
            continue
        data = inputs[key]
        if param.location == "path" and param.name not in data:
            issues.append(f"Нужна фикстура {param.name}")
        value = data.setdefault(param.name, sample(param.shape))
        if (
            not Draft202012Validator(param.shape).is_valid(value)
            or isinstance(value, (list, dict))
            or value is None
        ):
            issues.append(f"Уточните значение {param.name}")
        if key == "headers":
            data[param.name] = str(value)
        targets.append((key, param.name, param.shape, param.required))
    for key in re.findall(r"\{([^{}]+)\}", op.endpoint):
        if key not in inputs["path_params"]:
            inputs["path_params"][key] = None
            issues.append(f"Не описан параметр пути {key}")
    if op.body is not None:
        if inputs["body"] is None:
            inputs["body"] = sample(op.body)
        if not Draft202012Validator(op.body).is_valid(inputs["body"]):
            issues.append("Нужна валидная фикстура JSON")
        targets.append(("body", None, op.body, op.body_required))
        if isinstance(inputs["body"], dict):
            for name, shape in op.body.get("properties", {}).items():
                targets.append(("body", name, shape, name in op.body.get("required", [])))
    return inputs, issues, targets


def operation_cases(op, requirements, config):
    binding = config.operations.get(op.key, Binding())
    base, issues, targets = base_inputs(op, binding)
    success = [int(k) for k in op.responses if k.isdigit() and len(k) == 3 and k.startswith("2")]
    default = success[0] if len(success) == 1 else None
    facts = [
        r
        for r in requirements
        if (r.method, r.endpoint) == (op.method, op.endpoint) and r.assertion
    ]
    operation_ids = [r.id for r in facts if r.assertion.context == "operation"]

    def case(label, inputs, valid, links, extra=None, integrity=False):
        limitations = issues + list(extra or [])
        code = binding.expected.get(label, default if valid else None)
        if label.startswith("response."):
            status = label.split(".", 1)[1]
            code = int(status) if status.isdigit() else None
            if status in binding.response_inputs:
                inputs = binding.response_inputs[status].model_dump()
                limitations = op.limitations.copy()
        documented = any(
            r.assertion.context == "response"
            and r.assertion.constraint == "status_code"
            and r.assertion.value == str(code)
            for r in facts
        )
        if code is None or str(code) not in op.responses or not documented:
            limitations.append("Уточните ожидаемый документированный HTTP-статус")
            code = None
        schema = op.responses.get(str(code))
        response_ids = [
            r.id
            for r in facts
            if r.assertion.context == "response"
            and r.metadata.get("status_code") == str(code)
            and (
                r.assertion.constraint == "status_code"
                or (
                    schema is not None
                    and r.assertion.constraint not in ("description", "default", "format")
                )
            )
        ]
        ids = list(dict.fromkeys(operation_ids + links + response_ids))
        step = HttpStep(
            service=binding.service or config.primary,
            method=op.method,
            path=op.endpoint,
            **Inputs.model_validate(inputs).model_dump(),
            expected_status=code,
            response_schema=schema,
            requirements=ids,
            confidence=Confidence.VERIFIED if code and not limitations else Confidence.UNVERIFIED,
            extract=binding.extract if integrity else {},
        )
        steps = [step]
        if integrity:
            steps = (
                [SQLStep(rule=r) for r in binding.before]
                + steps
                + [SQLStep(rule=r) for r in binding.after]
            )
        return Scenario(
            id=stable_id("case", step.service, op.key, label),
            name=f"{op.key} · {label}",
            description=op.summary or op.description or op.key,
            requirements=ids,
            steps=steps,
            data=binding.data,
            preconditions=[f"Доступен сервис {step.service}"],
            priority="high" if valid else "normal",
            limitations=limitations,
        )

    yield case("positive", base, True, [], integrity=bool(binding.before or binding.after))
    for status in op.responses:
        if status == str(binding.expected.get("positive", default)):
            continue
        label = f"response.{status}"
        links = [
            r.id
            for r in facts
            if r.assertion.constraint == "status_code" and r.assertion.value == status
        ]
        yield case(label, base, False, links, [f"Уточните условия получения HTTP {status}"])
    for key, name, shape, required in targets:
        context = "request_body" if key == "body" else "parameter"
        prop = ("$body" + ("." + name if name else "")) if key == "body" else name
        for variant, value, valid in mutations(shape, required):
            inputs = deepcopy(base)
            extra = []
            if name is None:
                inputs["body"] = value
            elif variant == "required":
                if key == "path_params":
                    extra.append("Пропуск сегмента изменит маршрут")
                else:
                    inputs[key].pop(name, None)
            else:
                inputs[key][name] = str(value) if key == "headers" else value
            if key != "body" and variant == "type" and shape.get("type") == "string":
                extra.append("HTTP сериализует параметр как строку")
            links = [
                r.id
                for r in facts
                if r.assertion.context == context
                and r.assertion.property == prop
                and r.assertion.constraint == variant.split(".")[0]
            ]
            label = ".".join(x for x in (key, name, variant) if x)
            yield case(label, inputs, valid, links, extra)


class Proposal(Model):
    process: Text
    order: list[int] = Field(min_length=2, max_length=50)
    rationale: Text


class Suggestions(Model):
    proposals: list[Proposal] = Field(max_length=20)


class TestPlannerAgent:
    def __init__(self, advisor: Advisor | None = qwen):
        self.advisor = advisor

    async def plan(self, model: Requirements, config: Settings) -> Plan:
        verified = model.verified
        scenarios = [s for op in model.operations for s in operation_cases(op, verified, config)]
        ids = {r.id for r in verified}
        for process in config.processes:
            process = process.model_copy(deep=True)
            linked = set(process.requirements)
            for step in process.steps:
                if isinstance(step, HttpStep):
                    linked.update(step.requirements)
            if linked - ids:
                process.limitations.append("Неизвестное или неподтверждённое требование")
            scenarios.append(process)
        plan = Plan(scenarios=scenarios, limitations=model.limitations.copy())
        if self.advisor and (config.processes or config.business_context):
            processes = {
                p.id: [
                    f"{s.service} {s.method} {s.path}"
                    if isinstance(s, HttpStep)
                    else f"SQL {s.rule}"
                    for s in p.steps
                ]
                for p in config.processes
            }
            try:
                raw = await self.advisor(
                    "TestPlannerAgent",
                    "Проанализируй бизнес-контекст и предложи последовательности шагов внутри заданных процессов. "
                    'Не добавляй операции или связи. Ответ {"proposals":[{"process":"id","order":[1,2],"rationale":"обоснование"}]}. Нумерация с 1.',
                    {
                        "processes": processes,
                        "context": config.business_context,
                        "business": [r.description for r in model.verified if r.kind == "business"],
                    },
                    schema=Suggestions,
                )
                for p in Suggestions.model_validate_json(raw, strict=True).proposals:
                    if p.process in processes and all(
                        1 <= n <= len(processes[p.process]) for n in p.order
                    ):
                        plan.suggestions.append(f"{p.process} {p.order} · {p.rationale}")
            except Exception:  # noqa: BLE001 - isolate failures in external callbacks
                plan.limitations.append("Рекомендации планировщика недоступны")
        return plan
