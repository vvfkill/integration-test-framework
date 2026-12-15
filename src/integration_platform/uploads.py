"""Приём спецификации в памяти. Имя файла никогда не используется как путь."""

import json
import re
from pathlib import Path

import yaml

from .agents.requirements_agent import validate_document
from .agents.tools.openapi_tools import MAX_FILE_SIZE
from .parsers.openapi_resolver import resolve_json_pointer


class InvalidInput(Exception):
    """Безопасное сообщение об ошибке входных данных."""


def unique(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, (str, int)) or str(key) in result:
            raise ValueError
        result[str(key)] = value
    return result


class Loader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        return unique(self.construct_pairs(node, deep=deep))


def check_structure(doc):
    # Ограничиваем сложность с учётом многократного использования одной схемы.
    budget = 50_000

    def visit(value, depth=0, active=()):
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 64:
            raise ValueError
        if isinstance(value, dict):
            if "$ref" in value:
                ref = value["$ref"]
                if not isinstance(ref, str) or not ref.startswith("#/"):
                    raise ValueError
                found, target = resolve_json_pointer(doc, ref)
                if not found or not isinstance(target, dict):
                    raise ValueError
                if ref not in active:
                    visit(target, depth + 1, (*active, ref))
            for item in value.values():
                visit(item, depth + 1, active)
        elif isinstance(value, list):
            for item in value:
                visit(item, depth + 1, active)

    visit(doc)


def parse_upload(name: str, content: bytes) -> dict:
    if (
        len(content) > MAX_FILE_SIZE
        or not re.fullmatch(r"[\w-][\w .-]{0,135}\.(?:ya?ml|json)", name, re.IGNORECASE)
        or ".." in name
    ):
        raise InvalidInput("Проверьте имя, расширение и размер файла")
    try:
        text = content.decode("utf-8-sig")
        if Path(name).suffix.lower() == ".json":
            doc = json.loads(text, object_pairs_hook=unique)
        else:
            doc = yaml.load(text, Loader=Loader)
        check_structure(doc)
        validate_document(doc)
        if not isinstance(doc["paths"], dict):
            raise TypeError
        return doc
    except (
        yaml.YAMLError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        raise InvalidInput("Некорректная или неподдерживаемая спецификация OpenAPI") from None
