"""Прикладной слой проектов и фоновых задач. Все переходы выполняет оркестратор."""

import asyncio
import hashlib
from contextlib import suppress
from ipaddress import ip_address
from urllib.parse import urlsplit

from .config import Settings
from .orchestrator import Orchestrator
from .repository import Project, Repository, Specification
from .uploads import InvalidInput, parse_upload
from .workflow import TERMINAL, Approval, Conflict, Mode, Run, State


def environments(configs: list[Settings]) -> dict[str, Settings]:
    """Адреса закреплены оператором при старте. DNS из входных данных не используется."""
    result = {}
    for config in configs:
        if config.environment in result:
            raise InvalidInput("Имена окружений должны быть уникальны")
        for url in config.services.values():
            host = urlsplit(url).hostname
            try:
                address = ip_address(host)
            except ValueError:
                raise InvalidInput("Для backend укажите числовой IP тестового сервиса") from None
            if (
                address.is_link_local
                or address.is_multicast
                or address.is_unspecified
                or address.is_reserved
                and not address.is_loopback
                or "%" in host
            ):
                raise InvalidInput("Недопустимый адрес тестового сервиса")
        result[config.environment] = config
    if not result:
        raise InvalidInput("Не настроены тестовые окружения")
    return result


class Platform:
    def __init__(self, store: Repository, configs: list[Settings], **options):
        self.store = store
        self.configs = environments(configs)
        self.worker = Orchestrator(store.save, **options)
        self.tasks: dict[str, asyncio.Task] = {}
        for run in store.interrupted():
            self.worker.finish(
                run, State.FAILED, "Обработка прервана перезапуском. Проверьте состояние стенда"
            )

    def config(self, environment):
        if environment not in self.configs:
            raise InvalidInput("Окружение не разрешено оператором")
        return self.configs[environment]

    def project(self, name, environment, key=None):
        if key is None:
            project = Project(name=name, config=self.config(environment))
        else:
            project = self.store.project(key)
            if name is not None:
                project.name = name
            if environment is not None:
                project.config = self.config(environment)
        self.store.save_project(project)
        return project

    def upload(self, project_id, name, data):
        self.store.project(project_id)
        document = parse_upload(name, data)
        spec = Specification(
            project_id=project_id,
            name=name,
            sha256=hashlib.sha256(data).hexdigest(),
            size=len(data),
        )
        self.store.add_specification(spec, document)
        return spec

    def start(self, project_id: str, specification_id: str, mode: Mode, offline: bool):
        config = self.store.project(project_id).config
        if self.config(config.environment) != config:
            raise Conflict("Обновите окружение проекта после изменения конфигурации")
        doc = self.store.document(project_id, specification_id)
        run = Run(
            project_id=project_id,
            specification_id=specification_id,
            environment=config.environment,
            mode=mode,
            offline=offline,
        )
        self.store.create_run(run, config)
        self.worker.emit(run, "created", "Запуск создан")
        self.schedule(run, config, doc)
        return run

    def approve(self, key: str, approval: Approval):
        run = self.store.run(key)
        if key in self.tasks and not self.tasks[key].done():
            raise Conflict("Запуск уже обрабатывается")
        config = self.store.settings(key)
        if self.config(run.environment) != config:
            raise Conflict("Конфигурация изменилась. Создайте новый запуск")
        doc = self.store.document(run.project_id, run.specification_id)
        self.worker.approve(run, approval)
        self.schedule(run, config, doc)
        return run

    def schedule(self, run, config, doc):
        grants = self.store.grants(run.project_id)
        task = asyncio.create_task(self.worker.advance(run, config, doc, grants))
        self.tasks[run.id] = task

        def done(finished):
            if self.tasks.get(run.id) is finished:
                self.tasks.pop(run.id)
            if not finished.cancelled() and finished.exception():
                current = self.store.run(run.id)
                if current.state in (State.CREATED, State.RUNNING):
                    self.worker.finish(current, State.FAILED, "Ошибка фоновой задачи")

        task.add_done_callback(done)

    async def cancel(self, key):
        run = self.store.run(key)
        if run.state in TERMINAL:
            raise Conflict("Запуск уже завершён")
        task = self.tasks.get(key)
        if task and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            run = self.store.run(key)
        if run.state not in TERMINAL:
            self.worker.finish(run, State.CANCELLED, "Запуск отменён")
        return run

    async def close(self):
        for key in list(self.tasks):
            if self.store.state(key) in (State.CREATED, State.RUNNING):
                await self.cancel(key)
        self.store.close()
