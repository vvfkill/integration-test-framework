"""Полный цикл через локальный API. Разрешаем только GET /api/health."""

import json
from pathlib import Path

import httpx


def main():
    with httpx.Client(base_url="http://127.0.0.1:8080", trust_env=False, timeout=30) as client:

        def post(path, **kwargs):
            return client.post(path, **kwargs).raise_for_status().json()

        def get(path):
            return client.get(path).raise_for_status().json()

        api = get("/openapi.json")
        route = "/api/health"
        doc = {
            "openapi": api["openapi"],
            "info": api["info"],
            "paths": {route: api["paths"][route]},
        }
        project = post("/api/projects", json={"name": "Самопроверка", "environment": "selfcheck"})
        base = "/api/projects/" + project["id"]
        spec = post(
            base + "/specifications",
            files={"file": ("health.json", json.dumps(doc), "application/json")},
        )
        run = post(base + "/runs", json={"specification_id": spec["id"], "offline": True})
        path = "/api/runs/" + run["id"]
        print("Запуск", path)
        with client.stream(
            "GET", path + "/events", headers={"Accept": "text/event-stream"}
        ) as stream:
            stream.raise_for_status()
            for line in stream.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                print(event["sequence"], event["stage"], event["message"])
                if event["type"] != "waiting_for_approval":
                    continue
                approval = {"stage": event["stage"]}
                if event["stage"] == "PLANNING":
                    print("Требований", len(get(path + "/requirements")["requirements"]))
                else:
                    plan = get(path + "/scenarios")
                    ids = []
                    for case in plan["scenarios"]:
                        if len(case["steps"]) != 1 or case["id"] not in plan["eligible_ids"]:
                            continue
                        step = case["steps"][0]
                        if (
                            step["kind"] == "http"
                            and step["service"] == "platform"
                            and step["method"] == "GET"
                            and step["path"] == route
                            and step["expected_status"] == 200
                        ):
                            ids.append(case["id"])
                    if len(ids) != 1:
                        post(path + "/cancel")
                        raise RuntimeError("Не удалось однозначно выбрать проверку состояния")
                    approval["scenario_ids"] = ids
                post(path + "/approve", json=approval)
        result = get(path)
        if result["state"] != "COMPLETED":
            raise RuntimeError(result["state"])
        output = Path("reports") / run["id"]
        output.mkdir(parents=True, exist_ok=True)
        for fmt, link in result["artifacts"].items():
            ext = {"json": "json", "markdown": "md", "junit": "xml"}[fmt]
            (output / f"report.{ext}").write_bytes(client.get(link).raise_for_status().content)
        print("Отчёты", output)
        print("Проверки", get(path + "/reports")["counts"])
        if not any(r["status"] == "PASSED" for r in get(path + "/results")):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
