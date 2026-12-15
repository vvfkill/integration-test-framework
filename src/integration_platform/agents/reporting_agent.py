import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path

from ..config import Settings
from ..models import Model, Requirements, ScenarioResult, Status, Text
from ..scenarios import Plan
from ..security import redact
from .failure_analysis_agent import Diagnosis, FailureAnalysisAgent
from .llm import Advisor, qwen


class Commentary(Model):
    explanation: Text


class Report(Model):
    system: str
    environment: str
    started_at: datetime
    duration_ms: float
    planned: int
    executed: int
    counts: dict[str, int]
    verified: int
    covered: list[str]
    uncovered: list[str]
    coverage_percent: float | None
    results: list[ScenarioResult]
    diagnostics: list[Diagnosis]
    limitations: list[str]
    explanation: str | None = None

    def markdown(self):
        def clean(text):
            return escape(text).replace("|", "&#124;").replace("\n", " ").replace("!", "&#33;")

        percent = f" ({self.coverage_percent:g}%)" if self.coverage_percent is not None else ""
        lines = [
            f"# {clean(self.system)} · {clean(self.environment)}",
            "",
            f"{self.started_at.isoformat()} · {self.duration_ms:.1f} мс · запланировано {self.planned} · выполнено {self.executed}",
            "",
            " · ".join(f"**{key}** {value}" for key, value in self.counts.items()),
            "",
            f"Покрытие подтверждённых требований **{len(self.covered)}/{self.verified}**{percent}",
            "",
        ]
        blocked_refs = {
            f"#/results/{i}/steps/{j}"
            for i, r in enumerate(self.results)
            for j, s in enumerate(r.steps)
            if s.status == Status.BLOCKED
        }
        failures = [d for d in self.diagnostics if d.evidence not in blocked_refs]
        if failures:
            lines.extend(["## Нарушения и ошибки", ""])
        for d in failures:
            lines.extend(
                [
                    f"### {d.category} · `{d.evidence}`",
                    "",
                    clean(d.observation),
                    "",
                    "Гипотезы — " + clean(", ".join(d.hypotheses)),
                    "",
                    clean(d.recommendation),
                    "",
                ]
            )
            if d.sources:
                lines.extend(["Источники — " + clean(", ".join(d.sources)), ""])
            if d.related:
                lines.extend(["Связанные проверки — " + ", ".join(d.related), ""])
        if self.explanation:
            lines.extend(["## Комментарий модели", "", clean(self.explanation), ""])
        lines.extend(
            ["## Результаты", "", "| Сценарий | Статус | мс | Причина |", "|---|---|---:|---|"]
        )
        for result in self.results:
            reason = " · ".join(s.message for s in result.steps if s.message)
            lines.append(
                f"| {clean(result.name)} | {result.status} | {result.duration_ms:.1f} | {clean(reason)} |"
            )
        lines.extend(["", "## Проверки", ""])
        for i, result in enumerate(self.results):
            for j, step in enumerate(result.steps):
                if step.actual is None and step.expected is None:
                    continue
                lines.extend(
                    [
                        f"### {clean(result.name)} · шаг {step.step}",
                        "",
                        f"`#/results/{i}/steps/{j}` · {clean(step.operation)} · {step.status} · {step.duration_ms:.1f} мс",
                        "",
                    ]
                )
                for label, value in [("Ожидалось", step.expected), ("Получено", step.actual)]:
                    data = json.dumps(value, ensure_ascii=False, indent=2)
                    lines.extend(
                        [
                            "<details><summary>" + label + "</summary>",
                            "",
                            "<pre>" + escape(data, quote=False) + "</pre>",
                            "",
                            "</details>",
                            "",
                        ]
                    )
        blocked = {d.recommendation for d in self.diagnostics if d.evidence in blocked_refs}
        lines.extend(["## Ограничения и рекомендации", ""])
        lines.extend("- " + clean(s) for s in self.limitations + sorted(blocked))
        return "\n".join(lines) + "\n"

    def junit(self):
        root = ET.Element(
            "testsuite",
            name=self.system,
            tests=str(self.planned),
            time=str(self.duration_ms / 1000),
            failures=str(self.counts["FAILED"]),
            errors=str(self.counts["ERROR"]),
            skipped=str(self.counts["BLOCKED"] + self.counts["SKIPPED"]),
            timestamp=self.started_at.isoformat(),
        )
        props = ET.SubElement(root, "properties")
        for name, value in self.model_dump(mode="json", exclude={"results", "diagnostics"}).items():
            ET.SubElement(props, "property", name=name, value=str(value))
        for i, result in enumerate(self.results):
            case = ET.SubElement(
                root,
                "testcase",
                name=result.name,
                classname=self.system,
                time=str(result.duration_ms / 1000),
            )
            tag = {
                Status.FAILED: "failure",
                Status.ERROR: "error",
                Status.BLOCKED: "skipped",
                Status.SKIPPED: "skipped",
            }.get(result.status)
            if tag:
                reason = " · ".join(s.message for s in result.steps if s.message)
                details = [
                    d.model_dump()
                    for d in self.diagnostics
                    if d.evidence.startswith(f"#/results/{i}/")
                ]
                ET.SubElement(
                    case, tag, type=result.status.value, message=reason or result.status.value
                ).text = json.dumps(details, ensure_ascii=False)
            ET.SubElement(case, "system-out").text = result.model_dump_json()
        return re.sub(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", ET.tostring(root, encoding="unicode")
        )

    def write(self, directory):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        self.save(path / "report.json")
        (path / "report.md").write_text(self.markdown(), encoding="utf-8")
        (path / "junit.xml").write_text(self.junit(), encoding="utf-8")


def exercised(assertion, step):
    """Исключить из покрытия отсутствующие поля и элементы пустых массивов."""
    if assertion is None:
        return step.status == Status.PASSED
    if assertion.context != "response" or assertion.constraint == "status_code":
        return True
    if (
        step.status != Status.PASSED
        or not isinstance(step.actual, dict)
        or not step.actual.get("is_json")
    ):
        return False
    values = [step.actual["json"]]
    for token in assertion.property.removeprefix("$response").replace("[]", ".[]").split("."):
        if not token:
            continue
        if token == "[]":
            values = [item for v in values if isinstance(v, list) for item in v]
        else:
            values = [v[token] for v in values if isinstance(v, dict) and token in v]
    return bool(values)


class ReportingAgent:
    def __init__(self, advisor: Advisor | None = qwen):
        self.advisor = advisor

    async def report(
        self,
        config: Settings,
        model: Requirements,
        plan: Plan,
        results: list[ScenarioResult],
        started_at: datetime,
        duration_ms: float,
        *,
        diagnostics: list[Diagnosis] | None = None,
    ) -> Report:
        if [r.id for r in results] != [s.id for s in plan.scenarios]:
            raise ValueError("Результаты не соответствуют плану")
        verified = {r.id: r for r in model.verified}
        covered = set()
        for result in results:
            for step in result.steps:
                if step.status not in (Status.PASSED, Status.FAILED):
                    continue
                for key in step.requirements:
                    if key not in verified:
                        continue
                    a = verified[key].assertion
                    if exercised(a, step):
                        covered.add(key)
        counts = Counter(r.status for r in results)
        if diagnostics is None:
            diagnostics = FailureAnalysisAgent().analyze(plan, model, results)
        report = Report(
            system=config.system,
            environment=config.environment,
            started_at=started_at,
            duration_ms=duration_ms,
            planned=len(plan.scenarios),
            executed=sum(
                any(s.status in (Status.PASSED, Status.FAILED, Status.ERROR) for s in r.steps)
                for r in results
            ),
            counts={status.value: counts[status] for status in Status},
            verified=len(verified),
            covered=sorted(covered),
            uncovered=sorted(verified.keys() - covered),
            coverage_percent=round(100 * len(covered) / len(verified), 2) if verified else None,
            results=results,
            diagnostics=diagnostics,
            limitations=list(
                dict.fromkeys(
                    plan.limitations
                    + [issue for r in results for issue in r.limitations]
                    + [s.message for r in results for s in r.steps if s.status == Status.BLOCKED]
                )
            ),
        )
        if self.advisor and diagnostics:
            try:
                raw = await self.advisor(
                    "ReportingAgent",
                    'Кратко обобщи направления диагностики без чисел и вердиктов. Ответ {"explanation":"..."}.',
                    {"categories": sorted({d.category.value for d in diagnostics})},
                    schema=Commentary,
                )
                report.explanation = Commentary.model_validate_json(raw).explanation
            except Exception:  # noqa: BLE001 - изолируем сбои внешних обработчиков
                report.limitations.append("Комментарий модели недоступен")
        return Report.model_validate(redact(report.model_dump(mode="json")))
