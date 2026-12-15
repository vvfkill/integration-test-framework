import { Link } from 'react-router-dom'
import { History } from 'lucide-react'
import type { Run } from '@/lib/types'
import { stages } from '@/lib/types'
import { date, ms, short } from '@/lib/utils'
import { runURL, useWorkspace } from '@/lib/workspace'
import { Badge, Empty } from './common'
export function RunTable({ runs }: { runs: Run[] }) {
  const { projects } = useWorkspace()
  if (!runs.length)
    return (
      <Empty
        title="Запусков пока нет"
        hint="Загрузите спецификацию OpenAPI и создайте первый запуск."
        icon={History}
      />
    )
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Запуск</th>
            <th>Проект</th>
            <th>Состояние</th>
            <th>Этап</th>
            <th>Начало</th>
            <th>Длительность</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id}>
              <td>
                <Link to={runURL(r)}>
                  <code>#{short(r.id)}</code>
                </Link>
              </td>
              <td>{projects.find((p) => p.id === r.project_id)?.name}</td>
              <td>
                <Badge value={r.state} />
              </td>
              <td>{stages[r.stage]}</td>
              <td className="nowrap muted">{date(r.started_at)}</td>
              <td>{r.finished_at ? ms(Date.parse(r.finished_at) - Date.parse(r.started_at)) : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
