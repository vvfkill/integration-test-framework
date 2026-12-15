import json

from ..models import (
    Assertion,
    Confidence,
    Finding,
    Requirement,
    SemanticAnalysis,
    stable_id,
)
from ..parsers.openapi_resolver import resolve_json_pointer


def requirement(item: Finding, status: Confidence, reason="", **metadata):
    identity = item.model_dump()
    if item.assertion:
        identity.pop("description")
    return Requirement(
        **item.model_dump(),
        id=stable_id("req", identity, metadata),
        status=status,
        limitations=[reason] if reason else [],
        metadata=metadata,
    )


def technical_requirement(fact: dict) -> Requirement:
    assertion = Assertion(**{k: fact[k] for k in Assertion.model_fields})
    finding = Finding(
        kind="technical",
        **{k: fact[k] for k in ("endpoint", "method", "source_pointer")},
        description=f"{assertion.context} {assertion.property} · {assertion.constraint} = {assertion.value}",
        assertion=assertion,
    )
    return requirement(finding, Confidence.VERIFIED, **fact.get("metadata", {}))


class AnalysisValidator:
    def __init__(self, document, contract):
        self.document = document
        self.facts = contract["facts"]
        self.operations = {(op["endpoint"], op["method"]): op for op in contract["endpoints"]}

    def validate(self, response: str) -> list[Requirement]:
        items = SemanticAnalysis.model_validate_json(response, strict=True).findings
        result = {}
        seen = set()
        for item in items:
            key = (item.endpoint, item.method)
            claim = item.assertion
            identity = (
                *key,
                claim.model_dump_json() if claim else " ".join(item.description.casefold().split()),
            )
            if identity in seen:
                raise ValueError("Дублирующийся вывод")
            seen.add(identity)
            found, source = resolve_json_pointer(self.document, item.source_pointer)
            op = self.operations.get(key)
            facts = [f for f in self.facts if (f["endpoint"], f["method"]) == key]
            pointers = {f["source_pointer"] for f in facts}
            if op:
                pointers.update([op["summary_source_pointer"], op["description_source_pointer"]])
            if not found or not op:
                checked = requirement(
                    item, Confidence.CONTRADICTED, "Источник или операция отсутствует"
                )
            elif claim:
                matches = [
                    f
                    for f in facts
                    if f["property"] == claim.property and f["context"] == claim.context
                ]
                exact = [
                    f
                    for f in matches
                    if f["constraint"] == claim.constraint
                    and f["source_pointer"] == item.source_pointer
                ]
                # Only the canonical fact can be verified, never its free-form paraphrase.
                confirmed = next(
                    (
                        f
                        for f in exact
                        if json.dumps(f["value"], sort_keys=True)
                        == json.dumps(claim.value, sort_keys=True)
                    ),
                    None,
                )
                if confirmed:
                    checked = technical_requirement(confirmed)
                elif exact or not matches:
                    checked = requirement(
                        item,
                        Confidence.CONTRADICTED,
                        "Нет такого объекта или значение противоречит контракту",
                    )
                else:
                    checked = requirement(
                        item,
                        Confidence.UNVERIFIED,
                        "Нет соответствующего факта из указанного источника",
                    )
            elif item.source_pointer not in pointers:
                checked = requirement(
                    item, Confidence.UNVERIFIED, "Источник не подтверждает связь с операцией"
                )
            elif (
                item.kind == "business"
                and item.source_pointer.endswith("/description")
                and source == item.description
            ):
                checked = requirement(
                    item,
                    Confidence.VERIFIED,
                    "Подтверждена только дословная формулировка документа",
                )
            else:
                checked = requirement(
                    item, Confidence.UNVERIFIED, "Требуется смысловая проверка человеком"
                )
            result[checked.id] = checked
        return list(result.values())
