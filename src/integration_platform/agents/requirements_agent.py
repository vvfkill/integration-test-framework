import asyncio
import json
import re
from pathlib import Path

from ..models import Requirements
from ..parsers.contract_facts import extract_contract_facts
from ..parsers.openapi_parser import (
    HTTP_METHODS,
    OpenAPIParseError,
    load_openapi_document,
)
from ..scenarios import validate_path
from .analysis_validator import AnalysisValidator, technical_requirement
from .llm import Advisor, qwen
from .tools.openapi_tools import _resolve_openapi_path

SKILL = Path(__file__).resolve().parents[1] / "skills/openapi-analysis/SKILL.md"


def validate_document(doc):
    """Проверить структуру операций до нормализации и вызова модели."""
    json.dumps(doc, allow_nan=False)
    if not re.fullmatch(r"3\.[01]\.\d+(?:[-+].+)?", doc["openapi"]):
        raise OpenAPIParseError("Поддерживаются OpenAPI 3.0 и 3.1")
    if not all(
        isinstance(doc["info"][key], str) and doc["info"][key] for key in ("title", "version")
    ):
        raise OpenAPIParseError("Требуются название и версия API")
    for path, path_item in doc["paths"].items():
        if path.startswith("x-"):
            continue
        validate_path(path)
        for method, op in path_item.items():
            if method.lower() not in HTTP_METHODS:
                continue
            if not isinstance(op, dict) or not op.get("responses"):
                raise OpenAPIParseError("Не заданы ответы операции")
            for obj in (path_item, op):
                if not isinstance(obj.get("parameters", []), list):
                    raise OpenAPIParseError("Некорректный список параметров")
                for param in obj.get("parameters", []):
                    if "$ref" not in param and (
                        not param.get("name")
                        or param.get("in") not in ("path", "query", "cookie", "header")
                    ):
                        raise OpenAPIParseError("Некорректный параметр")
            # Приводим числовые коды из YAML к строкам до разбора указателей.
            responses = {
                str(k): v for k, v in op["responses"].items() if not str(k).startswith("x-")
            }
            for key, resp in responses.items():
                if (
                    not re.fullmatch(r"default|[1-5](?:[0-9]{2}|XX)", key)
                    or not isinstance(resp, dict)
                    or ("$ref" not in resp and not isinstance(resp.get("description"), str))
                ):
                    raise OpenAPIParseError("Некорректный ответ операции")
            op["responses"] = responses


class RequirementsAgent:
    def __init__(self, advisor: Advisor | None = qwen):
        self.advisor = advisor

    async def analyze(self, file_name: str) -> Requirements:
        path = _resolve_openapi_path(file_name)
        if isinstance(path, str):
            raise OpenAPIParseError(path)
        return await self.analyze_document(load_openapi_document(path))

    async def analyze_document(self, doc: dict) -> Requirements:
        """Построить требования из документа CLI или уже загруженной спецификации."""
        try:
            validate_document(doc)
            contract = extract_contract_facts(doc, include_operations=True)
            facts = {r.id: r for r in map(technical_requirement, contract["facts"])}
            model = Requirements(
                api=contract["api"],
                operations=contract["operations"],
                requirements=list(facts.values()),
                limitations=contract["analysis_limitations"],
                incomplete=bool(contract["unresolved_references"]),
            )
        except OpenAPIParseError:
            raise
        except (AttributeError, TypeError, KeyError, RecursionError, ValueError) as exc:
            raise OpenAPIParseError("Некорректная структура OpenAPI") from exc

        for op in model.operations:
            if op.limitations:
                model.limitations.extend(op.limitations)
                model.incomplete = True
        if any(
            ref["status"] in ("missing_target", "invalid_reference", "unsupported_reference")
            for ref in contract["unresolved_references"]
        ):
            model.limitations.append("Смысловой анализ пропущен из-за некорректных ссылок")
            return model
        if not self.advisor:
            model.limitations.append("Смысловой анализ отключён")
            model.incomplete = True
            return model
        validator = AnalysisValidator(doc, contract)
        payload = {
            "operations": contract["endpoints"],
            "responses": contract["documented_responses"],
            "inputs": [
                f for f in contract["facts"] if f["context"] in ("parameter", "request_body")
            ],
        }
        instructions = SKILL.read_text(encoding="utf-8").split("---", 2)[-1]
        for attempt in range(2):
            try:
                raw = await self.advisor("RequirementsAgent", instructions, payload)
            except Exception:  # noqa: BLE001 - изолируем сбои внешних обработчиков
                model.limitations.append("Смысловой анализ недоступен")
                break
            try:
                findings = validator.validate(raw)
            except ValueError:
                if attempt:
                    model.limitations.append("Модель дважды вернула некорректный анализ")
                else:
                    payload["correction"] = (
                        "Исправь структуру и удали дубли. Используй только перечисленные поля."
                    )
                continue
            model.requirements.extend(r for r in findings if r.id not in facts)
            return model
        model.incomplete = True
        return model


requirements_agent = RequirementsAgent()


async def run_agent_request(prompt: str) -> str:
    """Сохранить поддержку исходного запроса с именем одного файла."""
    names = re.findall(r"[\w./-]+\.(?:ya?ml|json)\b", prompt, re.IGNORECASE)
    if len(names) != 1:
        return "ошибка. укажите один файл OpenAPI"
    try:
        return (await requirements_agent.analyze(names[0])).model_dump_json(indent=2)
    except (OSError, ValueError):
        return "ошибка. проверьте доступность и формат файла OpenAPI"


if __name__ == "__main__":
    print(asyncio.run(run_agent_request("Проанализируй petstore.yaml.")))
