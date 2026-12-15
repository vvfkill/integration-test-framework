from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, JsonValue, field_validator, model_validator

from .models import Code, Model, Name, Text
from .scenarios import Inputs, Scenario


class Database(Model):
    dsn_env: Name
    reader: Name


class Rule(Model):
    database: Text
    namespace: Name
    table: Name
    filters: dict[Name, JsonValue]
    check: Literal["exists", "absent", "count", "fields", "unique", "snapshot"]
    expected: dict[Name, JsonValue] = Field(default_factory=dict)
    count: int | None = Field(default=None, ge=0, strict=True)
    capture: dict[Name, Name] = Field(default_factory=dict)
    unique_by: list[Name] = Field(default_factory=list)
    timeout: float = Field(default=0, ge=0, le=120)
    interval: float = Field(default=0.25, ge=0.01, le=30)

    @model_validator(mode="after")
    def complete(self):
        required = {
            "fields": self.expected,
            "count": self.count is not None,
            "snapshot": self.capture,
            "unique": self.unique_by,
        }
        if not required.get(self.check, True):
            raise ValueError("Недостаточно данных в правиле")
        if (
            self.expected
            and self.check != "fields"
            or self.capture
            and self.check not in ("snapshot", "fields")
            or self.unique_by
            and self.check != "unique"
            or self.count is not None
            and self.check != "count"
        ):
            raise ValueError("Несовместимые настройки проверки")
        return self


class Binding(Model):
    service: Text | None = None
    inputs: Inputs = Field(default_factory=Inputs)
    expected: dict[str, Code] = Field(default_factory=dict)
    response_inputs: dict[str, Inputs] = Field(default_factory=dict)
    extract: dict[Name, str] = Field(default_factory=dict)
    before: list[Text] = Field(default_factory=list)
    after: list[Text] = Field(default_factory=list)
    data: dict[Name, JsonValue] = Field(default_factory=dict)


class Settings(Model):
    system: Text
    environment: Text
    services: dict[Text, Text]
    primary: Text
    timeout: float = Field(default=10, gt=0, le=120)
    databases: dict[Text, Database] = Field(default_factory=dict)
    rules: dict[Text, Rule] = Field(default_factory=dict)
    operations: dict[Text, Binding] = Field(default_factory=dict)
    processes: list[Scenario] = Field(default_factory=list)
    business_context: str = ""

    @field_validator("services")
    @classmethod
    def base_urls(cls, services):
        for url in services.values():
            parts = urlsplit(url)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.username is not None
                or parts.query
                or parts.fragment
                or "\\" in url
                or any(c.isspace() for c in url)
            ):
                raise ValueError("Требуется базовый HTTP(S) URL без учётных данных")
            _ = parts.port
        return services

    @model_validator(mode="after")
    def check_primary(self):
        if self.primary not in self.services:
            raise ValueError("Основной сервис не настроен")
        return self
