from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

HTTP_METHODS = {
    "get",
    "put",
    "post",
    "delete",
    "options",
    "head",
    "patch",
    "trace",
}


class OpenAPIParseError(ValueError):
    """Ошибка чтения или разбора документа OpenAPI 3.x."""


def load_openapi_document(file_path: str | Path) -> dict[str, Any]:
    """Прочитать YAML- или JSON-файл и вернуть его содержимое в виде словаря Python."""
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Файл OpenAPI не существует: {path}")
    if not path.is_file():
        raise OpenAPIParseError(f"Указанный путь не является файлом: {path}")

    suffix = path.suffix.lower()
    if suffix not in {".yaml", ".yml", ".json"}:
        raise OpenAPIParseError(
            f"Неподдерживаемое расширение файла '{suffix}'. Используйте .yaml, .yml или .json."
        )

    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise OpenAPIParseError(f"Файл не содержит корректный текст в кодировке UTF-8: {path}") from exc

    try:
        if suffix == ".json":
            document = json.loads(text)
        else:
            document = yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise OpenAPIParseError(f"Не удалось разобрать файл {path}: {exc}") from exc

    if not isinstance(document, dict):
        raise OpenAPIParseError("Корневой элемент документа должен быть объектом YAML/JSON.")

    return document


def _mapping(value: Any) -> Mapping[str, Any]:
    """Вернуть отображение либо пустой словарь, если необязательный раздел некорректен."""
    return value if isinstance(value, Mapping) else {}


def _list(value: Any) -> list[Any]:
    """Вернуть список либо пустой список, если необязательный раздел некорректен."""
    return value if isinstance(value, list) else []


def _pointer(*parts: object) -> str:
    """Сформировать путь JSON Pointer к элементу исходного документа."""
    escaped = [str(part).replace("~", "~0").replace("/", "~1") for part in parts]
    return "#" + ("/" + "/".join(escaped) if escaped else "")


def _child_pointer(base: str, *parts: object) -> str:
    """Добавить сегменты пути к уже сформированному JSON Pointer."""
    escaped = [str(part).replace("~", "~0").replace("/", "~1") for part in parts]
    return base + ("/" + "/".join(escaped) if escaped else "")


def _copy_optional(source: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    """Скопировать только те ключи, которые действительно присутствуют в источнике."""
    return {key: deepcopy(source[key]) for key in keys if key in source}


def _parse_content(content: Any, source: str) -> dict[str, Any]:
    """Извлечь типы содержимого и сохранить схемы и примеры без изменений."""
    result: dict[str, Any] = {}

    for media_type, media_value in _mapping(content).items():
        media = _mapping(media_value)
        media_source = _child_pointer(source, media_type)
        item: dict[str, Any] = {"source": media_source}

        for key in ("schema", "example", "examples", "encoding"):
            if key in media:
                item[key] = deepcopy(media[key])
                if key == "schema":
                    item["schema_source"] = _child_pointer(source, media_type, "schema")

        result[str(media_type)] = item

    return result


def _parse_parameter(parameter: Any, source: str) -> dict[str, Any]:
    """Извлечь объект Parameter; неразрешённые значения $ref сохранить без изменений."""
    raw = _mapping(parameter)

    if "$ref" in raw:
        return {"$ref": raw["$ref"], "source": source}

    result = _copy_optional(
        raw,
        "name",
        "in",
        "description",
        "required",
        "deprecated",
        "allowEmptyValue",
        "style",
        "explode",
        "allowReserved",
        "example",
        "examples",
    )
    result["source"] = source

    if "schema" in raw:
        result["schema"] = deepcopy(raw["schema"])
        result["schema_source"] = _child_pointer(source, "schema")
    if "content" in raw:
        result["content"] = _parse_content(
            raw["content"], _child_pointer(source, "content")
        )

    return result


def _parse_parameters(parameters: Any, source: str) -> list[dict[str, Any]]:
    return [
        _parse_parameter(parameter, _child_pointer(source, index))
        for index, parameter in enumerate(_list(parameters))
    ]


def _merge_parameters(
    path_parameters: list[dict[str, Any]],
    operation_parameters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Применить правило OpenAPI: параметры операции переопределяют одноимённые параметры пути."""
    merged: list[dict[str, Any]] = []
    positions: dict[tuple[Any, Any], int] = {}

    for parameter in path_parameters:
        name = parameter.get("name")
        location = parameter.get("in")
        if name is not None and location is not None:
            positions[(name, location)] = len(merged)
        merged.append(parameter)

    for parameter in operation_parameters:
        name = parameter.get("name")
        location = parameter.get("in")
        key = (name, location)

        if name is not None and location is not None and key in positions:
            merged[positions[key]] = parameter
        else:
            if name is not None and location is not None:
                positions[key] = len(merged)
            merged.append(parameter)

    return merged


def _parse_request_body(request_body: Any, source: str) -> dict[str, Any] | None:
    if not isinstance(request_body, Mapping):
        return None

    if "$ref" in request_body:
        return {"$ref": request_body["$ref"], "source": source}

    result = _copy_optional(request_body, "description", "required")
    result["source"] = source
    result["content"] = _parse_content(
        request_body.get("content"), _child_pointer(source, "content")
    )
    return result


def _parse_response(response: Any, source: str) -> dict[str, Any]:
    raw = _mapping(response)

    if "$ref" in raw:
        return {"$ref": raw["$ref"], "source": source}

    result = _copy_optional(raw, "description", "links")
    result["source"] = source

    headers: dict[str, Any] = {}
    for header_name, header_value in _mapping(raw.get("headers")).items():
        header = _mapping(header_value)
        if "$ref" in header:
            headers[str(header_name)] = {
                "$ref": header["$ref"],
                "source": _child_pointer(source, "headers", header_name),
            }
        else:
            headers[str(header_name)] = {
                **_copy_optional(
                    header, "description", "required", "deprecated", "style", "explode"
                ),
                **({"schema": deepcopy(header["schema"])} if "schema" in header else {}),
                "source": _child_pointer(source, "headers", header_name),
            }
    result["headers"] = headers
    result["content"] = _parse_content(
        raw.get("content"), _child_pointer(source, "content")
    )
    return result


def _parse_responses(responses: Any, source: str) -> dict[str, Any]:
    return {
        str(status_code): _parse_response(response, _child_pointer(source, status_code))
        for status_code, response in _mapping(responses).items()
    }


def _parse_operation(
    method: str,
    operation: Any,
    path_parameters: list[dict[str, Any]],
    source: str,
) -> dict[str, Any]:
    raw = _mapping(operation)

    operation_parameter_source = _child_pointer(source, "parameters")
    operation_parameters = _parse_parameters(
        raw.get("parameters"), operation_parameter_source
    )

    result: dict[str, Any] = {
        "method": method.upper(),
        "source": source,
        "summary": raw.get("summary"),
        "description": raw.get("description"),
        "operation_id": raw.get("operationId"),
        "tags": deepcopy(_list(raw.get("tags"))),
        "deprecated": raw.get("deprecated", False),
        "path_parameters": path_parameters,
        "operation_parameters": operation_parameters,
        "parameters": _merge_parameters(path_parameters, operation_parameters),
        "responses": _parse_responses(
            raw.get("responses"), _child_pointer(source, "responses")
        ),
    }

    if "requestBody" in raw:
        result["request_body"] = _parse_request_body(
            raw["requestBody"], _child_pointer(source, "requestBody")
        )
    else:
        result["request_body"] = None

    for source_key, target_key in (
        ("security", "security"),
        ("servers", "servers"),
        ("callbacks", "callbacks"),
        ("externalDocs", "external_docs"),
    ):
        if source_key in raw:
            result[target_key] = deepcopy(raw[source_key])

    return result


def parse_openapi_document(
    document: Mapping[str, Any],
    *,
    resolved_paths: Mapping[str, tuple[Mapping[str, Any], str]] | None = None,
) -> dict[str, Any]:
    """Преобразовать документ OpenAPI 3.x в структурированный словарь с предсказуемой формой.

    Функция не разрешает значения $ref. Ссылки сохраняются в результате вместе
    с путями JSON Pointer к их расположению в исходном документе. Благодаря этому
    отдельный механизм разрешения ссылок сможет обработать их позднее, не теряя
    исходную информацию контракта.
    """
    if not isinstance(document, Mapping):
        raise OpenAPIParseError("Документ OpenAPI должен быть объектом, представленным отображением (словарём).")

    openapi_version = document.get("openapi")
    if not isinstance(openapi_version, str) or not openapi_version.startswith("3."):
        raise OpenAPIParseError(
            "Поддерживаются только документы OpenAPI 3.x; ожидается версия, например 3.0.3 или 3.1.0."
        )

    info = _mapping(document.get("info"))
    if not info:
        raise OpenAPIParseError("Обязательный объект верхнего уровня 'info' отсутствует или имеет неверный формат.")

    paths = document.get("paths")
    if not isinstance(paths, Mapping):
        raise OpenAPIParseError("Обязательный объект верхнего уровня 'paths' отсутствует или имеет неверный формат.")

    components = _mapping(document.get("components"))
    parsed_paths: dict[str, Any] = {}

    for path, path_item_value in paths.items():
        path_item = _mapping(path_item_value)
        path_source = _pointer("paths", path)
        if resolved_paths and path in resolved_paths:
            path_item, path_source = resolved_paths[path]
        path_parameters = _parse_parameters(
            path_item.get("parameters"), _child_pointer(path_source, "parameters")
        )

        operations: dict[str, Any] = {}
        for method, operation in path_item.items():
            method_lower = str(method).lower()
            if method_lower not in HTTP_METHODS:
                continue

            operation_source = _child_pointer(path_source, method)
            operations[method_lower.upper()] = _parse_operation(
                method_lower,
                operation,
                path_parameters,
                operation_source,
            )

        parsed_path: dict[str, Any] = {
            "source": path_source,
            "operations": operations,
            "path_parameters": path_parameters,
        }
        for key in ("summary", "description", "servers"):
            if key in path_item:
                parsed_path[key] = deepcopy(path_item[key])
        if "$ref" in path_item:
            parsed_path["$ref"] = path_item["$ref"]

        parsed_paths[str(path)] = parsed_path

    # Сохраняем все разделы Components Object в исходном виде. OpenAPI допускает
    # дополнительные переиспользуемые объекты, поэтому выбор только известных
    # ключей мог бы привести к потере информации для последующего анализа.
    parsed_components = deepcopy(dict(components))

    result: dict[str, Any] = {
        "openapi": openapi_version,
        "info": {
            "title": info.get("title"),
            "version": info.get("version"),
            "description": info.get("description"),
            **_copy_optional(info, "termsOfService", "contact", "license"),
        },
        "servers": deepcopy(_list(document.get("servers"))),
        "tags": deepcopy(_list(document.get("tags"))),
        "security": deepcopy(_list(document.get("security"))),
        "paths": parsed_paths,
        "components": parsed_components,
    }

    if "externalDocs" in document:
        result["external_docs"] = deepcopy(document["externalDocs"])

    return result


def parse_openapi_file(file_path: str | Path) -> dict[str, Any]:
    """Загрузить YAML- или JSON-файл и разобрать его структуру OpenAPI."""
    document = load_openapi_document(file_path)
    return parse_openapi_document(document)
