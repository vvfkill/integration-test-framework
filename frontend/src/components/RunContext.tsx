import { useMutationState } from '@tanstack/react-query'
import { ApiError } from '@/lib/api'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Failure, Empty, Loading } from './common'
import { useCurrentRun, useWorkspace } from '@/lib/workspace'
import type { Run } from '@/lib/types'
export function RunContext({ children }: { children: (r: Run) => ReactNode }) {
  const { run, projects } = useWorkspace()
  const current = useCurrentRun()
  if (!run)
    return (
      <section className="panel">
        <Empty
          title="Нет выбранного запуска"
          hint="Создайте запуск для проекта со спецификацией OpenAPI."
        >
          <Link to={projects.length ? '/runs' : '/projects'}>
            {projects.length ? 'К запускам' : 'К проектам'}
          </Link>
        </Empty>
      </section>
    )
  if (current.error) return <Failure error={current.error} retry={() => void current.refetch()} />
  return current.data ? (
    <div className="stack" key={run.id}>
      <Conflict runId={run.id} />
      {children(current.data)}
    </div>
  ) : (
    <Loading />
  )
}

// При обновлении этапа форма подтверждения исчезает. Причина конфликта остаётся видимой.
function Conflict({ runId }: { runId: string }) {
  const last = useMutationState({
    filters: { mutationKey: ['transition', runId] },
    select: (m) => m.state,
  }).at(-1)
  const [dismissed, dismiss] = useState(0)
  if (!(last?.error instanceof ApiError) || last.error.status !== 409 || dismissed === last.submittedAt)
    return null
  return (
    <div className="notice warning" role="alert">
      <span className="flex-1">HTTP 409 · {last.error.message}. Сверьте текущее состояние запуска.</span>
      <button onClick={() => dismiss(last.submittedAt)}>Закрыть</button>
    </div>
  )
}
