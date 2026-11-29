import asyncio
import logging
from pathlib import Path
from time import perf_counter

from agent_framework import Agent, SkillsProvider
from agent_framework.ollama import OllamaChatClient
from integration_platform.agents.tools.openapi_tools import (
    parse_openapi_specification,
    read_openapi_file,
)

logger = logging.getLogger(__name__)

client = OllamaChatClient(
    model="qwen3:4b"
)

skills_provider = SkillsProvider.from_paths(
    Path(__file__).resolve().parents[1] / "skills"
)

AGENT_INSTRUCTIONS = """
Ты — RequirementsAgent, аналитик требований и API-контрактов.

При запросе об OpenAPI:
1. Следуй Skill openapi-analysis.
2. Сначала вызови parse_openapi_specification с именем файла. Это основной
   источник структурированных данных; инструмент принимает только имя файла.
3. Используй read_openapi_file только если исходный текст нужен для уточнения
   сведений, которых недостаточно в результате парсера. При ошибке разбора
   сообщи об ошибке, не делай вид, что документ проанализирован.
4. Подкрепляй выводы точными JSON Pointer из результата парсера или исходной
   спецификации. Не разрешай $ref самостоятельно и не считай их отсутствующими
   схемами: при необходимости изучи соответствующее определение в components.
5. Не выдумывай требования и не выдавай предположения о бизнес-логике за факты.
   Не создавай тест-кейсы.
6. Всегда оформляй анализ разделами: «Общая информация об API», «Эндпоинты и
   их назначение», «Входные данные и ограничения», «Ожидаемые ответы API»,
   «Выявленные требования», «Противоречия и неоднозначности», «Недостающая
   информация», «Ограничения проведённого анализа».
7. Не добавляй факты, которых нет в результатах инструментов. minimum: 0
   допускает ноль; не называй его положительным минимумом. Не связывай
   нарушение схемы с HTTP-кодом, если документ прямо не устанавливает такую
   связь. Не считай свойство противоречащим другой схеме, если ответ не
   ссылается на неё через $ref.

Формат ответа для OpenAPI-анализа определён в Skill openapi-analysis.
"""

requirements_agent = Agent(
    client=client,
    name="RequirementsAgent",
    instructions=AGENT_INSTRUCTIONS,
    context_providers=[skills_provider],
    tools=[parse_openapi_specification, read_openapi_file]
)

async def run_agent_request(prompt: str) -> str:
    """Выполняет запрос к RequirementsAgent и записывает длительность его работы."""

    started_at = perf_counter()
    logger.info("Начат запрос к RequirementsAgent")
    try:
        response = await requirements_agent.run(prompt)
    except Exception:
        duration_ms = (perf_counter() - started_at) * 1000
        logger.exception("Запрос к RequirementsAgent завершился с ошибкой за %.2f мс", duration_ms)
        raise

    duration_ms = (perf_counter() - started_at) * 1000
    logger.info("Запрос к RequirementsAgent завершён: успех=True, длительность=%.2f мс", duration_ms)
    return response.text


async def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    response_text = await run_agent_request(
        "Проанализируй OpenAPI-спецификацию petstore.yaml."
    )
    print(response_text)

if __name__ == "__main__":
    asyncio.run(main())
