"""Common serializable contracts. No framework or transport objects cross this boundary."""

import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Name = Annotated[str, Field(pattern=r"^[a-zA-Z_][a-zA-Z_0-9]*$")]
Method = Literal["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE", "TRACE"]
Code = Annotated[int, Field(strict=True, ge=100, le=599)]


def stable_id(prefix, *parts):
    payload = json.dumps(parts, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return prefix + "-" + hashlib.sha256(payload.encode()).hexdigest()[:16]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)

    def save(self, path: str | Path):
        path = Path(path)
        if path.suffix in (".yaml", ".yml"):
            content = yaml.safe_dump(
                self.model_dump(mode="json"), allow_unicode=True, sort_keys=False
            )
        elif path.suffix == ".json":
            content = self.model_dump_json(indent=2)
        else:
            raise ValueError("Требуется JSON или YAML")
        path.write_text(content, encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> Self:
        path = Path(path)
        content = path.read_text(encoding="utf-8")
        if path.suffix in (".yaml", ".yml"):
            return cls.model_validate(yaml.safe_load(content))
        return cls.model_validate_json(content)


class Confidence(StrEnum):
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    CONTRADICTED = "CONTRADICTED"


class Assertion(Model):
    context: Text
    property: Text
    constraint: Text
    value: JsonValue


class Finding(Model):
    kind: Literal["technical", "business", "ambiguity", "assumption", "question"]
    description: Text
    endpoint: Text
    method: Method
    source_pointer: Text
    assertion: Assertion | None = None

    @model_validator(mode="after")
    def classification(self):
        if (self.kind == "technical") != (self.assertion is not None):
            raise ValueError(
                "Только техническое утверждение требует структурированного ограничения"
            )
        return self


class SemanticAnalysis(Model):
    findings: list[Finding] = Field(max_length=100)


class Requirement(Finding):
    id: Text
    status: Confidence
    limitations: list[str] = Field(default_factory=list)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class Parameter(Model):
    name: Text
    location: Text
    required: bool
    shape: dict[str, JsonValue]


class Operation(Model):
    endpoint: Text
    method: Method
    source_pointer: Text
    summary: str | None
    description: str | None
    parameters: list[Parameter] = Field(default_factory=list)
    body_required: bool = False
    body: dict[str, JsonValue] | None = None
    responses: dict[str, dict[str, JsonValue] | None] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)

    @property
    def key(self):
        return f"{self.method} {self.endpoint}"


class Requirements(Model):
    api: dict[str, JsonValue]
    operations: list[Operation]
    requirements: list[Requirement]
    limitations: list[str]
    incomplete: bool = False

    @property
    def verified(self):
        return [
            r
            for r in self.requirements
            if r.status == Confidence.VERIFIED and r.kind in ("technical", "business")
        ]


class Status(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"


class Category(StrEnum):
    API = "API_CONTRACT"
    DATA = "DATA_INTEGRITY"
    SERVICE = "INTER_SERVICE"
    CONFIG = "CONFIGURATION"
    INFRA = "INFRASTRUCTURE"
    SCENARIO = "SCENARIO"
    UNKNOWN = "INSUFFICIENT_DATA"


class StepResult(Model):
    step: int
    operation: str
    status: Status
    category: Category | None = None
    message: str = ""
    expected: JsonValue = None
    actual: JsonValue = None
    duration_ms: float = 0
    requirements: list[str] = Field(default_factory=list)


class ScenarioResult(Model):
    id: Text
    name: Text
    status: Status
    steps: list[StepResult]
    duration_ms: float
    limitations: list[str] = Field(default_factory=list)
