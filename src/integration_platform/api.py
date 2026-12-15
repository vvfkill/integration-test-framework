"""Локальный HTTP-интерфейс платформы. Запускать одним процессом на loopback."""

import asyncio
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import APIRouter, FastAPI, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import Field, StrictBool
from starlette.datastructures import Headers

from .agents.tools.openapi_tools import MAX_FILE_SIZE
from .config import Settings
from .models import Model, Text
from .platform_service import Platform
from .repository import NotFound
from .security import redact
from .sqlite_repository import SQLiteRepository
from .uploads import InvalidInput
from .workflow import TERMINAL, Approval, Conflict, Mode

Name = Annotated[Text, Field(max_length=100)]


class NewProject(Model):
    name: Name
    environment: Name


class PatchProject(Model):
    name: Name | None = None
    environment: Name | None = None


class NewRun(Model):
    specification_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    mode: Mode = Mode.STEP_BY_STEP
    offline: StrictBool = False


class LocalOnly:
    """Блокируем внешние подключения и межсайтовые запросы до разбора тела."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        origin = headers.get("origin")
        peer = scope.get("client")
        if (
            not peer
            or peer[0] not in ("127.0.0.1", "::1")
            or not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", host)
            or (origin and origin != f"{scope['scheme']}://{host}")
            or headers.get("sec-fetch-site") == "cross-site"
        ):
            return await JSONResponse({"detail": "Разрешён только локальный доступ"}, 403)(
                scope, receive, send
            )
        if scope["method"] not in ("POST", "PATCH"):
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message["body"])
            if len(body) > MAX_FILE_SIZE + 16_384:
                return await JSONResponse({"detail": "Слишком большой запрос"}, 413)(
                    scope, receive, send
                )
            if not message.get("more_body"):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


def project_view(project):
    return {
        "id": project.id,
        "name": project.name,
        "environment": project.config.environment,
        "system": project.config.system,
        "services": list(project.config.services),
    }


def run_view(run):
    result = run.model_dump(
        mode="json",
        exclude={"requirements", "plan", "report", "diagnostics", "results", "eligible"},
    )
    result["eligible_ids"] = list(run.eligible)
    result["result_count"] = len(run.results)
    return result


def available(value):
    if value is None:
        raise Conflict("Результат этапа ещё не доступен")
    return value


async def stream_events(store, key, after):
    while True:
        batch = store.events(key, after)
        terminal = store.state(key) in TERMINAL
        for event in batch:
            after = event.sequence
            yield f"id: {after}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"
        if terminal:
            return
        await asyncio.sleep(0.25)


def create_app(directory=None, configs=None, repository_factory=SQLiteRepository, **options):
    @asynccontextmanager
    async def lifespan(app):
        settings = (
            configs
            if configs is not None
            else [
                Settings.load(p)
                for p in os.getenv("ITF_CONFIGS", "config/bookstore.yaml").split(os.pathsep)
            ]
        )
        store = repository_factory(Path(directory or os.getenv("ITF_DATA_DIR", ".itf")))
        try:
            platform = Platform(store, settings, **options)
        except BaseException:
            store.close()
            raise
        app.state.platform = platform
        try:
            yield
        finally:
            await platform.close()

    app = FastAPI(title="Платформа интеграционного тестирования", lifespan=lifespan)
    app.add_middleware(LocalOnly)
    router = APIRouter(prefix="/api")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "Проверьте поля и типы входных данных"}, 422)

    @app.exception_handler(Conflict)
    @app.exception_handler(InvalidInput)
    @app.exception_handler(NotFound)
    async def domain_error(request, exc):
        code = 404 if isinstance(exc, NotFound) else 409 if isinstance(exc, Conflict) else 422
        return JSONResponse({"detail": str(exc)}, code)

    @router.get("/health", summary="Проверить состояние локальной платформы")
    async def health():
        return {"status": "ok", "environments": list(app.state.platform.configs)}

    @router.get("/agents", summary="Получить список компонентов")
    async def agents():
        return {
            "model": "qwen3:4b",
            "provider": "Ollama",
            "framework": "Microsoft Agent Framework",
            "hybrid": ["RequirementsAgent", "TestPlannerAgent", "ReportingAgent"],
            "deterministic": [
                "AnalysisValidator",
                "ExecutionAgent",
                "DataIntegrityAgent",
                "FailureAnalysisAgent",
            ],
        }

    @router.get("/projects", summary="Получить проекты")
    async def projects():
        return [project_view(p) for p in app.state.platform.store.projects()]

    @router.post("/projects", status_code=201, summary="Создать проект")
    async def create_project(body: NewProject):
        return project_view(app.state.platform.project(body.name, body.environment))

    @router.get("/projects/{project_id}", summary="Получить проект")
    async def get_project(project_id: str):
        return project_view(app.state.platform.store.project(project_id))

    @router.patch("/projects/{project_id}", summary="Обновить проект")
    async def update_project(project_id: str, body: PatchProject):
        if body.name is None and body.environment is None:
            raise InvalidInput("Укажите имя или окружение")
        return project_view(app.state.platform.project(body.name, body.environment, project_id))

    @router.post(
        "/projects/{project_id}/specifications", status_code=201, summary="Загрузить OpenAPI"
    )
    async def upload(project_id: str, file: UploadFile):
        data = await file.read(MAX_FILE_SIZE + 1)
        if len(data) > MAX_FILE_SIZE:
            return JSONResponse({"detail": "Слишком большой файл"}, 413)
        return app.state.platform.upload(project_id, file.filename or "", data)

    @router.get("/projects/{project_id}/specifications", summary="Получить версии OpenAPI")
    async def specifications(project_id: str):
        store = app.state.platform.store
        store.project(project_id)
        return store.specifications(project_id)

    @router.post("/projects/{project_id}/runs", status_code=202, summary="Начать запуск")
    async def start(project_id: str, body: NewRun):
        return run_view(
            app.state.platform.start(project_id, body.specification_id, body.mode, body.offline)
        )

    @router.get("/projects/{project_id}/runs", summary="Получить историю проекта")
    async def history(project_id: str):
        store = app.state.platform.store
        store.project(project_id)
        return [run_view(r) for r in store.runs(project_id)]

    @router.get("/runs/{run_id}", summary="Получить состояние запуска")
    async def get_run(run_id: str):
        return run_view(app.state.platform.store.run(run_id))

    @router.post("/runs/{run_id}/cancel", summary="Отменить запуск")
    async def cancel(run_id: str):
        return run_view(await app.state.platform.cancel(run_id))

    @router.post(
        "/runs/{run_id}/approve", status_code=202, summary="Подтвердить этап или выбранные сценарии"
    )
    async def approve(run_id: str, body: Approval):
        return run_view(app.state.platform.approve(run_id, body))

    @router.get("/runs/{run_id}/requirements", summary="Получить модель требований")
    async def requirements(run_id: str):
        return redact(
            available(app.state.platform.store.run(run_id).requirements).model_dump(mode="json")
        )

    @router.get("/runs/{run_id}/scenarios", summary="Получить план и доступные сценарии")
    async def scenarios(run_id: str):
        run = app.state.platform.store.run(run_id)
        return {
            **redact(available(run.plan).model_dump(mode="json")),
            "eligible_ids": list(run.eligible),
        }

    @router.get("/runs/{run_id}/results", summary="Получить накопленные результаты")
    async def results(run_id: str):
        return [
            redact(r.model_dump(mode="json")) for r in app.state.platform.store.run(run_id).results
        ]

    @router.get("/runs/{run_id}/diagnostics", summary="Получить диагностические выводы")
    async def diagnostics(run_id: str):
        return [
            redact(d.model_dump(mode="json"))
            for d in available(app.state.platform.store.run(run_id).diagnostics)
        ]

    @router.get("/runs/{run_id}/reports", summary="Получить отчёт в выбранном формате")
    async def reports(run_id: str, format: Literal["json", "markdown", "junit"] = "json"):
        report = available(app.state.platform.store.run(run_id).report)
        if format == "markdown":
            return Response(report.markdown(), media_type="text/markdown")
        if format == "junit":
            return Response(report.junit(), media_type="application/xml")
        return report

    @router.get(
        "/runs/{run_id}/events",
        summary="Прочитать журнал или подключиться к потоку SSE",
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def events(
        request: Request,
        run_id: str,
        after: int = Query(0, ge=0, le=2**63 - 1),
        stream: bool = False,
        last_event_id: int = Header(0, ge=0, le=2**63 - 1),
    ):
        store = app.state.platform.store
        store.state(run_id)
        after = max(after, last_event_id)
        if stream or "text/event-stream" in request.headers.get("accept", ""):
            return StreamingResponse(
                stream_events(store, run_id, after),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        return store.events(run_id, after)

    app.include_router(router)
    return app


app = create_app()


def main():
    uvicorn.run(app, host="127.0.0.1", port=8080, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
