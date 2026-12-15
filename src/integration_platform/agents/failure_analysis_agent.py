from ..models import Category, Model, Requirements, ScenarioResult, Status
from ..scenarios import HttpStep, Plan


class Diagnosis(Model):
    evidence: str
    category: Category
    observation: str
    hypotheses: list[str]
    related: list[str]
    recommendation: str
    sources: list[str]


GUIDANCE = {
    Category.API: (
        "Реализация или версия API расходится с контрактом",
        "Сопоставьте ответ и схему развёрнутой версии API",
    ),
    Category.DATA: (
        "Запись не сохранилась или реплика отстаёт",
        "Проверьте транзакцию, ключ сопоставления и задержку репликации",
    ),
    Category.SERVICE: (
        "Данные не дошли до следующего сервиса",
        "Сопоставьте идентификаторы операций и трассировку сервисов",
    ),
    Category.CONFIG: (
        "Отсутствует настройка окружения",
        "Проверьте сервисы, режим запуска, правила и роль БД",
    ),
    Category.INFRA: (
        "Сбой сети или недоступность сервиса",
        "Проверьте доступность зависимостей и тайм-ауты",
    ),
    Category.SCENARIO: (
        "Неполные фикстуры или неверное сопоставление шагов",
        "Проверьте входные данные, указатели и ожидаемые результаты",
    ),
    Category.UNKNOWN: ("Недостаточно данных", "Соберите трассировку операции"),
}


class FailureAnalysisAgent:
    def analyze(
        self, plan: Plan, model: Requirements, results: list[ScenarioResult]
    ) -> list[Diagnosis]:
        scenarios = {s.id: s for s in plan.scenarios}
        sources = {r.id: r.source_pointer for r in model.verified}
        failures = [
            (r, s, f"#/results/{i}/steps/{j}")
            for i, r in enumerate(results)
            for j, s in enumerate(r.steps)
            if s.status in (Status.FAILED, Status.ERROR, Status.BLOCKED)
        ]
        diagnoses = []
        for result, step, ref in failures:
            scenario = scenarios[result.id]
            category = step.category or Category.UNKNOWN
            services = {a.service for a in scenario.steps[: step.step] if isinstance(a, HttpStep)}
            hypotheses = []
            if len(services) > 1 and category == Category.API:
                hypotheses.append(GUIDANCE[Category.SERVICE][0])
                if isinstance(step.actual, dict) and step.actual.get("status") in (502, 504):
                    category = Category.SERVICE
            hypothesis, recommendation = GUIDANCE[category]
            if hypothesis not in hypotheses:
                hypotheses.append(hypothesis)
            related = [
                other
                for r, s, other in failures
                if other != ref
                and (
                    r.id == result.id
                    or (s.operation == step.operation and s.message == step.message)
                    or set(s.requirements).intersection(step.requirements)
                )
            ]
            message = step.message or "Причина не определена"
            linked = step.requirements or scenario.requirements
            if isinstance(step.actual, dict) and "violation" in step.actual:
                violation = step.actual["violation"]
                linked = [
                    r.id
                    for r in model.verified
                    if r.id in linked
                    and r.assertion
                    and r.assertion.property == violation["property"]
                    and r.assertion.constraint == violation["constraint"]
                ] or linked
            if (
                isinstance(step.actual, dict)
                and "status" in step.actual
                and isinstance(step.expected, dict)
                and step.actual["status"] != step.expected.get("status")
            ):
                message += f" · ожидался HTTP {step.expected.get('status')}, получен {step.actual['status']}"
            diagnoses.append(
                Diagnosis(
                    evidence=ref,
                    category=category,
                    observation=message,
                    hypotheses=hypotheses,
                    related=related,
                    recommendation=recommendation,
                    sources=sorted({sources[key] for key in linked if key in sources}),
                )
            )
        return diagnoses
