import json
from pathlib import Path
from typing import Union

from integration_platform.parsers.openapi_parser import OpenAPIParseError, parse_openapi_file

PROJECT_ROOT = Path(__file__).resolve().parents[4] #корень проекта

OPENAPI_DIRECTORY = (PROJECT_ROOT / "test_data" / "openapi").resolve()

MAX_FILE_SIZE = 1_000_000


def _resolve_openapi_path(file_name: str) -> Union[Path, str]:
    """Проверяет имя OpenAPI-файла и возвращает путь либо сообщение об ошибке."""

    if not isinstance(file_name, str):
        return "ошибка. имя файла должно быть строкой"

    if not file_name.strip():
        return "ошибка. имя файла не указано"

    allowed_extensions = {".yaml", ".yml", ".json"}
    file_path = (OPENAPI_DIRECTORY / file_name).resolve()

    if not file_path.is_relative_to(OPENAPI_DIRECTORY):
        return "ошибка. доступ запрещен"

    if file_path.suffix.lower() not in allowed_extensions:
        return "ошибка. такой формат не поддерживается"

    if not file_path.is_file():
        return f"ошибка. файл {file_name} не найден"

    if file_path.stat().st_size > MAX_FILE_SIZE:
        return f"ошибка. размер документа превышает {MAX_FILE_SIZE}"

    return file_path


def read_openapi_file(file_name: str) -> str:
    """
    Читает OpenAPI-документ из разрешённой директории.

    Агент должен передать только имя файла,
    например petstore.yaml.
    """

    resolved_path = _resolve_openapi_path(file_name)
    if isinstance(resolved_path, str):
        return resolved_path

    try:
        content = resolved_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "ошибка. файл должен быть сохранен в utf-8"

    return (
        f"содержимое файла {file_name}:\n\n"
        f"{content}"
    )


def parse_openapi_specification(file_name: str) -> str:
    """Проверить и разобрать OpenAPI-файл, вернув структурированные данные в формате JSON.

    Args:
        file_name: Имя YAML- или JSON-файла в разрешённой директории test_data/openapi.

    Returns:
        JSON-строку со структурой спецификации или понятное сообщение об ошибке.
    """

    try:
        resolved_path = _resolve_openapi_path(file_name)
    except (OSError, ValueError) as error:
        return f"ошибка. не удалось проверить путь к OpenAPI-файлу: {error}"

    if isinstance(resolved_path, str):
        return resolved_path

    try:
        specification = parse_openapi_file(resolved_path)
    except OpenAPIParseError as error:
        return f"ошибка. не удалось разобрать OpenAPI-документ: {error}"
    except OSError as error:
        return f"ошибка. не удалось прочитать OpenAPI-файл: {error}"

    try:
        return json.dumps(specification, ensure_ascii=False)
    except (TypeError, ValueError) as error:
        return f"ошибка. не удалось преобразовать результат разбора в JSON: {error}"
