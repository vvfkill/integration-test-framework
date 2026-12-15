"""Извлечение схем операций с повторным использованием индекса ссылок и нормализованного документа."""

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ..models import Operation, Parameter
from .openapi_resolver import append_json_pointer as child

ANNOTATIONS = {
    "description",
    "title",
    "example",
    "examples",
    "deprecated",
    "xml",
    "externalDocs",
    "$comment",
}
SUPPORTED = {
    "type",
    "required",
    "enum",
    "const",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "multipleOf",
    "uniqueItems",
    "minProperties",
    "maxProperties",
    "default",
    "format",
    "pattern",
}


class UnsupportedShape(Exception):
    """При автоматическом выполнении потерялось бы ограничение контракта."""


def project_operations(parsed, resolution):
    def follow(node, pointer):
        seen = set()
        while "$ref" in node:
            ref = resolution.references.get(pointer)
            if (
                not ref
                or ref.status != "resolved"
                or pointer in seen
                or not isinstance(ref.target_value, dict)
            ):
                raise UnsupportedShape(f"Недоступная ссылка {pointer}")
            if ref.semantics == "json_schema_siblings_apply" and set(node) - ANNOTATIONS - {"$ref"}:
                raise UnsupportedShape(f"Сочетание $ref с ограничениями {pointer}")
            seen.add(pointer)
            node, pointer = ref.target_value, ref.target_pointer
        return node, pointer

    def shape(node, pointer, active=()):
        node, pointer = follow(node, pointer)
        if pointer in active or len(active) > 32:
            raise UnsupportedShape(f"Рекурсивная схема {pointer}")
        result = {}
        for key, value in node.items():
            if key in ANNOTATIONS or key.startswith("x-"):
                continue
            if key == "properties":
                result[key] = {
                    k: shape(v, child(pointer, key, k), (*active, pointer))
                    for k, v in value.items()
                }
            elif key in ("items", "additionalProperties") and isinstance(value, dict):
                result[key] = shape(value, child(pointer, key), (*active, pointer))
            elif key == "additionalProperties" and isinstance(value, bool):
                result[key] = value
            elif key == "nullable" and parsed["openapi"].startswith("3.0"):
                if value and isinstance(node.get("type"), str):
                    result["type"] = [node["type"], "null"]
            elif key in ("exclusiveMinimum", "exclusiveMaximum") and isinstance(value, bool):
                if value:
                    result[key] = node[key[9:].lower()]
            elif key in SUPPORTED:
                result.setdefault(key, value)
            else:
                raise UnsupportedShape(f"Неподдерживаемая конструкция {child(pointer, key)}")
        return result

    operations = []
    for path, item in parsed["paths"].items():
        for method, op in item["operations"].items():
            current = Operation(
                endpoint=path,
                method=method,
                source_pointer=op["source"],
                summary=op["summary"],
                description=op["description"],
            )
            operations.append(current)

            def schema(node, pointer):
                try:
                    value = shape(node, pointer)
                    Draft202012Validator.check_schema(value)
                    return value
                except SchemaError as exc:
                    raise ValueError(f"Некорректная схема {pointer}") from exc

            def media(obj, pointer):
                content = obj.get("content", {})
                if not content:
                    return None
                if "application/json" not in content:
                    raise UnsupportedShape(f"Требуется JSON в {pointer}")
                return schema(
                    content["application/json"].get("schema", {}),
                    child(pointer, "content", "application/json", "schema"),
                )

            for p in op["parameters"]:
                try:
                    param, ptr = follow(p, p["source"])
                    location = param["in"]
                    data = Parameter(
                        name=param["name"],
                        location=location,
                        required=param.get("required", location == "path"),
                        shape=schema(param.get("schema", {}), child(ptr, "schema")),
                    )
                    current.parameters = [
                        a
                        for a in current.parameters
                        if (a.name, a.location) != (data.name, data.location)
                    ]
                    current.parameters.append(data)
                except UnsupportedShape as exc:
                    current.limitations.append(str(exc))
            if body := op.get("request_body"):
                try:
                    obj, ptr = follow(body, body["source"])
                    current.body_required = obj.get("required", False)
                    current.body = media(obj, ptr)
                    if current.body is None:
                        current.limitations.append("Не задана схема тела запроса")
                except UnsupportedShape as exc:
                    current.limitations.append(str(exc))
            for status, resp in op["responses"].items():
                try:
                    current.responses[status] = media(*follow(resp, resp["source"]))
                except UnsupportedShape as exc:
                    current.responses[status] = None
                    current.limitations.append(str(exc))
    return operations
