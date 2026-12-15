import { PieChart, Pie } from 'recharts'
import type { Report, Status } from '@/lib/types'
const labels: Record<Status, [string, string]> = {
  PASSED: ['Успешные', '#168769'],
  FAILED: ['Неуспешные', '#cb4755'],
  ERROR: ['Ошибки', '#d57340'],
  BLOCKED: ['Заблокированы', '#d6a542'],
  SKIPPED: ['Пропущены', '#a2aec4'],
}
export default function Distribution({ counts }: { counts: Report['counts'] }) {
  const data = Object.entries(counts).map(([name, value]) => ({
    name: labels[name as Status][0],
    value,
    fill: labels[name as Status][1],
  }))
  const total = data.reduce((sum, d) => sum + d.value, 0)
  return (
    <div className="distribution">
      <div className="chart-ring" aria-hidden="true">
        {total > 0 && (
          <PieChart accessibilityLayer={false} width={148} height={148}>
            <Pie
              data={data}
              dataKey="value"
              innerRadius={56}
              outerRadius={71}
              startAngle={90}
              endAngle={-270}
              stroke="none"
              isAnimationActive={false}
            />
          </PieChart>
        )}
        <div>
          <b>{total}</b>
          <small>всего</small>
        </div>
      </div>
      <div className="legend">
        {data.map((d) => (
          <div key={d.name} className="row">
            <i style={{ background: d.fill }} />
            <span>{d.name}</span>
            <strong>{d.value}</strong>
          </div>
        ))}
      </div>
    </div>
  )
}
