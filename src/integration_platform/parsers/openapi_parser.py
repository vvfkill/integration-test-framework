import yaml 
from pathlib import Path

def load_openapi_file(file_path: str) -> dict:
    file_path = Path(file_path) 
        
    if not file_path.exists():
         raise FileNotFoundError("такого файла не существует")


    content = file_path.read_text(encoding="utf-8")
    document = yaml.safe_load(content)
