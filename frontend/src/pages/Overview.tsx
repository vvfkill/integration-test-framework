import { Summary } from '@/components/Summary'
import { NewRun } from '@/components/NewRun'
import { useQueries } from '@tanstack/react-query'
import { FolderKanban, PlayCircle, CheckCircle2, CircleX, Ban, Activity } from 'lucide-react'
import { api } from '@/lib/api'
import { useWorkspace } from '@/lib/workspace'
import { terminal } from '@/lib/types'
import { Heading, Failure } from '@/components/common'
import { ProjectButton } from './Projects'
import { RunTable } from '@/components/RunTable'
import { Link } from 'react-router-dom'
export function Overview() {
  const { projects, runs } = useWorkspace()
  const available = runs.filter((r) => r.artifacts.json)
  const reports = useQueries({
    queries: available.map((r) => ({
      queryKey: ['report', r.id],
      queryFn: () => api.report(r.id),
      staleTime: Infinity,
    })),
  })
  const ready = reports.length > 0 && reports.every((q) => q.data)
  const sum = (...keys: ('PASSED' | 'FAILED' | 'ERROR' | 'BLOCKED')[]) =>
    ready ? reports.reduce((a, r) => a + keys.reduce((b, k) => b + r.data!.counts[k], 0), 0) : '—'
  const active = runs.filter((r) => !terminal(r))
  const metrics = [
    ['Проекты', projects.length, FolderKanban, ''],
    ['Запуски', runs.length, PlayCircle, ''],
    ['Успешные', sum('PASSED'), CheckCircle2, 'good'],
    ['Неуспешные', sum('FAILED', 'ERROR'), CircleX, 'bad'],
    ['Заблокированы', sum('BLOCKED'), Ban, 'warn'],
  ] as const
  return (
    <>
      <Heading
        title="Обзор"
        subtitle="Все проекты и запуски · Итоги сценариев по всем доступным отчётам"
      >
        {projects.length > 0 && <NewRun />}
      </Heading>
      <div className="metrics">
        {metrics.map(([label, value, Icon, tone]) => (
          <div key={label} className="metric panel">
            <div className="row">
              <span>{label}</span>
              <Icon size={19} className={tone} />
            </div>
            <b>{value}</b>
          </div>
        ))}
      </div>
      <Failure error={reports.find((q) => q.error)?.error ?? null} />
      {reports[0]?.data && (
        <div className="stack gap-3">
          <h2>
            Последний отчёт{' '}
            <small>
              {' '}
              · {reports[0].data.system} · {reports[0].data.environment}
            </small>
          </h2>
          <Summary overview run={available[0]} report={reports[0].data} />
        </div>
      )}
      {!projects.length ? (
        <section className="panel kickoff">
          <div>
            <h2>Начните с первого проекта</h2>
            <p className="muted mt-2 mb-5">
              Выберите окружение, загрузите спецификацию OpenAPI и подтвердите сценарии для проверки.
            </p>
            <ProjectButton />
          </div>
          <svg viewBox="0 0 310 160" fill="none" aria-hidden="true">
            <defs>
              <pattern id="dots" width="12" height="12" patternUnits="userSpaceOnUse">
                <circle cx="6" cy="6" r="1.1" fill="#c6cef7" />
              </pattern>
            </defs>
            <rect width="310" height="160" fill="url(#dots)" />
            <path stroke="#8999eb" strokeWidth="2" strokeDasharray="4 4" d="M66 51h86v60h99" />
            <g strokeWidth="1.5" stroke="#a8b5ed" fill="#fff">
              <rect x="28" y="25" width="67" height="55" rx="10" />
              <rect x="118" y="51" width="70" height="59" rx="11" fill="#e1e6ff" />
              <rect x="214" y="83" width="65" height="55" rx="10" />
            </g>
            <path
              stroke="#5263d9"
              strokeWidth="2.4"
              strokeLinecap="round"
              strokeLinejoin="round"
              d="m55 44-9 8 9 8m12-16 9 8-9 8m-3-20-6 24m78 7 17-9 17 9-17 9zM136 79l17 9 17-9m-34 8 17 9 17-9"
            />
            <circle cx="247" cy="110" r="14" fill="#4556d8" />
            <path
              d="m240 110 5 5 9-10"
              stroke="white"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </section>
      ) : (
        <section className="panel">
          <div className="panel-title">
            <h2>Активные запуски</h2>
            <span className="counter">{active.length}</span>
          </div>
          {!active.length && (
            <div className="actions muted px-5 pb-5">
              <Activity size={17} />
              Нет активных запусков
            </div>
          )}
          {active.length > 0 && <RunTable runs={active} />}
        </section>
      )}
      <section className="panel">
        <div className="panel-title justify-between">
          <h2>Последние запуски</h2>
          {!!runs.length && <Link to="/runs">Все запуски</Link>}
        </div>
        <RunTable runs={runs.slice(0, 5)} />
      </section>
    </>
  )
}
