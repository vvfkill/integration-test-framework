"""Детерминированное выполнение шагов и проверок без участия модели."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from time import perf_counter
from urllib.parse import quote

import httpx
from jsonschema import Draft202012Validator

from ..config import Settings
from ..models import Category, Confidence, ScenarioResult, Status, StepResult
from ..parsers.openapi_resolver import resolve_json_pointer
from ..scenarios import Inputs, Scenario, SQLStep, substitute, validate_path
from ..security import redact
from .data_integrity_agent import DataIntegrityAgent

Hook = Callable[[dict], Awaitable[None]]


async def send_request(client, method, url, inputs, timeout):
    """Ограничиваем общее время и объём распакованного ответа даже при непрерывной передаче."""
    async with (
        asyncio.timeout(timeout),
        client.stream(
            method, url, params=inputs.query, headers=inputs.headers, json=inputs.body
        ) as response,
    ):
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > 2_000_000:
                raise httpx.RequestError("Превышен размер ответа")
            body.extend(chunk)
        return httpx.Response(response.status_code, content=bytes(body))


def request_inputs(step, variables):
    return Inputs.model_validate(
        substitute(step.model_dump(include=set(Inputs.model_fields)), variables)
    )


def url_for(config, step, inputs):
    path = step.path
    for name, value in inputs.path_params.items():
        if value is None or isinstance(value, (dict, list)):
            raise ValueError("Нужен скалярный параметр пути")
        segment = str(value)
        if not segment or segment in (".", "..") or re.search(r"[/\\%?#\x00-\x1f]", segment):
            raise ValueError("Небезопасный параметр пути")
        path = path.replace("{" + name + "}", quote(segment, safe=""))
    validate_path(step.path)
    base = config.services[step.service].rstrip("/")
    target = httpx.URL(base + path)
    origin = httpx.URL(base)
    if (target.scheme, target.host, target.port) != (origin.scheme, origin.host, origin.port):
        raise ValueError("Адрес выходит за границы сервиса")
    return target


def check_response(step, response, variables, result):
    fields = substitute(step.fields, variables)
    result.expected = {
        "status": step.expected_status,
        "fields": fields,
        "schema": step.response_schema,
    }
    try:
        body = response.json()
    except (ValueError, UnicodeError):
        body = None
        is_json = False
    else:
        is_json = True
    result.actual = {"status": response.status_code, "json": body, "is_json": is_json}
    result.status = Status.FAILED
    result.category = Category.API
    if response.status_code != step.expected_status:
        result.message = "Неожиданный HTTP-статус"
    elif (step.response_schema is not None or fields or step.extract) and not is_json:
        result.message = "Нет ожидаемого JSON"
    elif step.response_schema is not None and (
        error := next(Draft202012Validator(step.response_schema).iter_errors(body), None)
    ):
        result.message = f"Нарушена схема ответа ({error.validator}, {error.json_path})"
        result.actual["violation"] = {
            "constraint": error.validator,
            "property": "$response"
            + "".join("[]" if isinstance(part, int) else "." + part for part in error.path),
        }
    else:
        for pointer, value in fields.items():
            found, actual = resolve_json_pointer(body, pointer)
            if not found or not Draft202012Validator({"const": value}).is_valid(actual):
                result.message = f"Не совпадает поле {pointer}"
                return
        captured = {}
        for name, pointer in step.extract.items():
            found, value = resolve_json_pointer(body, pointer)
            if not found:
                result.status = Status.ERROR
                result.category = Category.SCENARIO
                result.message = f"Невозможно извлечь {pointer}"
                return
            captured[name] = value
        variables.update(captured)
        result.status = Status.PASSED
        result.category = None


class Executor:
    def __init__(
        self,
        config: Settings,
        *,
        transport=None,
        integrity=None,
        hooks: dict[str, Hook] | None = None,
    ):
        self.config = config
        self.transport = transport
        self.integrity = integrity or DataIntegrityAgent(config)
        self.hooks = hooks or {}

    def preflight(self, scenario):
        if scenario.limitations:
            return Category.SCENARIO, " · ".join(scenario.limitations)
        hooks = scenario.setup + scenario.cleanup
        if hooks and (self.config.environment != "test" or any(h not in self.hooks for h in hooks)):
            return Category.CONFIG, "Подготовка и очистка требуют разрешённых функций в test"
        known = dict(scenario.data)
        for step in scenario.steps:
            if isinstance(step, SQLStep):
                if reason := self.integrity.configuration_error(step.rule):
                    return Category.CONFIG, reason
                rule = self.config.rules[step.rule]
                substitute([rule.filters, rule.expected], known)
                known.update(dict.fromkeys(rule.capture.values(), "capture"))
                continue
            if step.service not in self.config.services:
                return Category.CONFIG, "Сервис не настроен"
            if step.method not in ("GET", "HEAD", "OPTIONS") and self.config.environment != "test":
                return Category.CONFIG, "Изменение данных разрешено только в test"
            if step.confidence != Confidence.VERIFIED or step.expected_status is None:
                return Category.SCENARIO, "Необходимо подтвердить ожидаемый результат"
            inputs = request_inputs(step, known)
            url_for(self.config, step, inputs)
            substitute(step.fields, known)
            known.update(dict.fromkeys(step.extract, "capture"))
        return None

    async def perform(self, client, step, variables, index):
        start = perf_counter()
        if isinstance(step, SQLStep):
            result = await self.integrity.check(step.rule, variables, index)
        else:
            result = StepResult(
                step=index,
                operation=f"{step.service} · {step.method} {step.path}",
                status=Status.ERROR,
                requirements=step.requirements,
            )
            try:
                inputs = request_inputs(step, variables)
                url = url_for(self.config, step, inputs)
                result.expected = {"status": step.expected_status}
                response = await send_request(client, step.method, url, inputs, self.config.timeout)
                check_response(step, response, variables, result)
            except (httpx.TimeoutException, TimeoutError):
                result.category = Category.INFRA
                result.message = "Тайм-аут HTTP"
            except (httpx.InvalidURL, httpx.LocalProtocolError):
                result.category = Category.SCENARIO
                result.message = "Некорректный запрос"
            except (httpx.RequestError, OSError):
                result.category = Category.INFRA
                result.message = "Сетевая ошибка HTTP"
            except (KeyError, TypeError, ValueError):
                result.status = Status.ERROR
                result.category = Category.SCENARIO
                result.message = "Некорректные данные шага"
        result.actual = redact(result.actual)
        result.expected = redact(result.expected)
        result.duration_ms = (perf_counter() - start) * 1000
        return result

    async def execute(self, scenario: Scenario) -> ScenarioResult:
        start = perf_counter()
        results = []
        variables = scenario.data.copy()

        def finish(status):
            return ScenarioResult(
                id=scenario.id,
                name=scenario.name,
                status=status,
                steps=results,
                duration_ms=(perf_counter() - start) * 1000,
                limitations=scenario.limitations,
            )

        if not scenario.enabled:
            return finish(Status.SKIPPED)
        try:
            scenario = Scenario.model_validate(scenario.model_dump())
            problem = self.preflight(scenario)
        except (KeyError, ValueError, TypeError):
            problem = Category.SCENARIO, "Некорректный сценарий или отсутствует переменная"
        if problem:
            results.append(
                StepResult(
                    step=0,
                    operation="preflight",
                    status=Status.BLOCKED,
                    category=problem[0],
                    message=problem[1],
                )
            )
            return finish(Status.BLOCKED)

        async def hook(name, phase, index):
            began = perf_counter()
            result = StepResult(step=index, operation=f"{phase} {name}", status=Status.PASSED)
            try:
                async with asyncio.timeout(self.config.timeout):
                    await self.hooks[name](variables)
            except Exception:  # noqa: BLE001 - изолируем сбои внешних обработчиков
                result.status = Status.ERROR
                result.category = Category.SCENARIO
                result.message = "Ошибка разрешённой функции"
            result.duration_ms = (perf_counter() - began) * 1000
            results.append(result)
            return result.status

        status = Status.PASSED
        try:
            for i, name in enumerate(scenario.setup):
                status = await hook(name, "setup", i - len(scenario.setup))
                if status != Status.PASSED:
                    break
            async with httpx.AsyncClient(
                transport=self.transport,
                timeout=self.config.timeout,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                for index, step in enumerate(scenario.steps, 1):
                    if status != Status.PASSED:
                        results.append(
                            StepResult(
                                step=index,
                                operation=step.kind,
                                status=Status.SKIPPED,
                                message="Предыдущий шаг не выполнен",
                            )
                        )
                        continue
                    result = await self.perform(client, step, variables, index)
                    results.append(result)
                    status = result.status
        finally:
            for i, name in enumerate(scenario.cleanup, len(scenario.steps) + 1):
                if await hook(name, "cleanup", i) == Status.ERROR:
                    status = Status.ERROR
        return finish(status)


class ExecutionAgent:
    def __init__(self, executor: Executor):
        self.executor = executor

    async def run(self, scenarios: list[Scenario]) -> list[ScenarioResult]:
        return [await self.executor.execute(scenario) for scenario in scenarios]
