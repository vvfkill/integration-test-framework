import type { Diagnosis } from '@/lib/types'
import { Empty, Notes } from './common'
const labels: Record<string, string> = {
  API_CONTRACT: 'Контракт API',
  DATA_INTEGRITY: 'Целостность данных',
  INTER_SERVICE: 'Связь сервисов',
  CONFIGURATION: 'Настройки',
  INFRASTRUCTURE: 'Инфраструктура',
  SCENARIO: 'Сценарий',
  INSUFFICIENT_DATA: 'Недостаточно данных',
}
export function Diagnostics({ items }: { items: Diagnosis[] }) {
  if (!items.length) return <Empty title="Диагностических выводов нет" />
  return items.map((d) => (
    <div className="pad stack gap-2 border-t" key={d.evidence}>
      <div className="actions flex-wrap">
        <strong>{labels[d.category] ?? d.category}</strong>
        <code>{d.evidence}</code>
      </div>
      <p>{d.observation}</p>
      {!!d.hypotheses.length && <p className="muted">Возможные причины · {d.hypotheses.join(' · ')}</p>}
      <p>
        <strong>Рекомендация</strong> · {d.recommendation}
      </p>
      <Notes title="Источники" items={d.sources} />
      <Notes title="Связанные проверки" items={d.related} />
    </div>
  ))
}
