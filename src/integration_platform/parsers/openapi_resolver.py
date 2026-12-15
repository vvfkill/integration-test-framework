from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote


def make_json_pointer(*parts: object) -> str:
    """Сформировать JSON Pointer с экранированием сегментов."""

    escaped = [str(part).replace("~", "~0").replace("/", "~1") for part in parts]
    return "#" + ("/" + "/".join(escaped) if escaped else "")


def append_json_pointer(pointer: str, *parts: object) -> str:
    """Добавить экранированные сегменты к JSON Pointer."""

    escaped = [str(part).replace("~", "~0").replace("/", "~1") for part in parts]
    return pointer + ("/" + "/".join(escaped) if escaped else "")


def _decode_pointer(reference: str) -> tuple[list[str] | None, str | None]:
    if not reference.startswith("#"):
        return None, "Внешние ссылки не загружаются."

    try:
        fragment = unquote(reference[1:], errors="strict")
    except UnicodeDecodeError:
        return None, "Фрагмент ссылки содержит некорректную UTF-8-последовательность."

    if not fragment:
        return [], None
    if not fragment.startswith("/"):
        return None, "Поддерживаются только ссылки в формате JSON Pointer."

    tokens = []
    for token in fragment[1:].split("/"):
        decoded = []
        index = 0
        while index < len(token):
            if token[index] != "~":
                decoded.append(token[index])
                index += 1
                continue
            if index + 1 >= len(token) or token[index + 1] not in {"0", "1"}:
                return None, "Сегмент JSON Pointer содержит неверное экранирование '~'."
            decoded.append("~" if token[index + 1] == "0" else "/")
            index += 2
        tokens.append("".join(decoded))

    return tokens, None


def _canonical_pointer(tokens: list[str]) -> str:
    return make_json_pointer(*tokens)


def _lookup_pointer(document: Any, tokens: list[str]) -> tuple[bool, Any]:
    current = document
    for token in tokens:
        if isinstance(current, Mapping):
            if token not in current:
                return False, None
            current = current[token]
        elif isinstance(current, list):
            if not token.isdigit() or (token.startswith("0") and token != "0"):
                return False, None
            try:
                index = int(token)
            except ValueError:
                return False, None
            if index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def resolve_json_pointer(document: Any, pointer: str) -> tuple[bool, Any]:
    """Разрешить внутренний JSON Pointer, не изменяя переданный документ."""

    tokens, _ = _decode_pointer(pointer)
    if tokens is None:
        return False, None
    return _lookup_pointer(document, tokens)


def _is_pointer_ancestor(ancestor: str, descendant: str) -> bool:
    return ancestor == descendant or descendant.startswith(ancestor.rstrip("/") + "/")


def _is_schema_pointer(pointer: str) -> bool:
    tokens, _ = _decode_pointer(pointer)
    if not tokens:
        return False
    if len(tokens) >= 3 and tokens[:2] == ["components", "schemas"]:
        return True
    schema_keywords = {
        "schema",
        "properties",
        "items",
        "allOf",
        "oneOf",
        "anyOf",
        "not",
        "additionalProperties",
        "contains",
        "propertyNames",
    }
    return any(token in schema_keywords for token in tokens)


@dataclass(frozen=True)
class ReferenceResolution:
    """Результат разрешения одной ссылки с указанием исходного и целевого узлов."""

    source_pointer: str
    reference: str
    target_pointer: str | None
    status: str
    semantics: str
    sibling_fields: tuple[str, ...] = ()
    message: str | None = None
    target_value: Any = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Преобразовать запись ссылки в JSON-совместимую форму без копии цели."""

        return {
            "source_pointer": self.source_pointer,
            "reference": self.reference,
            "target_pointer": self.target_pointer,
            "status": self.status,
            "semantics": self.semantics,
            "sibling_fields": list(self.sibling_fields),
            "message": self.message,
        }


@dataclass(frozen=True)
class ReferenceResolutionResult:
    """Неизменённый документ и сведения о найденных в нём ссылках."""

    document: Mapping[str, Any] = field(repr=False, compare=False)
    references: Mapping[str, ReferenceResolution]
    limitations: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Вернуть машиночитаемую сводку разрешения ссылок."""

        return {
            "references": [item.to_dict() for item in self.references.values()],
            "limitations": list(self.limitations),
        }


def _reference_semantics(
    version: str, source_pointer: str, sibling_fields: tuple[str, ...]
) -> str:
    if _is_schema_pointer(source_pointer):
        if version.startswith("3.1"):
            return "json_schema_siblings_apply"
        if version.startswith("3.0"):
            return "openapi_3_0_schema_reference_siblings_not_merged"
    if version.startswith("3.1") and all(
        key in {"summary", "description"} or key.startswith("x-")
        for key in sibling_fields
    ):
        return "openapi_3_1_reference_object_summary_description"
    return "reference_object_siblings_not_merged"


def resolve_openapi_references(
    document: Mapping[str, Any], *, max_depth: int = 32
) -> ReferenceResolutionResult:
    """Найти и разрешить внутренние OpenAPI-ссылки, не меняя исходный документ.

    Разрешение работает с указателями внутри документа. Внешние URI не загружаются.
    Целевые значения возвращаются в записях ссылок отдельно, без подмены или
    объединения исходных объектов.
    """

    if not isinstance(document, Mapping):
        raise TypeError("Документ OpenAPI должен быть отображением (словарём).")
    if not isinstance(max_depth, int) or isinstance(max_depth, bool) or max_depth < 1:
        raise ValueError("Ограничение глубины должно быть положительным целым числом.")

    source_document = deepcopy(dict(document))
    version_value = source_document.get("openapi", "")
    version = version_value if isinstance(version_value, str) else ""
    references: dict[str, ReferenceResolution] = {}
    structural_cycles: set[str] = set()

    def walk(
        node: Any,
        source_pointer: str,
        active_targets: tuple[str, ...],
        depth: int,
        active_nodes: tuple[int, ...] = (),
    ) -> None:
        if isinstance(node, (Mapping, list)):
            node_id = id(node)
            if node_id in active_nodes:
                structural_cycles.add(source_pointer)
                return
            active_nodes = active_nodes + (node_id,)

        if isinstance(node, Mapping):
            if "$ref" in node:
                raw_reference = node["$ref"]
                sibling_fields = tuple(str(key) for key in node if key != "$ref")
                semantics = _reference_semantics(version, source_pointer, sibling_fields)

                if not isinstance(raw_reference, str):
                    references[source_pointer] = ReferenceResolution(
                        source_pointer,
                        str(raw_reference),
                        None,
                        "invalid_reference",
                        semantics,
                        sibling_fields,
                        "Значение $ref должно быть строкой.",
                    )
                else:
                    tokens, decode_message = _decode_pointer(raw_reference)
                    if tokens is None:
                        status = (
                            "external_unsupported"
                            if decode_message == "Внешние ссылки не загружаются."
                            else "unsupported_reference"
                        )
                        references[source_pointer] = ReferenceResolution(
                            source_pointer,
                            raw_reference,
                            None,
                            status,
                            semantics,
                            sibling_fields,
                            decode_message,
                        )
                    else:
                        target_pointer = _canonical_pointer(tokens)
                        found, target_value = _lookup_pointer(source_document, tokens)

                        if source_pointer in references:
                            if target_pointer in active_targets or _is_pointer_ancestor(
                                target_pointer, source_pointer
                            ):
                                references[source_pointer] = ReferenceResolution(
                                    source_pointer,
                                    raw_reference,
                                    target_pointer,
                                    "cycle",
                                    semantics,
                                    sibling_fields,
                                    "Обнаружена циклическая ссылка.",
                                    deepcopy(target_value) if found else None,
                                )
                        elif not found:
                            references[source_pointer] = ReferenceResolution(
                                source_pointer,
                                raw_reference,
                                target_pointer,
                                "missing_target",
                                semantics,
                                sibling_fields,
                                "Целевой элемент JSON Pointer не найден.",
                            )
                        elif target_pointer in active_targets or _is_pointer_ancestor(
                            target_pointer, source_pointer
                        ):
                            references[source_pointer] = ReferenceResolution(
                                source_pointer,
                                raw_reference,
                                target_pointer,
                                "cycle",
                                semantics,
                                sibling_fields,
                                "Обнаружена циклическая ссылка.",
                                deepcopy(target_value),
                            )
                        elif depth >= max_depth:
                            references[source_pointer] = ReferenceResolution(
                                source_pointer,
                                raw_reference,
                                target_pointer,
                                "max_depth",
                                semantics,
                                sibling_fields,
                                f"Достигнуто ограничение глубины {max_depth}.",
                            )
                        else:
                            references[source_pointer] = ReferenceResolution(
                                source_pointer,
                                raw_reference,
                                target_pointer,
                                "resolved",
                                semantics,
                                sibling_fields,
                                target_value=deepcopy(target_value),
                            )
                            walk(
                                target_value,
                                target_pointer,
                                active_targets + (target_pointer,),
                                depth + 1,
                                (),
                            )

            for key, value in node.items():
                if key == "$ref":
                    continue
                walk(
                    value,
                    append_json_pointer(source_pointer, key),
                    active_targets,
                    depth,
                    active_nodes,
                )

        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(
                    value,
                    append_json_pointer(source_pointer, index),
                    active_targets,
                    depth,
                    active_nodes,
                )

    walk(source_document, "#", (), 0)

    limitation_messages = {
        "external_unsupported": "Внешние ссылки обнаружены, но не загружались.",
        "unsupported_reference": "Обнаружены ссылки, не соответствующие поддерживаемому формату JSON Pointer.",
        "invalid_reference": "Обнаружены некорректные значения $ref.",
        "missing_target": "Обнаружены ссылки на отсутствующие элементы документа.",
        "cycle": "Обнаружены циклические ссылки; они не раскрывались рекурсивно.",
        "max_depth": f"Часть ссылок не раскрыта из-за ограничения глубины {max_depth}.",
    }
    limitation_list = [
        limitation_messages[item.status]
        for item in references.values()
        if item.status in limitation_messages
    ]
    if structural_cycles:
        limitation_list.append(
            "В YAML обнаружены циклические алиасы; соответствующие узлы пропущены при обходе."
        )
    limitations = tuple(dict.fromkeys(limitation_list))

    return ReferenceResolutionResult(source_document, references, limitations)
