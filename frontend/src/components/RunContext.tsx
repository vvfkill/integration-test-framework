import type { ReactNode } from 'react'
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
      {children(current.data)}
    </div>
  ) : (
    <Loading />
  )
}
