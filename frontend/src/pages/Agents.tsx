import { useQuery } from '@tanstack/react-query'
import { Bot, Settings2 } from 'lucide-react'
import { api } from '@/lib/api'
import { useCurrentRun } from '@/lib/workspace'
import type { Agents as Registry, Run, RunEvent } from '@/lib/types'
import { useEvents } from '@/lib/events'
import { ms, short } from '@/lib/utils'
import { Heading, Failure, Loading } from '@/components/common'
import { Events } from './Runs'

const roles: Record<string, string> = {
  RequirementsAgent: 'Извлекает требования из OpenAPI.',
  AnalysisValidator: 'Проверяет источники и достоверность требований.',
  TestPlannerAgent: 'Составляет план и связывает сценарии с требованиями.',
  ExecutionAgent: 'Выполняет разрешённые шаги сценариев.',
  DataIntegrityAgent: 'Проверяет состояние данных в PostgreSQL.',
  FailureAnalysisAgent: 'Анализирует причины сбоев и нарушений.',
  ReportingAgent: 'Собирает статистику и формирует отчёты.',
}
function Catalog({
  registry,
  events = [],
  run,
}: {
  registry: Registry
  events?: RunEvent[]
  run?: Run
}) {
  return (
    <section className="panel">
      {[...registry.hybrid, ...registry.deterministic].map((name) => {
        const hybrid = registry.hybrid.includes(name)
        const list = events.filter((e) => e.component === name)
        const calls = list.filter((e) => e.type === 'agent_call')
        const end = list.find((e) => e.type === 'stage_completed')
        const starts = list.filter((e) => e.type === 'stage_started')
        const Icon = hybrid ? Bot : Settings2
        return (
          <div key={name} className="agent">
            <span className="tile">
              <Icon size={19} />
            </span>
            <div>
              <h3>{name}</h3>
              <p className="muted">{roles[name]}</p>
            </div>
            <div>
              <span>{hybrid ? 'Гибридный' : 'Детерминированный'}</span>
              {hybrid && (
                <small className="block">
                  {run?.offline ? 'Модель отключена' : registry.provider + ' · ' + registry.model}
                </small>
              )}
            </div>
            <div>
              {!run ? (
                'Запуск не выбран'
              ) : !list.length ? (
                <span className="muted">Нет отдельных событий</span>
              ) : (
                <>
                  {!!starts.length && <p>Начато этапов · {starts.length}</p>}
                  {end && <small>Время этапа · {ms(end.duration_ms)}</small>}
                  {hybrid && <p>Вызовы модели · {calls.length}</p>}
                  {list
                    .filter((e) => e.type === 'error')
                    .map((e) => (
                      <p key={e.sequence} className="bad">
                        {e.message}
                      </p>
                    ))}
                </>
              )}
            </div>
          </div>
        )
      })}
    </section>
  )
}
function Activity({ run, registry }: { run: Run; registry: Registry }) {
  const { events, error, connection } = useEvents(run)
  const calls = events.filter((e) =>
    ['stage_started', 'stage_completed', 'agent_call', 'error'].includes(e.type),
  )
  return (
    <>
      <div className="row flex-wrap">
        <h2>Запуск #{short(run.id)}</h2>
        <span className="muted">{connection}</span>
      </div>
      <Failure error={error} />
      {run.errors.map((e, i) => (
        <div className="notice danger" key={i}>
          {e}
        </div>
      ))}
      <Catalog registry={registry} run={run} events={calls} />
      <section className="panel">
        <div className="panel-title">
          <h2>Этапы и вызовы модели</h2>
          <span className="counter">{calls.length}</span>
        </div>
        <Events events={calls} />
      </section>
    </>
  )
}
export function Agents() {
  const registry = useQuery({ queryKey: ['agents'], queryFn: api.agents })
  const run = useCurrentRun()
  return (
    <>
      <Heading title="Агенты" subtitle={registry.data?.framework} />
      <Failure error={registry.error} retry={() => void registry.refetch()} />
      <Failure error={run.error} retry={() => void run.refetch()} />
      {registry.isPending ? (
        <Loading />
      ) : (
        registry.data &&
        (run.data ? (
          <Activity key={run.data.id} registry={registry.data} run={run.data} />
        ) : (
          <Catalog registry={registry.data} />
        ))
      )}
    </>
  )
}
