import { lazy, Suspense, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useMutation } from '@tanstack/react-query'
import { Download, FileChartColumn } from 'lucide-react'
import { api } from '@/lib/api'
import { date, ms, short } from '@/lib/utils'
import { contextURL, runURL, useWorkspace } from '@/lib/workspace'
import type { Format, Run } from '@/lib/types'
import { Heading, Empty, Failure, Json, Loading, Notes } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Summary } from '@/components/Summary'
import { Diagnostics } from '@/components/Diagnostics'
import { Results } from './Runs'
const Markdown = lazy(() => import('@/components/Markdown'))
const formats: Record<Format, [string, string, string]> = {
  json: ['JSON', 'json', 'application/json'],
  markdown: ['Markdown', 'md', 'text/markdown'],
  junit: ['JUnit XML', 'xml', 'application/xml'],
}
function Detail({ run }: { run: Run }) {
  const [tab, setTab] = useState('Сводка')
  const report = useQuery({
    queryKey: ['report', run.id],
    queryFn: () => api.report(run.id),
    staleTime: Infinity,
  })
  const md = useQuery({
    queryKey: ['markdown', run.id],
    queryFn: () => api.file(run.id, 'markdown'),
    enabled: tab === 'Markdown',
  })
  const download = useMutation({
    mutationFn: async (format: Format) => {
      const content = await api.file(run.id, format)
      const [, extension, type] = formats[format]
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([content], { type: type + ';charset=utf-8' }))
      a.download = 'report-' + run.id + '.' + extension
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(a.href), 10000)
    },
  })
  if (report.error) return <Failure error={report.error} retry={() => void report.refetch()} />
  const data = report.data
  if (!data) return <Loading />
  return (
    <>
      <Heading
        title={'Отчёт #' + short(run.id)}
        subtitle={
          <>
            {data.system} · {data.environment} · {date(data.started_at)} ·{' '}
            <Link to={runURL(run)}>К запуску</Link>
          </>
        }
      >
        {(Object.keys(formats) as Format[]).map((f) => (
          <Button
            variant="outline"
            key={f}
            disabled={download.isPending}
            onClick={() => download.mutate(f)}
          >
            <Download />
            {formats[f][0]}
          </Button>
        ))}
      </Heading>
      <Failure error={download.error} />
      <Summary run={run} report={data} />
      <section className="panel">
        <div className="tabs border-b">
          <div>
            {['Сводка', 'Диагностика', 'Markdown', 'JSON'].map((t) => (
              <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>
                {t}
              </button>
            ))}
          </div>
        </div>
        {tab === 'Сводка' ? (
          <>
            <div className="pad stack gap-3">
              <div className="actions flex-wrap">
                <strong>Запланировано · {data.planned}</strong>
                <span>Выполнено · {data.executed}</span>
                <span className="muted">Длительность проверок · {ms(data.duration_ms)}</span>
              </div>
              {data.explanation && (
                <p>
                  <strong>Комментарий модели</strong> · {data.explanation}
                </p>
              )}
              <Notes items={data.limitations} />
              <Notes title="Требования без покрытия" items={data.uncovered} />
            </div>
            <Results data={data.results} />
          </>
        ) : tab === 'Диагностика' ? (
          <Diagnostics items={data.diagnostics} />
        ) : tab === 'JSON' ? (
          <div className="pad">
            <Json value={data} />
          </div>
        ) : md.error ? (
          <Failure error={md.error} retry={() => void md.refetch()} />
        ) : md.data !== undefined ? (
          <Suspense fallback={<Loading />}>
            <Markdown text={md.data} />
          </Suspense>
        ) : (
          <Loading />
        )}
      </section>
    </>
  )
}
export function Reports() {
  const { runs, projects, selected, run } = useWorkspace()
  const reports = runs.filter((r) => r.artifacts.json && (!selected || r.project_id === selected))
  return (
    <>
      {run?.artifacts.json ? (
        <Detail key={run.id} run={run} />
      ) : (
        <>
          <Heading title="Отчёты" />
          <section className="panel">
            <Empty
              icon={FileChartColumn}
              title={run ? 'Для выбранного запуска нет отчёта' : 'Отчётов пока нет'}
              hint="Отчёт появится после этапа формирования результатов."
            >
              {run && <Link to={runURL(run)}>К запуску</Link>}
            </Empty>
          </section>
        </>
      )}
      {!!reports.length && (
        <section className="panel">
          <div className="panel-title">
            <h2>Доступные отчёты</h2>
            <span className="counter">{reports.length}</span>
          </div>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Отчёт</th>
                  <th>Проект</th>
                  <th>Окружение</th>
                  <th>Начало</th>
                </tr>
              </thead>
              <tbody>
                {reports.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link to={contextURL('/reports', selected, r.id)}>#{short(r.id)}</Link>
                    </td>
                    <td>{projects.find((p) => p.id === r.project_id)?.name}</td>
                    <td>{r.environment}</td>
                    <td>{date(r.started_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  )
}
