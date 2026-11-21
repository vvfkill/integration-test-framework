from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4] #корень проекта

OPENAPI_DIRECTORY = (PROJECT_ROOT / "test_data" / "openapi").resolve()

MAX_FILE_SIZE = 1_000_000

def read_openapi_file(file_name: str) -> str:
    """
    Читает OpenAPI-документ из разрешённой директории.

    Агент должен передать только имя файла,
    например petstore.yaml.
    """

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

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnboundLocalError:
        return "ошибка. файл должен быть сохранен в utf-8"

    return (
        f"содержимое файла {file_name}:\n\n"
        f"{content}"
    )
