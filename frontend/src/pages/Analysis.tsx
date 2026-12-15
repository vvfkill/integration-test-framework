import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Braces, ClipboardCheck, ShieldAlert, FileSearch, Play, SquareTerminal } from 'lucide-react'
import { ApiError, api, cache, updateRun } from '@/lib/api'
import { contextURL, runURL } from '@/lib/workspace'
import { short } from '@/lib/utils'
import type { Approval, Plan, Run, Scenario, Requirement } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Badge, Heading, Empty, Json, Failure, Loading, Notes, SearchBox } from '@/components/common'
import { RunContext } from '@/components/RunContext'

function useApprove(run: Run) {
  const navigate = useNavigate()
  return useMutation({
    mutationKey: ['transition', run.id],
    mutationFn: (approval: Approval) => api.approve(run.id, approval),
    onSuccess(data) {
      updateRun(data)
      navigate(runURL(data))
    },
    onError() {
      void cache.invalidateQueries({ queryKey: ['run', run.id] })
    },
  })
}
export function AnalysisPage() {
  return <RunContext>{(r) => <RequirementsPanel run={r} />}</RunContext>
}
export function ScenariosPage() {
  return <RunContext>{(r) => <ScenariosPanel run={r} />}</RunContext>
}

const kinds: Record<Requirement['kind'], string> = {
  technical: 'Технические',
  business: 'Бизнес-требования',
  ambiguity: 'Неоднозначности',
  assumption: 'Предположения',
  question: 'Вопросы для уточнения',
}
export function RequirementsPanel({ run }: { run: Run }) {
  const waiting = run.stage === 'PLANNING' && run.state === 'WAITING_FOR_APPROVAL'
  const approve = useApprove(run)
  const [params] = useSearchParams()
  const [search, setSearch] = useState(params.get('q') ?? '')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const [raw, setRaw] = useState(false)
  const ready = run.stage !== 'ANALYSIS'
  const analysis = useQuery({
    queryKey: ['requirements', run.id],
    queryFn: () => api.requirements(run.id),
    enabled: ready,
    staleTime: Infinity,
  })
  const data = analysis.data
  if (!ready) return <Pending run={run} title="Результат анализа ещё недоступен" />
  if (analysis.error) return <Failure error={analysis.error} retry={() => void analysis.refetch()} />
  if (!data) return <Loading />
  const filtered = data.requirements.filter(
    (r) =>
      (!category || category === r.kind) &&
      (!status || status === r.status) &&
      [r.id, r.description, r.method, r.endpoint, r.source_pointer]
        .join(' ')
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  )
  return (
    <>
      <Heading
        title="Анализ требований"
        subtitle={<Link to={runURL(run)}>Запуск #{short(run.id)}</Link>}
      >
        <Button variant="outline" onClick={() => setRaw(!raw)}>
          <Braces />
          {raw ? 'Вернуться к анализу' : 'Исходный JSON'}
        </Button>
        {waiting && (
          <Button disabled={approve.isPending} onClick={() => approve.mutate({ stage: 'PLANNING' })}>
            <ClipboardCheck />
            Подтвердить планирование
          </Button>
        )}
      </Heading>
      <Failure
        error={approve.error instanceof ApiError && approve.error.status === 409 ? null : approve.error}
      />
      {raw ? (
        <Json value={data} />
      ) : (
        <>
          <section className="panel">
            <div className="pad">
              <div className="row flex-wrap">
                <h2>
                  {String(data.api.title)} <small>v{String(data.api.version)}</small>
                </h2>
                <code>OpenAPI {String(data.api.openapi)}</code>
              </div>
              {typeof data.api.description === 'string' && (
                <p className="muted mt-2">{data.api.description}</p>
              )}
              <div className="actions mt-4">
                <span className="muted">
                  Операций <b>{data.operations.length}</b>
                </span>
                <span className="muted">
                  Выводов <b>{data.requirements.length}</b>
                </span>
                {data.incomplete && <Badge value="UNVERIFIED">Неполный анализ</Badge>}
              </div>
            </div>
            {data.operations.map((op) => (
              <details key={op.source_pointer + op.endpoint} className="expand">
                <summary>
                  <span className="method">{op.method}</span> <code>{op.endpoint}</code>{' '}
                  <span className="muted">{op.summary}</span>
                </summary>
                <div className="expand-body">
                  <code>{op.source_pointer}</code>
                  <p>{op.description}</p>
                  <h3>Параметры · {op.parameters.length}</h3>
                  {op.parameters.map((p) => (
                    <div key={p.location + p.name}>
                      <code>
                        {p.location} · {p.name}
                      </code>{' '}
                      {p.required ? 'Обязательный' : 'Необязательный'}
                      <Json value={p.shape} />
                    </div>
                  ))}
                  {op.body != null && (
                    <>
                      <h3>Тело запроса {op.body_required ? 'обязательно' : ''}</h3>
                      <Json value={op.body} />
                    </>
                  )}
                  <h3>Документированные ответы</h3>
                  <Json value={op.responses} />
                  <Notes items={op.limitations} />
                </div>
              </details>
            ))}
          </section>
          <Notes title="Ограничения анализа" items={data.limitations} />
          <section className="panel">
            <div className="panel-title justify-between flex-wrap">
              <h2>
                Требования и выводы <span className="counter">{filtered.length}</span>
              </h2>
              <div className="filters">
                <SearchBox
                  value={search}
                  onChange={setSearch}
                  placeholder="Поиск по тексту, пути или ID"
                />
                <select
                  aria-label="Категория требования"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                >
                  <option value="">Все категории</option>
                  {Object.entries(kinds).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Достоверность"
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                >
                  <option value="">Все статусы</option>
                  {['VERIFIED', 'UNVERIFIED', 'CONTRADICTED'].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </div>
            </div>
            {filtered.length ? (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Требование и источник</th>
                      <th>Операция</th>
                      <th>Достоверность</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((r) => (
                      <tr key={r.id}>
                        <td className="min-w-65">
                          <small>
                            {kinds[r.kind]} · {r.id}
                          </small>
                          <div className="my-1 font-medium">{r.description}</div>
                          <code className="muted">{r.source_pointer}</code>
                          {r.assertion && (
                            <details className="mt-1 text-sm">
                              <summary>Условие проверки</summary>
                              <Json value={r.assertion} />
                            </details>
                          )}
                          {r.limitations.map((l) => (
                            <p key={l}>
                              <small>{l}</small>
                            </p>
                          ))}
                        </td>
                        <td>
                          <code>
                            {r.method} {r.endpoint}
                          </code>
                        </td>
                        <td>
                          <Badge value={r.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="Требования не найдены" icon={FileSearch} />
            )}
          </section>
        </>
      )}
    </>
  )
}
function Pending({ run, title }: { run: Run; title: string }) {
  return (
    <div className="panel">
      <Empty title={title}>
        <Link to={runURL(run)}>Открыть запуск #{short(run.id)}</Link>
      </Empty>
    </div>
  )
}

export function ScenariosPanel({ run }: { run: Run }) {
  const ready = ['EXECUTION', 'DIAGNOSTICS', 'REPORTING'].includes(run.stage)
  const plan = useQuery({
    queryKey: ['scenarios', run.id],
    queryFn: () => api.scenarios(run.id),
    enabled: ready,
    staleTime: Infinity,
  })
  if (!ready) return <Pending run={run} title="План ещё не сформирован" />
  if (plan.error) return <Failure error={plan.error} retry={() => void plan.refetch()} />
  if (!plan.data) return <Loading />
  return <PlanView run={run} plan={plan.data} key={run.id} />
}
function PlanView({ run, plan }: { run: Run; plan: Plan }) {
  const waiting = run.stage === 'EXECUTION' && run.state === 'WAITING_FOR_APPROVAL'
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('')
  const [selected, select] = useState<string[]>([])
  const [remember, setRemember] = useState(false)
  const approve = useApprove(run)
  const eligible = new Set(plan.eligible_ids)
  const ids = selected.filter((id) => eligible.has(id))
  const visible = plan.scenarios.filter(
    (s) =>
      (!filter || (filter === 'available') === eligible.has(s.id)) &&
      [s.id, s.name, s.description].join(' ').toLowerCase().includes(search.toLowerCase()),
  )
  const available = visible.map((s) => s.id).filter((id) => eligible.has(id))
  const all = !!available.length && available.every((id) => ids.includes(id))
  const changes = plan.scenarios.some(
    (s) =>
      ids.includes(s.id) &&
      (s.setup.length ||
        s.cleanup.length ||
        s.steps.some(
          (step) => step.kind === 'http' && !['GET', 'OPTIONS', 'HEAD'].includes(step.method),
        )),
  )
  function toggle(keys: string[], add: boolean) {
    select(add ? [...new Set([...ids, ...keys])] : ids.filter((k) => !keys.includes(k)))
  }
  return (
    <>
      <Heading
        title="Тестовые сценарии"
        subtitle={<Link to={runURL(run)}>Запуск #{short(run.id)}</Link>}
      />
      {waiting && (
        <div className="panel pad stack gap-3">
          <div className="row flex-wrap">
            <div>
              <h2>Подтверждение выполнения</h2>
              <p className="muted mt-1 text-sm">
                Выбрано {ids.length} из {eligible.size} доступных
              </p>
            </div>
            <Button
              disabled={!ids.length || approve.isPending}
              onClick={() => approve.mutate({ stage: 'EXECUTION', scenario_ids: ids, remember })}
            >
              <Play />
              Подтвердить выполнение
            </Button>
          </div>
          {changes && (
            <div className="notice warning">
              <ShieldAlert size={18} />
              Выбранные операции могут изменить данные окружения «{run.environment}». Отмена не
              откатывает изменения.
            </div>
          )}
          <label className="check">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Запомнить разрешение для автоматических запусков
          </label>
          {remember && (
            <div className="notice warning">
              Отдельного API для отзыва разрешений пока нет. Согласие не истекает автоматически.
            </div>
          )}
          <Failure
            error={
              approve.error instanceof ApiError && approve.error.status === 409 ? null : approve.error
            }
          />
        </div>
      )}
      <section className="panel">
        <div className="panel-title justify-between flex-wrap">
          <h2>
            План проверок <span className="counter">{visible.length}</span>
          </h2>
          <div className="filters">
            <SearchBox value={search} onChange={setSearch} placeholder="Найти сценарий" />
            <select aria-label="Доступность" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">Все статусы</option>
              <option value="available">Доступные</option>
              <option value="blocked">Недоступные</option>
            </select>
          </div>
        </div>
        {waiting && (
          <label className="check strip">
            <input
              type="checkbox"
              checked={all}
              disabled={!available.length}
              onChange={(e) => toggle(available, e.target.checked)}
            />
            Выбрать доступные в списке ({available.length})
          </label>
        )}
        {!visible.length && <Empty title="Сценарии не найдены" />}
        {visible.map((s) => (
          <div className="case" key={s.id}>
            {waiting && (
              <input
                type="checkbox"
                disabled={!eligible.has(s.id)}
                checked={ids.includes(s.id)}
                aria-label={'Выбрать ' + s.name}
                onChange={(e) => toggle([s.id], e.target.checked)}
              />
            )}
            <details className="grow min-w-0">
              <summary>
                <span className="case-title">
                  <span>
                    <strong>{s.name}</strong>
                    <small>
                      {s.id} · {s.steps.length} шаг.
                    </small>
                  </span>
                  <Badge value={eligible.has(s.id) ? 'available' : 'BLOCKED'}>
                    {!s.enabled ? 'Отключён' : eligible.has(s.id) ? 'Доступен' : 'Заблокирован'}
                  </Badge>
                </span>
              </summary>
              <ScenarioDetails run={run} scenario={s} />
            </details>
          </div>
        ))}
      </section>
      <Notes items={plan.suggestions} title="Предложения планировщика" />
      <Notes items={plan.limitations} title="Ограничения планирования" />
    </>
  )
}
function ScenarioDetails({ run, scenario: s }: { run: Run; scenario: Scenario }) {
  return (
    <div className="expand-body">
      <p>{s.description}</p>
      {s.limitations.map((l) => (
        <div key={l} className="notice warning">
          {l}
        </div>
      ))}
      <h3>Предусловия</h3>
      <p>{s.preconditions.join(' · ') || 'Не заданы'}</p>
      <h3>Связанные требования</h3>
      <div className="actions">
        {s.requirements.map((id) => (
          <Link
            key={id}
            to={contextURL('/requirements', run.project_id, run.id) + '&q=' + encodeURIComponent(id)}
          >
            <code>{id}</code>
          </Link>
        ))}
        {!s.requirements.length && 'Не указаны'}
      </div>
      <h3>Тестовые данные</h3>
      <Json value={s.data} />
      {s.steps.map((step, i) => (
        <div key={i}>
          <div className="actions mb-2">
            <SquareTerminal size={17} />
            <strong>Шаг {i + 1}</strong>
            <code>{step.kind === 'http' ? step.method + ' ' + step.path : 'SQL · ' + step.rule}</code>
          </div>
          {step.kind === 'http' && (
            <>
              <p>Ожидаемый HTTP-статус · {step.expected_status ?? 'Требуется уточнение'}</p>
              <Json value={step} />
            </>
          )}
        </div>
      ))}
      {!!(s.setup.length + s.cleanup.length) && <Json value={{ setup: s.setup, cleanup: s.cleanup }} />}
    </div>
  )
}
