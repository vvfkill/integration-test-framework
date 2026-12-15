import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Check, Square, Clock3, Radio, LoaderCircle, ClipboardList } from 'lucide-react'
import { ApiError, api, cache, updateRun } from '@/lib/api'
import { useEvents } from '@/lib/events'
import { contextURL, useWorkspace } from '@/lib/workspace'
import { date, short, ms } from '@/lib/utils'
import { stages, terminal, type Run, type RunEvent, type Result, type Stage } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Heading, Empty, Failure, Loading, Badge, Modal, Json, SearchBox } from '@/components/common'
import { RunContext } from '@/components/RunContext'
import { RunTable } from '@/components/RunTable'
import { NewRun } from '@/components/NewRun'
import { RequirementsPanel, ScenariosPanel } from './Analysis'

export function Runs() {
  const { runs, projects, selected } = useWorkspace()
  const [search, setSearch] = useState('')
  const [state, setState] = useState('')
  const list = runs.filter(
    (r) =>
      (!selected || r.project_id === selected) &&
      (!state || r.state === state) &&
      [r.id, r.environment, projects.find((p) => p.id === r.project_id)?.name]
        .join(' ')
        .toLowerCase()
        .includes(search.toLowerCase()),
  )
  return (
    <>
      <Heading title="Запуски тестирования" subtitle="История и состояние процессов тестирования">
        <NewRun />
      </Heading>
      <section className="panel">
        <div className="panel-title justify-between flex-wrap">
          <h2>
            Запуски <span className="counter">{list.length}</span>
          </h2>
          <div className="filters">
            <SearchBox value={search} onChange={setSearch} placeholder="Проект, окружение или ID" />
            <select
              aria-label="Состояние запуска"
              value={state}
              onChange={(e) => setState(e.target.value)}
            >
              <option value="">Все состояния</option>
              {Object.entries({
                CREATED: 'Созданы',
                RUNNING: 'Выполняются',
                WAITING_FOR_APPROVAL: 'Ждут подтверждения',
                COMPLETED: 'Завершены',
                FAILED: 'Сбой',
                CANCELLED: 'Отменены',
              }).map(([v, l]) => (
                <option value={v} key={v}>
                  {l}
                </option>
              ))}
            </select>
          </div>
        </div>
        {!list.length && (search || state) ? <Empty title="Совпадений нет" /> : <RunTable runs={list} />}
      </section>
    </>
  )
}
function Cancel({ run }: { run: Run }) {
  const [open, setOpen] = useState(false)
  const cancel = useMutation({
    mutationKey: ['transition', run.id],
    mutationFn: () => api.cancel(run.id),
    onSuccess: updateRun,
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409) setOpen(false)
      void cache.invalidateQueries({ queryKey: ['run', run.id] })
    },
  })
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Square />
        Отменить запуск
      </Button>
      {open && (
        <Modal title="Отменить запуск?" onClose={() => setOpen(false)}>
          <p>Обработка будет остановлена. Запросы, уже принятые сервисом, могут изменить данные.</p>
          <Failure
            error={cancel.error instanceof ApiError && cancel.error.status === 409 ? null : cancel.error}
          />
          <div className="actions justify-end">
            <Button variant="outline" onClick={() => setOpen(false)}>
              Продолжить работу
            </Button>
            <Button variant="destructive" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              Подтвердить отмену
            </Button>
          </div>
        </Modal>
      )}
    </>
  )
}
function Progress({ run }: { run: Run }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (!run.finished_at) {
      const timer = setInterval(() => setNow(Date.now()), 1000)
      return () => clearInterval(timer)
    }
  }, [run.finished_at])
  const keys = Object.keys(stages) as Stage[]
  return (
    <section className="panel pad stack">
      <div className="row flex-wrap">
        <div className="actions">
          <Badge value={run.state} />
          <span className="text-sm">
            {run.mode === 'automatic' ? 'Автоматический' : 'Пошаговый'} ·{' '}
            {run.offline ? 'Без LLM' : 'С LLM'}
          </span>
        </div>
        <div className="actions text-sm muted">
          <Clock3 size={16} />
          {date(run.started_at)} — {date(run.finished_at)} ·{' '}
          {ms(
            Math.max(
              0,
              (run.finished_at ? Date.parse(run.finished_at) : now) - Date.parse(run.started_at),
            ),
          )}
        </div>
      </div>
      <ol className="progress">
        {keys.map((stage, i) => {
          const completed = run.calls.some((e) => e.type === 'stage_completed' && e.stage === stage)
          const current = run.stage === stage && !completed
          return (
            <li
              key={stage}
              className={completed ? 'done' : current ? 'current' : ''}
              aria-current={current ? 'step' : undefined}
            >
              <b>
                {completed ? (
                  <Check size={16} />
                ) : current && run.state === 'RUNNING' ? (
                  <LoaderCircle className="animate-spin" size={16} />
                ) : (
                  i + 1
                )}
              </b>
              {stages[stage]}
            </li>
          )
        })}
      </ol>
      {run.errors.map((e, i) => (
        <div className="notice danger" key={i}>
          {e}
        </div>
      ))}
    </section>
  )
}
export function Events({ events }: { events: RunEvent[] }) {
  return events.length ? (
    <div className="scroll log">
      <table>
        <thead>
          <tr>
            <th>№</th>
            <th>Время</th>
            <th>Компонент</th>
            <th>Этап</th>
            <th>Событие</th>
            <th>Время работы</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e) => (
            <tr key={e.sequence}>
              <td>{e.sequence}</td>
              <td>
                <code>{new Date(e.timestamp).toLocaleTimeString('ru-RU')}</code>
              </td>
              <td>
                <code>{e.component}</code>
              </td>
              <td>{stages[e.stage]}</td>
              <td className={e.type === 'error' ? 'bad' : ''}>
                {e.message}
                {e.scenario_id && <small className="block">{e.scenario_id}</small>}
              </td>
              <td>{ms(e.duration_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <Empty title="Пока нет событий" />
  )
}
export function Results({ data }: { data: Result[] }) {
  if (!data.length) return <Empty title="Результатов пока нет" icon={ClipboardList} />
  return (
    <>
      {data.map((r) => (
        <details key={r.id} className="expand">
          <summary>
            <span className="case-title">
              <strong>
                {r.name} <small> · {ms(r.duration_ms)}</small>
              </strong>
              <Badge value={r.status}>{r.status}</Badge>
            </span>
          </summary>
          <div className="expand-body">
            <code>{r.id}</code>
            {r.limitations.map((l, i) => (
              <p key={i}>{l}</p>
            ))}
            {r.steps.map((s) => (
              <div key={s.step} className="stack gap-2">
                <div className="actions">
                  <Badge value={s.status}>{s.status}</Badge>
                  <code>{s.operation}</code>
                  <small>{ms(s.duration_ms)}</small>
                </div>
                {s.message && <p>{s.message}</p>}
                <div className="pair">
                  <div>
                    <strong>Ожидалось</strong>
                    <Json value={s.expected} />
                  </div>
                  <div>
                    <strong>Получено</strong>
                    <Json value={s.actual} />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </details>
      ))}
    </>
  )
}
function Monitor({ run }: { run: Run }) {
  const { projects } = useWorkspace()
  const { events, connection, error } = useEvents(run)
  const [tab, setTab] = useState(terminal(run) ? 'Результаты' : 'События')
  const results = useQuery({
    queryKey: ['results', run.id],
    queryFn: () => api.results(run.id),
    refetchInterval: terminal(run) ? false : 4000,
  })
  const waiting = run.state === 'WAITING_FOR_APPROVAL'
  const url = (page: string) => contextURL(page, run.project_id, run.id)
  useEffect(() => {
    if (terminal(run)) {
      setTab('Результаты')
      void results.refetch()
    }
  }, [run.state])
  return (
    <>
      <Heading
        title={'Запуск #' + short(run.id)}
        subtitle={
          <>
            <Link to={'/projects/' + run.project_id}>
              {projects.find((p) => p.id === run.project_id)?.name}
            </Link>{' '}
            · {run.environment} · Версия {short(run.specification_id)}
          </>
        }
      >
        {!terminal(run) ? <Cancel run={run} /> : <NewRun />}
        {run.artifacts.json && (
          <Button asChild>
            <Link to={url('/reports')}>Открыть отчёт</Link>
          </Button>
        )}
      </Heading>
      <Progress run={run} />
      {waiting && run.stage === 'PLANNING' && <RequirementsPanel run={run} />}
      {waiting && run.stage === 'EXECUTION' && <ScenariosPanel run={run} />}
      <section className="panel">
        <div className="tabs">
          <div>
            {['События', 'Вызовы агентов', 'Результаты'].map((t) => (
              <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>
                {t}{' '}
                <span className="counter">
                  {t === 'События'
                    ? events.length
                    : t === 'Вызовы агентов'
                      ? run.calls.length
                      : (results.data?.length ?? '—')}
                </span>
              </button>
            ))}
          </div>
          <span className="actions text-sm muted">
            <Radio size={16} />
            {connection}
          </span>
        </div>
        <Failure error={error} />
        {tab === 'Результаты' ? (
          results.error ? (
            <Failure error={results.error} retry={() => void results.refetch()} />
          ) : results.data ? (
            <Results data={results.data} />
          ) : (
            <Loading />
          )
        ) : (
          <Events events={tab === 'События' ? events : run.calls} />
        )}
      </section>
      <div className="actions text-sm">
        <Link to={url('/requirements')}>Требования</Link>
        <Link to={url('/scenarios')}>Сценарии</Link>
        <Link to={url('/integrity')}>Целостность данных</Link>
        <Link to={url('/agents')}>Агенты</Link>
      </div>
    </>
  )
}
export function RunPage() {
  return <RunContext>{(run) => <Monitor run={run} />}</RunContext>
}
