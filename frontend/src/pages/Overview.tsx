import { useQueries } from '@tanstack/react-query'
import { FolderKanban, PlayCircle, CheckCircle2, CircleX, Ban, Activity } from 'lucide-react'
import { api } from '@/lib/api'
import { useWorkspace } from '@/lib/workspace'
import { terminal } from '@/lib/types'
import { Heading, Empty, Failure } from '@/components/common'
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
      <Heading title="Обзор" subtitle="Сводка интеграционного тестирования по всем проектам" />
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
      <section className="panel">
        <div className="panel-title">
          <h2>Активные запуски</h2>
          <span className="counter">{active.length}</span>
        </div>
        {!active.length && <Empty title="Нет активных запусков" icon={Activity} />}
      </section>
    </>
  )
}
