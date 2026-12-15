"""Зашифрованные снимки запусков и журнал событий в локальной SQLite."""

import fcntl
import json
import os
import sqlite3
from pathlib import Path

from cryptography.fernet import Fernet

from .config import Settings
from .models import Model
from .repository import NotFound, Project, Specification
from .workflow import Conflict, Event, Run, State

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS specs(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
    metadata BLOB NOT NULL, document BLOB NOT NULL, UNIQUE(project,id)
);
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, project TEXT NOT NULL, spec TEXT NOT NULL,
    state TEXT NOT NULL, sequence INTEGER NOT NULL, data BLOB NOT NULL, config BLOB NOT NULL,
    FOREIGN KEY(project,spec) REFERENCES specs(project,id)
);
CREATE TABLE IF NOT EXISTS events(
    run TEXT NOT NULL REFERENCES runs(id), sequence INTEGER NOT NULL,
    data BLOB NOT NULL, PRIMARY KEY(run,sequence)
);
CREATE TABLE IF NOT EXISTS grants(
    project TEXT NOT NULL REFERENCES projects(id), digest TEXT NOT NULL, PRIMARY KEY(project,digest)
);
CREATE INDEX IF NOT EXISTS by_project ON runs(project);
"""


class SQLiteRepository:
    def __init__(self, directory: Path):
        directory = Path(directory)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = (directory / "backend.lock").open("a")
        try:
            # Восстановление прерванных запусков допускается только одним процессом.
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            path = directory / "platform.sqlite3"
            key = directory / "storage.fernet"
            if not key.exists() and not path.exists():
                with os.fdopen(
                    os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
                ) as stream:
                    stream.write(Fernet.generate_key())
            self.cipher = Fernet(key.read_bytes())
            self.db = sqlite3.connect(path)
            self.db.executescript(SCHEMA)
            # При потере ключа нельзя молча перезаписать старую историю.
            if first := self.db.execute("SELECT data FROM projects LIMIT 1").fetchone():
                self.cipher.decrypt(first[0])
        except BaseException:
            self.close()
            raise

    def close(self):
        if hasattr(self, "db"):
            self.db.close()
        self.lock.close()

    def pack(self, model: Model):
        return self.cipher.encrypt(model.model_dump_json().encode())

    def _one(self, sql, *params):
        row = self.db.execute(sql, params).fetchone()
        if row is None:
            raise NotFound("Запись не найдена")
        return row[0]

    def _many(self, model, sql, *params):
        return [
            model.model_validate_json(self.cipher.decrypt(data))
            for (data,) in self.db.execute(sql, params)
        ]

    def save_project(self, project):
        with self.db:
            self.db.execute(
                "INSERT INTO projects VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                (project.id, self.pack(project)),
            )

    def projects(self):
        return self._many(Project, "SELECT data FROM projects ORDER BY rowid")

    def project(self, key):
        return Project.model_validate_json(
            self.cipher.decrypt(self._one("SELECT data FROM projects WHERE id=?", key))
        )

    def add_specification(self, spec, document):
        with self.db:
            self.db.execute(
                "INSERT INTO specs VALUES(?,?,?,?)",
                (
                    spec.id,
                    spec.project_id,
                    self.pack(spec),
                    self.cipher.encrypt(json.dumps(document, allow_nan=False).encode()),
                ),
            )

    def specifications(self, project_id):
        return self._many(
            Specification, "SELECT metadata FROM specs WHERE project=? ORDER BY rowid", project_id
        )

    def document(self, project_id, key):
        data = self._one("SELECT document FROM specs WHERE project=? AND id=?", project_id, key)
        return json.loads(self.cipher.decrypt(data))

    def create_run(self, run, config):
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?,?,?,?)",
                (
                    run.id,
                    run.project_id,
                    run.specification_id,
                    run.state,
                    run.sequence,
                    self.pack(run),
                    self.pack(config),
                ),
            )

    def save(self, run, event):
        if event.run_id != run.id or event.sequence != run.sequence:
            raise Conflict("Событие не соответствует снимку запуска")
        with self.db:
            updated = self.db.execute(
                "UPDATE runs SET state=?,sequence=?,data=? WHERE id=? AND sequence=?",
                (run.state, run.sequence, self.pack(run), run.id, run.sequence - 1),
            )
            if updated.rowcount != 1:
                raise Conflict("Состояние уже изменилось")
            self.db.execute(
                "INSERT INTO events VALUES(?,?,?)", (run.id, event.sequence, self.pack(event))
            )
            if event.type == "approved" and run.remember:
                self.db.executemany(
                    "INSERT OR IGNORE INTO grants VALUES(?,?)",
                    [(run.project_id, run.eligible[key]) for key in run.approved],
                )

    def grants(self, project_id):
        return {
            row[0]
            for row in self.db.execute("SELECT digest FROM grants WHERE project=?", (project_id,))
        }

    def run(self, key):
        return Run.model_validate_json(
            self.cipher.decrypt(self._one("SELECT data FROM runs WHERE id=?", key))
        )

    def settings(self, key):
        return Settings.model_validate_json(
            self.cipher.decrypt(self._one("SELECT config FROM runs WHERE id=?", key))
        )

    def state(self, key):
        return State(self._one("SELECT state FROM runs WHERE id=?", key))

    def runs(self, project_id):
        return self._many(
            Run, "SELECT data FROM runs WHERE project=? ORDER BY rowid DESC", project_id
        )

    def interrupted(self):
        return self._many(
            Run, "SELECT data FROM runs WHERE state IN (?,?)", State.RUNNING, State.CREATED
        )

    def events(self, key, after):
        return self._many(
            Event,
            "SELECT data FROM events WHERE run=? AND sequence>? ORDER BY sequence",
            key,
            after,
        )
