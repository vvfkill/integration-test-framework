"""Named, read-only templates. No SQL or identifiers are accepted from the model."""

import asyncio
import os
from time import perf_counter

import psycopg
from jsonschema import Draft202012Validator
from psycopg import sql
from pydantic_core import to_jsonable_python

from ..config import Rule, Settings
from ..models import Category, Status, StepResult
from ..scenarios import substitute


class Unavailable(Exception):
    pass


def query(rule: Rule, variables):
    conditions = []
    params = []
    for column, value in rule.filters.items():
        conditions.append(sql.SQL("{} IS NOT DISTINCT FROM %s").format(sql.Identifier(column)))
        params.append(substitute(value, variables))
    where = sql.SQL(" AND ").join(conditions) if conditions else sql.SQL("TRUE")
    table = sql.Identifier(rule.namespace, rule.table)
    columns = list(dict.fromkeys([*rule.expected, *rule.capture]))
    projection = sql.SQL(", ").join(map(sql.Identifier, columns))
    tail = sql.SQL("LIMIT 2")
    if rule.check == "unique":
        projection = sql.SQL("1")
        tail = sql.SQL("GROUP BY {} HAVING count(*) > 1 LIMIT 1").format(
            sql.SQL(", ").join(map(sql.Identifier, rule.unique_by))
        )
    elif rule.check == "count":
        projection = sql.SQL("count(*)")
        tail = sql.SQL("")
    elif rule.check in ("exists", "absent"):
        projection = sql.SQL("1")
        tail = sql.SQL("LIMIT 1")
    return (
        sql.SQL("SELECT {} FROM {} WHERE {} {}").format(projection, table, where, tail),
        params,
        columns,
    )


async def read_rows(database, statement, params):
    dsn = os.environ.get(database.dsn_env)
    if not dsn:
        raise Unavailable("Не задана переменная окружения для подключения")
    async with (
        await psycopg.AsyncConnection.connect(dsn, connect_timeout=5) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute("SET TRANSACTION READ ONLY")
        await cur.execute("SET LOCAL statement_timeout = '5s'")
        await cur.execute(
            "SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls FROM pg_roles WHERE rolname=current_user"
        )
        role = await cur.fetchone()
        if not role or role[0] != database.reader or any(role[1:]):
            raise Unavailable("Требуется отдельная непривилегированная роль чтения")
        await cur.execute(statement, params)
        return await cur.fetchall()


def compare(rule, columns, rows, variables):
    if rule.check == "count":
        return rule.count, rows[0][0], {}
    if rule.check in ("exists", "absent", "unique"):
        return rule.check == "exists", bool(rows), {}
    expected = substitute(rule.expected, variables)
    if len(rows) != 1:
        return {"rows": 1}, {"rows": len(rows), "limited": len(rows) == 2}, {}
    row = dict(zip(columns, rows[0], strict=True))
    captured = {name: to_jsonable_python(row[col]) for col, name in rule.capture.items()}
    return expected, {col: row[col] for col in expected}, captured


class DataIntegrityAgent:
    def __init__(self, config: Settings, reader=read_rows):
        self.config = config
        self.reader = reader

    def configuration_error(self, name):
        rule = self.config.rules.get(name)
        if not rule or rule.database not in self.config.databases:
            return "Не настроено правило или источник данных"
        database = self.config.databases[rule.database]
        if self.reader is read_rows and not os.getenv(database.dsn_env):
            return "Не задана переменная окружения для подключения"
        return None

    async def check(self, name: str, variables: dict, index: int = 1) -> StepResult:
        start = perf_counter()
        result = StepResult(
            step=index, operation=f"SQL {name}", status=Status.BLOCKED, category=Category.CONFIG
        )
        try:
            if reason := self.configuration_error(name):
                raise Unavailable(reason)
            rule = self.config.rules[name]
            database = self.config.databases[rule.database]
            statement, params, columns = query(rule, variables)
            deadline = start + rule.timeout
            while True:
                async with asyncio.timeout(
                    max(0, deadline - perf_counter()) if rule.timeout else self.config.timeout
                ):
                    rows = await self.reader(database, statement, params)
                expected, actual, captured = compare(rule, columns, rows, variables)
                result.expected = expected
                result.actual = to_jsonable_python(actual)
                if Draft202012Validator({"const": expected}).is_valid(actual):
                    if rule.check == "snapshot":
                        result.expected = {"rows": 1}
                        result.actual = {
                            "rows": 1,
                            "values": dict(
                                zip(columns, map(to_jsonable_python, rows[0]), strict=True)
                            ),
                        }
                    variables.update(captured)
                    result.message = ""
                    result.status = Status.PASSED
                    result.category = None
                    break
                result.status = Status.FAILED
                result.category = Category.DATA
                result.message = "Данные не соответствуют правилу"
                remaining = deadline - perf_counter()
                if remaining <= rule.interval:
                    break
                await asyncio.sleep(rule.interval)
        except Unavailable as exc:
            result.message = str(exc)
        except KeyError:
            result.message = "Не задано значение для проверки БД"
            result.category = Category.SCENARIO
        except (
            psycopg.errors.UndefinedTable,
            psycopg.errors.UndefinedColumn,
            psycopg.errors.InsufficientPrivilege,
        ):
            result.message = "Проверьте схему и права роли чтения"
        except (psycopg.ProgrammingError, psycopg.DataError, TypeError, ValueError):
            result.status = Status.ERROR
            result.category = Category.SCENARIO
            result.message = "Проверьте типы данных и параметры правила БД"
        except (TimeoutError, psycopg.Error, OSError):
            result.status = Status.ERROR
            result.category = Category.INFRA
            result.message = "Источник данных недоступен или превышено время ожидания"
        finally:
            result.duration_ms = (perf_counter() - start) * 1000
        return result
