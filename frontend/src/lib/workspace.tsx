import { createContext, useContext, type ReactNode } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { useMatch, useSearchParams } from 'react-router-dom'
import { api } from './api'
import { terminal, type Health, type Project, type Run } from './types'
import { Failure, Loading } from '@/components/common'
type Workspace = {
  health: Health
  projects: Project[]
  runs: Run[]
  project?: Project
  run?: Run
  selected?: string
}
const Context = createContext<Workspace | null>(null)
export function useWorkspace() {
  return useContext(Context)!
}
export const contextURL = (path: string, project?: string, run?: string) => {
  const params = new URLSearchParams()
  if (project) params.set('project', project)
  if (run) params.set('run', run)
  return path + (params.size ? '?' + params : '')
}
export const runURL = (r: Run) => contextURL('/runs/' + r.id, r.project_id)
export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [params] = useSearchParams()
  const pid = useMatch('/projects/:id')?.params.id ?? params.get('project') ?? undefined
  const rid = useMatch('/runs/:id')?.params.id ?? params.get('run')
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 10000 })
  const list = useQuery({ queryKey: ['projects'], queryFn: api.projects, enabled: !!health.data })
  const projects = list.data ?? []
  const histories = useQueries({
    queries: projects.map((p) => ({
      queryKey: ['runs', p.id],
      queryFn: () => api.runs(p.id),
      refetchInterval: 5000,
    })),
  })
  const runs = histories
    .flatMap((q) => q.data ?? [])
    .sort((a, b) => b.started_at.localeCompare(a.started_at))
  const selectedRun = runs.find((r) => r.id === rid && (!pid || pid === r.project_id))
  const project = projects.find((p) => p.id === (pid ?? selectedRun?.project_id))
  const fallback = runs.find((r) => !pid || r.project_id === pid)
  const run = rid ? selectedRun : fallback
  const pending = health.isPending || list.isPending || histories.some((h) => h.isPending)
  const error = [health, list, ...histories].find((q) => q.error)
  const value = {
    health: health.data ?? { status: '', environments: [] },
    projects,
    runs,
    project,
    run,
    selected: pid,
  }
  return (
    <Context.Provider value={value}>
      {error ? (
        <Failure error={error.error} retry={() => void error.refetch()} />
      ) : pending ? (
        <Loading />
      ) : (pid && !project) || (rid && !run) ? (
        <Failure error={new Error('Проект или запуск не найден. Проверьте ссылку.')} />
      ) : (
        children
      )}
    </Context.Provider>
  )
}
export function useCurrentRun() {
  const { run } = useWorkspace()
  return useQuery({
    queryKey: ['run', run?.id],
    queryFn: () => api.run(run!.id),
    enabled: !!run,
    initialData: run,
    initialDataUpdatedAt: 0,
    refetchInterval: (q) => (q.state.data && !terminal(q.state.data) ? 3000 : false),
  })
}
