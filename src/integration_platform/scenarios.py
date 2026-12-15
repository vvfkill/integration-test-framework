import re
from typing import Annotated, Literal
from urllib.parse import unquote

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import Field, JsonValue, field_validator, model_validator

from .models import Code, Confidence, Method, Model, Name, Text

VARIABLE = re.compile(r"\$\{([a-zA-Z_]\w*)\}")
Pointer = Annotated[str, Field(pattern=r"^#(?:/(?:[^~]|~[01])*)*$")]


def substitute(value, variables):
    if isinstance(value, dict):
        return {k: substitute(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, variables) for v in value]
    if isinstance(value, str):
        if match := VARIABLE.fullmatch(value):
            return variables[match[1]]
        return VARIABLE.sub(lambda m: str(variables[m[1]]), value)
    return value


def validate_path(path):
    if (
        not path.startswith("/")
        or path.startswith("//")
        or unquote(path) != path
        or any(p in (".", "..") for p in path.split("/"))
        or re.search(r"[\\?#\x00-\x20\x7f]", path)
    ):
        raise ValueError("Разрешён только относительный путь сервиса")
    return path


def reject_references(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k.startswith("$"):
                raise ValueError("Схема должна быть автономной")
            reject_references(v)
    elif isinstance(value, list):
        for v in value:
            reject_references(v)


class Inputs(Model):
    path_params: dict[str, JsonValue] = Field(default_factory=dict)
    query: dict[str, JsonValue] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: JsonValue = None

    @field_validator("headers")
    @classmethod
    def safe_headers(cls, headers):
        for name, value in headers.items():
            if (
                name.lower()
                in {
                    "host",
                    "content-length",
                    "transfer-encoding",
                    "connection",
                    "proxy-authorization",
                    "x-http-method",
                    "x-http-method-override",
                    "x-method-override",
                }
                or not re.fullmatch(r"[a-zA-Z0-9_-]+", name)
                or re.search(r"[\r\n]", value)
            ):
                raise ValueError("Недопустимый заголовок")
        return headers


class HttpStep(Inputs):
    kind: Literal["http"] = "http"
    service: Text
    method: Method
    path: Text
    expected_status: Code | None = None
    fields: dict[Pointer, JsonValue] = Field(default_factory=dict)
    response_schema: dict[str, JsonValue] | None = None
    extract: dict[Name, Pointer] = Field(default_factory=dict)
    requirements: list[str] = Field(default_factory=list)
    confidence: Confidence = Confidence.UNVERIFIED

    @model_validator(mode="after")
    def valid_request(self):
        validate_path(self.path)
        keys = set(re.findall(r"\{([^{}]+)\}", self.path))
        rest = re.sub(r"\{[^{}]+\}", "", self.path)
        if "{" in rest or "}" in rest or keys != self.path_params.keys():
            raise ValueError("Параметры пути не совпадают с шаблоном")
        if self.response_schema is not None:
            reject_references(self.response_schema)
            try:
                Draft202012Validator.check_schema(self.response_schema)
            except SchemaError as exc:
                raise ValueError("Некорректная схема ответа") from exc
        return self


class SQLStep(Model):
    kind: Literal["sql"] = "sql"
    rule: Text


Step = Annotated[HttpStep | SQLStep, Field(discriminator="kind")]


class Scenario(Model):
    id: Text
    name: Text
    description: Text
    requirements: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[Step] = Field(min_length=1)
    data: dict[Name, JsonValue] = Field(default_factory=dict)
    priority: Literal["low", "normal", "high"] = "normal"
    limitations: list[str] = Field(default_factory=list)
    setup: list[Name] = Field(default_factory=list)
    cleanup: list[Name] = Field(default_factory=list)
    enabled: bool = True


class Plan(Model):
    scenarios: list[Scenario]
    limitations: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique(self):
        if len({s.id for s in self.scenarios}) != len(self.scenarios):
            raise ValueError("Повторный идентификатор сценария")
        return self
