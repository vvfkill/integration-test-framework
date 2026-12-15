from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from integration_platform.parsers.openapi_parser import (
    HTTP_METHODS,
    parse_openapi_document,
)
from integration_platform.parsers.openapi_resolver import (
    ReferenceResolution,
    ReferenceResolutionResult,
    append_json_pointer,
    resolve_json_pointer,
    resolve_openapi_references,
)

SCHEMA_FACT_KEYS = (
    "type",
    "format",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "enum",
    "pattern",
    "default",
)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _add_fact(
    facts: list[dict[str, Any]],
    endpoint: str,
    method: str,
    context: str,
    property_name: str,
    constraint: str,
    value: Any,
    source_pointer: str,
    **metadata: Any,
) -> None:
    fact = {
        "endpoint": endpoint,
        "method": method,
        "context": context,
        "property": property_name,
        "constraint": constraint,
        "value": deepcopy(value),
        "source_pointer": source_pointer,
    }
    if metadata:
        fact["metadata"] = deepcopy(metadata)
    facts.append(fact)


def _resolve_reference_value(
    value: Any,
    source_pointer: str,
    resolution: ReferenceResolutionResult,
) -> tuple[Any, str, ReferenceResolution | None]:
    if not isinstance(value, Mapping) or "$ref" not in value:
        return value, source_pointer, None

    reference = resolution.references.get(source_pointer)
    if reference is None or reference.status != "resolved":
        return None, source_pointer, reference
    return reference.target_value, reference.target_pointer or source_pointer, reference


def _join_property(parent: str, child: Any) -> str:
    child_name = str(child)
    if child_name in {"[]", "*"}:
        return f"{parent}{child_name}" if parent else child_name
    return child_name if not parent else f"{parent}.{child_name}"


def _schema_nullability(
    schema: Mapping[str, Any],
    source_pointer: str,
    version: str,
    endpoint: str,
    method: str,
    context: str,
    property_name: str,
    facts: list[dict[str, Any]],
) -> None:
    if version.startswith("3.0"):
        if "nullable" in schema:
            value = schema["nullable"]
            pointer = append_json_pointer(source_pointer, "nullable")
            null_allowed = value is True and "type" in schema
            _add_fact(
                facts,
                endpoint,
                method,
                context,
                property_name,
                "nullable",
                value,
                pointer,
                null_allowed=null_allowed,
                nullable_effective="type" in schema,
                openapi_version="3.0",
            )
        return

    if not version.startswith("3.1"):
        return

    schema_type = schema.get("type")
    if (isinstance(schema_type, str) and schema_type != "null") or (
        isinstance(schema_type, list) and "null" not in schema_type
    ):
        return
    if schema_type == "null":
        _add_fact(
            facts,
            endpoint,
            method,
            context,
            property_name,
            "null_allowed",
            True,
            append_json_pointer(source_pointer, "type"),
            openapi_version="3.1",
        )
    if isinstance(schema_type, list):
        for index, item in enumerate(schema_type):
            if item == "null":
                _add_fact(
                    facts,
                    endpoint,
                    method,
                    context,
                    property_name,
                    "null_allowed",
                    True,
                    append_json_pointer(source_pointer, "type", index),
                    openapi_version="3.1",
                )

    enum_values = schema.get("enum")
    if isinstance(enum_values, list):
        for index, item in enumerate(enum_values):
            if item is None:
                _add_fact(
                    facts,
                    endpoint,
                    method,
                    context,
                    property_name,
                    "null_allowed",
                    True,
                    append_json_pointer(source_pointer, "enum", index),
                    openapi_version="3.1",
                )

    if "const" in schema and schema["const"] is None:
        _add_fact(
            facts,
            endpoint,
            method,
            context,
            property_name,
            "null_allowed",
            True,
            append_json_pointer(source_pointer, "const"),
            openapi_version="3.1",
        )

    for keyword in ("anyOf", "oneOf"):
        choices = schema.get(keyword)
        if not isinstance(choices, list):
            continue
        for index, choice in enumerate(choices):
            if _mapping(choice).get("type") == "null":
                _add_fact(
                    facts,
                    endpoint,
                    method,
                    context,
                    property_name,
                    "null_allowed",
                    True,
                    append_json_pointer(source_pointer, keyword, index, "type"),
                    openapi_version="3.1",
                )


def _extract_schema_facts(
    schema_value: Any,
    source_pointer: str,
    *,
    endpoint: str,
    method: str,
    context: str,
    property_name: str,
    version: str,
    resolution: ReferenceResolutionResult,
    facts: list[dict[str, Any]],
    limitations: list[str],
    active_targets: tuple[str, ...] = (),
) -> None:
    if not isinstance(schema_value, Mapping):
        return

    if "$ref" in schema_value:
        target, target_pointer, reference = _resolve_reference_value(
            schema_value, source_pointer, resolution
        )
        if reference is None or reference.status != "resolved":
            if reference is not None and reference.message:
                limitations.append(
                    f"Схема {source_pointer}: {reference.message}"
                )
            return
        if target_pointer in active_targets:
            limitations.append(f"Циклическая схема {source_pointer} не раскрыта.")
            return

        _extract_schema_facts(
            target,
            target_pointer,
            endpoint=endpoint,
            method=method,
            context=context,
            property_name=property_name,
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
            active_targets=active_targets + (target_pointer,),
        )

        if reference.semantics == "json_schema_siblings_apply":
            siblings = {key: value for key, value in schema_value.items() if key != "$ref"}
            if siblings:
                _extract_schema_facts(
                    siblings,
                    source_pointer,
                    endpoint=endpoint,
                    method=method,
                    context=context,
                    property_name=property_name,
                    version=version,
                    resolution=resolution,
                    facts=facts,
                    limitations=limitations,
                    active_targets=active_targets,
                )
        elif reference.sibling_fields:
            limitations.append(
                f"Поля {', '.join(reference.sibling_fields)} рядом с $ref в {source_pointer} "
                "сохранены отдельно и не объединялись с целевым объектом."
            )
        return

    schema = _mapping(schema_value)
    for key in SCHEMA_FACT_KEYS:
        if key not in schema:
            continue
        pointer = append_json_pointer(source_pointer, key)
        metadata: dict[str, Any] = {}
        if key == "default":
            metadata["not_a_server_behavior_guarantee"] = True
        if key in {"exclusiveMinimum", "exclusiveMaximum"}:
            metadata["openapi_version"] = version
            if version.startswith("3.0"):
                boundary_key = "minimum" if key == "exclusiveMinimum" else "maximum"
                metadata["boundary"] = schema.get(boundary_key)
                metadata["representation"] = "boolean_with_minimum_or_maximum"
            elif version.startswith("3.1"):
                metadata["representation"] = "numeric_exclusive_boundary"

        _add_fact(
            facts,
            endpoint,
            method,
            context,
            property_name,
            key,
            schema[key],
            pointer,
            **metadata,
        )

    _schema_nullability(
        schema,
        source_pointer,
        version,
        endpoint,
        method,
        context,
        property_name,
        facts,
    )

    declared_properties = _mapping(schema.get("properties"))
    required_names = schema.get("required")
    if not isinstance(required_names, list):
        required_names = []

    for name, property_schema in declared_properties.items():
        child_property = _join_property(property_name, name)
        property_pointer = append_json_pointer(source_pointer, "properties", name)
        is_required = name in required_names
        if is_required:
            required_index = required_names.index(name)
            required_pointer = append_json_pointer(source_pointer, "required", required_index)
            required_metadata = {"origin": "declared_required_list"}
        else:
            required_pointer = property_pointer
            required_metadata = {"origin": "not_listed_in_required"}

        _add_fact(
            facts,
            endpoint,
            method,
            context,
            child_property,
            "required",
            is_required,
            required_pointer,
            **required_metadata,
        )
        _extract_schema_facts(
            property_schema,
            property_pointer,
            endpoint=endpoint,
            method=method,
            context=context,
            property_name=child_property,
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
            active_targets=active_targets,
        )

    items = schema.get("items")
    if isinstance(items, Mapping):
        _extract_schema_facts(
            items,
            append_json_pointer(source_pointer, "items"),
            endpoint=endpoint,
            method=method,
            context=context,
            property_name=_join_property(property_name, "[]"),
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
            active_targets=active_targets,
        )

    additional_properties = schema.get("additionalProperties")
    if isinstance(additional_properties, Mapping):
        _extract_schema_facts(
            additional_properties,
            append_json_pointer(source_pointer, "additionalProperties"),
            endpoint=endpoint,
            method=method,
            context=context,
            property_name=_join_property(property_name, "*"),
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
            active_targets=active_targets,
        )

    for keyword in ("allOf", "oneOf", "anyOf"):
        choices = schema.get(keyword)
        if not isinstance(choices, list):
            continue
        for index, choice in enumerate(choices):
            _extract_schema_facts(
                choice,
                append_json_pointer(source_pointer, keyword, index),
                endpoint=endpoint,
                method=method,
                context=context,
                property_name=property_name,
                version=version,
                resolution=resolution,
                facts=facts,
                limitations=limitations,
                active_targets=active_targets,
            )


def _resolve_object(
    value: Any,
    source_pointer: str,
    resolution: ReferenceResolutionResult,
) -> tuple[Mapping[str, Any], str, ReferenceResolution | None]:
    target, target_pointer, reference = _resolve_reference_value(
        value, source_pointer, resolution
    )
    # Parameter, RequestBody and Response components may themselves be references.
    seen = {source_pointer}
    while isinstance(target, Mapping) and "$ref" in target:
        if target_pointer in seen:
            return {}, source_pointer, resolution.references.get(target_pointer)
        seen.add(target_pointer)
        target, target_pointer, reference = _resolve_reference_value(target, target_pointer, resolution)
    if reference is not None and reference.status != "resolved":
        return {}, source_pointer, reference
    return _mapping(target), target_pointer, reference


def _resolved_object_field(
    resolved_value: Mapping[str, Any],
    target_pointer: str,
    reference: ReferenceResolution | None,
    resolution: ReferenceResolutionResult,
    field_name: str,
) -> tuple[bool, Any, str]:
    if (
        reference is not None
        and reference.semantics == "openapi_3_1_reference_object_summary_description"
    ):
        found, source_value = resolve_json_pointer(
            resolution.document, reference.source_pointer
        )
        if found and isinstance(source_value, Mapping) and field_name in source_value:
            return (
                True,
                source_value[field_name],
                append_json_pointer(reference.source_pointer, field_name),
            )

    if field_name in resolved_value:
        return (
            True,
            resolved_value[field_name],
            append_json_pointer(target_pointer, field_name),
        )
    return False, None, reference.source_pointer if reference else target_pointer


def _extract_parameter_facts(
    parameter_value: Any,
    source_pointer: str,
    *,
    endpoint: str,
    method: str,
    version: str,
    resolution: ReferenceResolutionResult,
    facts: list[dict[str, Any]],
    limitations: list[str],
) -> None:
    parameter, parameter_pointer, reference = _resolve_object(
        parameter_value, source_pointer, resolution
    )
    if reference is not None and reference.status != "resolved":
        if reference.message:
            limitations.append(f"Параметр {source_pointer}: {reference.message}")
        return
    if not parameter:
        return

    name = str(parameter.get("name", "<без имени>"))
    location = parameter.get("in")
    for field_name in ("name", "in", "description", "deprecated", "allowEmptyValue"):
        found, field_value, field_pointer = _resolved_object_field(
            parameter,
            parameter_pointer,
            reference,
            resolution,
            field_name,
        )
        if found:
            _add_fact(
                facts,
                endpoint,
                method,
                "parameter",
                name,
                field_name,
                field_value,
                field_pointer,
            )

    if "required" in parameter:
        required = parameter["required"]
        required_pointer = append_json_pointer(parameter_pointer, "required")
        required_origin = "declared"
    else:
        required = location == "path"
        required_pointer = parameter_pointer
        required_origin = "openapi_path_parameter_rule" if required else "openapi_default_false"

    _add_fact(
        facts,
        endpoint,
        method,
        "parameter",
        name,
        "required",
        required,
        required_pointer,
        origin=required_origin,
    )

    if "schema" in parameter:
        schema_pointer = append_json_pointer(parameter_pointer, "schema")
        _extract_schema_facts(
            parameter["schema"],
            schema_pointer,
            endpoint=endpoint,
            method=method,
            context="parameter",
            property_name=name,
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
        )

    if "content" in parameter:
        _extract_content_schemas(
            parameter["content"],
            append_json_pointer(parameter_pointer, "content"),
            endpoint=endpoint,
            method=method,
            context="parameter",
            root_property=name,
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
        )


def _extract_content_schemas(
    content: Any,
    content_pointer: str,
    *,
    endpoint: str,
    method: str,
    context: str,
    root_property: str,
    version: str,
    resolution: ReferenceResolutionResult,
    facts: list[dict[str, Any]],
    limitations: list[str],
) -> list[dict[str, Any]]:
    schemas: list[dict[str, Any]] = []
    for media_type, media_value in _mapping(content).items():
        media = _mapping(media_value)
        if "schema" not in media:
            continue
        schema_pointer = str(
            media.get("schema_source")
            or append_json_pointer(content_pointer, media_type, "schema")
        )
        schemas.append({"media_type": str(media_type), "source_pointer": schema_pointer})
        _extract_schema_facts(
            media["schema"],
            schema_pointer,
            endpoint=endpoint,
            method=method,
            context=context,
            property_name=root_property,
            version=version,
            resolution=resolution,
            facts=facts,
            limitations=limitations,
        )
    return schemas


def _extract_request_body_facts(
    body_value: Any,
    source_pointer: str,
    *,
    endpoint: str,
    method: str,
    version: str,
    resolution: ReferenceResolutionResult,
    facts: list[dict[str, Any]],
    limitations: list[str],
) -> dict[str, Any] | None:
    if body_value is None:
        return None

    body, body_pointer, reference = _resolve_object(body_value, source_pointer, resolution)
    if reference is not None and reference.status != "resolved":
        if reference.message:
            limitations.append(f"Тело запроса {source_pointer}: {reference.message}")
        return {"source_pointer": source_pointer, "unresolved_reference": reference.to_dict()}
    if not body:
        return None

    required = body.get("required", False)
    required_pointer = (
        append_json_pointer(body_pointer, "required")
        if "required" in body
        else body_pointer
    )
    _add_fact(
        facts,
        endpoint,
        method,
        "request_body",
        "$body",
        "required",
        required,
        required_pointer,
        origin="declared" if "required" in body else "openapi_default_false",
    )
    description_found, description, description_pointer = _resolved_object_field(
        body,
        body_pointer,
        reference,
        resolution,
        "description",
    )
    if description_found:
        _add_fact(
            facts,
            endpoint,
            method,
            "request_body",
            "$body",
            "description",
            description,
            description_pointer,
        )

    content_pointer = append_json_pointer(body_pointer, "content")
    schemas = _extract_content_schemas(
        body.get("content"),
        content_pointer,
        endpoint=endpoint,
        method=method,
        context="request_body",
        root_property="$body",
        version=version,
        resolution=resolution,
        facts=facts,
        limitations=limitations,
    )
    return {
        "source_pointer": source_pointer,
        "resolved_component_pointer": body_pointer if reference is not None else None,
        "required": required,
        "schemas": schemas,
    }


def extract_contract_facts(
    document: Mapping[str, Any], *, max_reference_depth: int = 32, include_operations: bool = False
) -> dict[str, Any]:
    """Извлечь подтверждённые факты контракта из исходного словаря OpenAPI.

    Функция использует существующий нормализатор OpenAPI, а ссылки и значения
    ограничений трассирует по исходному документу. Вернувшаяся структура состоит
    по умолчанию содержит только JSON-типы. Флаг include_operations добавляет
    типизированные операции для планировщика и коды ответов в метаданные фактов.
    """

    resolution = resolve_openapi_references(document, max_depth=max_reference_depth)
    resolved_paths = {}
    for path, item in _mapping(document.get("paths")).items():
        if "$ref" in _mapping(item):
            pointer = append_json_pointer("#/paths", path)
            target, source, _ = _resolve_object(item, pointer, resolution)
            if target:
                resolved_paths[path] = (target, source)
    parsed = parse_openapi_document(document, resolved_paths=resolved_paths)
    version = str(parsed.get("openapi", ""))
    facts: list[dict[str, Any]] = []
    endpoints: list[dict[str, Any]] = []
    request_bodies: list[dict[str, Any]] = []
    responses: list[dict[str, Any]] = []
    limitations = list(resolution.limitations)
    for reference in resolution.references.values():
        if reference.sibling_fields and reference.semantics in {
            "openapi_3_0_schema_reference_siblings_not_merged",
            "reference_object_siblings_not_merged",
        }:
            limitations.append(
                f"Соседние поля {', '.join(reference.sibling_fields)} ссылки "
                f"{reference.source_pointer} сохранены и не объединялись с целью."
            )

    info = _mapping(parsed.get("info"))
    info_sources = {
        key: append_json_pointer("#/info", key)
        for key in ("title", "version", "description", "termsOfService", "contact", "license")
        if key in _mapping(document.get("info"))
    }
    api_information = {
        **deepcopy(dict(info)),
        "openapi": version,
        "servers": deepcopy(parsed.get("servers", [])),
        "sources": {
            **info_sources,
            "openapi": "#/openapi",
            "servers": "#/servers",
        },
    }

    for path, path_value in _mapping(parsed.get("paths")).items():
        path_item = _mapping(path_value)
        operations = _mapping(path_item.get("operations"))
        for method, operation_value in operations.items():
            method_lower = str(method).lower()
            if method_lower not in HTTP_METHODS:
                continue
            operation = _mapping(operation_value)
            operation_source = str(operation.get("source", "#"))
            endpoints.append(
                {
                    "endpoint": str(path),
                    "method": str(method).upper(),
                    "summary": operation.get("summary"),
                    "description": operation.get("description"),
                    "source_pointer": operation_source,
                    "summary_source_pointer": (
                        append_json_pointer(operation_source, "summary")
                        if operation.get("summary") is not None
                        else None
                    ),
                    "description_source_pointer": (
                        append_json_pointer(operation_source, "description")
                        if operation.get("description") is not None
                        else None
                    ),
                }
            )
            _add_fact(
                facts,
                str(path),
                str(method).upper(),
                "operation",
                "$endpoint",
                "path",
                str(path),
                append_json_pointer("#/paths", path),
            )
            _add_fact(
                facts,
                str(path),
                str(method).upper(),
                "operation",
                "$method",
                "http_method",
                str(method).upper(),
                operation_source,
            )

            parameters = operation.get("parameters", [])
            if isinstance(parameters, list):
                # A path-level reference can be overridden by an inline parameter.
                effective = {}
                for parameter in parameters:
                    pointer = parameter.get("source", operation_source)
                    resolved, _, _ = _resolve_object(parameter, pointer, resolution)
                    key = (resolved.get("in"), resolved.get("name")) if resolved else pointer
                    effective[key] = parameter
                for parameter in effective.values():
                    parameter_data = _mapping(parameter)
                    parameter_source = str(parameter_data.get("source", operation_source))
                    _extract_parameter_facts(
                        parameter,
                        parameter_source,
                        endpoint=str(path),
                        method=str(method).upper(),
                        version=version,
                        resolution=resolution,
                        facts=facts,
                        limitations=limitations,
                    )

            body = operation.get("request_body")
            body_source = str(
                _mapping(body).get(
                    "source",
                    append_json_pointer(operation_source, "requestBody"),
                )
            )
            request_body = _extract_request_body_facts(
                body,
                body_source,
                endpoint=str(path),
                method=str(method).upper(),
                version=version,
                resolution=resolution,
                facts=facts,
                limitations=limitations,
            )
            if request_body is not None:
                request_bodies.append(
                    {
                        "endpoint": str(path),
                        "method": str(method).upper(),
                        **request_body,
                    }
                )

            for status_code, response_value in _mapping(operation.get("responses")).items():
                response_start = len(facts)
                response_source_value = _mapping(response_value)
                response_source = str(
                    response_source_value.get(
                        "source",
                        append_json_pointer(operation_source, "responses", status_code),
                    )
                )
                response, response_pointer, reference = _resolve_object(
                    response_value, response_source, resolution
                )
                if reference is not None and reference.status != "resolved":
                    limitations.append(
                        f"Ответ {response_source}: {reference.message or reference.status}"
                    )
                    response = {}

                description_found, response_description, description_pointer = (
                    _resolved_object_field(
                        response,
                        response_pointer,
                        reference,
                        resolution,
                        "description",
                    )
                )
                if description_found:
                    _add_fact(
                        facts,
                        str(path),
                        str(method).upper(),
                        "response",
                        "$response",
                        "description",
                        response_description,
                        description_pointer,
                    )

                response_schema_list: list[dict[str, Any]] = []
                if response:
                    response_schema_list = _extract_content_schemas(
                        response.get("content"),
                        append_json_pointer(response_pointer, "content"),
                        endpoint=str(path),
                        method=str(method).upper(),
                        context="response",
                        root_property="$response",
                        version=version,
                        resolution=resolution,
                        facts=facts,
                        limitations=limitations,
                    )
                    if response.get("headers"):
                        limitations.append(
                            f"Ограничения заголовков ответа {response_pointer} не преобразуются в facts."
                        )

                _add_fact(
                    facts,
                    str(path),
                    str(method).upper(),
                    "response",
                    "$response",
                    "status_code",
                    str(status_code),
                    response_source,
                )
                if include_operations:
                    for fact in facts[response_start:]:
                        fact.setdefault("metadata", {})["status_code"] = str(status_code)
                responses.append(
                    {
                        "endpoint": str(path),
                        "method": str(method).upper(),
                        "status_code": str(status_code),
                        "description": response_description if description_found else None,
                        "source_pointer": response_source,
                        "resolved_component_pointer": (
                            response_pointer if reference is not None else None
                        ),
                        "schemas": response_schema_list,
                    }
                )

            if request_body is not None and request_body.get("unresolved_reference"):
                limitations.append(
                    f"Структура тела запроса {path} {method} не извлечена из-за неразрешённой ссылки."
                )

    if "webhooks" in document:
        limitations.append("Объект OpenAPI 3.1 webhooks не преобразуется в факты.")
    if any(
        "callbacks" in _mapping(operation)
        for path_item in _mapping(document.get("paths")).values()
        for method_name, operation in _mapping(path_item).items()
        if str(method_name).lower() in HTTP_METHODS
    ):
        limitations.append("Callbacks операций не преобразуются в факты.")
    if any(
        "links" in _mapping(response)
        for path_item in _mapping(document.get("paths")).values()
        for method_name, operation in _mapping(path_item).items()
        if str(method_name).lower() in HTTP_METHODS
        for response in _mapping(_mapping(operation).get("responses")).values()
    ):
        limitations.append("Links объектов ответов не преобразуются в факты.")
    if document.get("security"):
        limitations.append("Требования security не преобразуются в факты.")

    limitations.append(
        "Извлекаются только перечисленные ограничения схем; остальные ключевые слова OpenAPI/JSON Schema могут не попасть в facts."
    )
    limitations.append(
        "Значение default документируется как факт схемы и не гарантирует поведение сервера."
    )
    limitations = list(dict.fromkeys(limitations))

    unresolved_references = [
        item.to_dict()
        for item in resolution.references.values()
        if item.status != "resolved"
    ]

    result = {
        "api": api_information,
        "endpoints": endpoints,
        "facts": facts,
        "request_bodies": request_bodies,
        "documented_responses": responses,
        "references": [item.to_dict() for item in resolution.references.values()],
        "unresolved_references": unresolved_references,
        "analysis_limitations": limitations,
    }

    if include_operations:
        from .operation_shapes import project_operations

        result["operations"] = project_operations(parsed, resolution)
    return result
