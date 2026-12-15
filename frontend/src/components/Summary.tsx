import { lazy, Suspense } from 'react'
import { Link } from 'react-router-dom'
import type { Report, Run } from '@/lib/types'
import { contextURL } from '@/lib/workspace'
import { short } from '@/lib/utils'
import { Loading } from './common'
const Distribution = lazy(() => import('./Distribution'))
export function Summary({
  report,
  run,
  overview = false,
}: {
  report: Report
  run: Run
  overview?: boolean
}) {
  const value = report.coverage_percent
  return (
    <div className="pair summary">
      <section className="panel pad stack">
        <div className="row flex-wrap">
          <h2>Результаты сценариев</h2>
          {overview && (
            <Link to={contextURL('/reports', run.project_id, run.id)}>Отчёт #{short(run.id)}</Link>
          )}
        </div>
        <Suspense fallback={<Loading />}>
          <Distribution counts={report.counts} />
        </Suspense>
      </section>
      <section className="panel pad stack">
        <div className="row flex-wrap">
          <h2>Покрытие требований</h2>
          <Link to={contextURL('/requirements', run.project_id, run.id)}>К требованиям</Link>
        </div>
        <div className="coverage">
          <b>{value === null ? 'Нет оценки' : value.toLocaleString('ru-RU') + '%'}</b>
          {value !== null && <progress value={value} max={100} aria-label="Покрытие требований" />}
          <div className="row flex-wrap">
            <span>Покрыто из подтверждённых</span>
            <strong>
              {report.covered.length} из {report.verified}
            </strong>
          </div>
          <div className="row flex-wrap">
            <span>Осталось без покрытия</span>
            <strong>{report.uncovered.length}</strong>
          </div>
        </div>
      </section>
    </div>
  )
}
