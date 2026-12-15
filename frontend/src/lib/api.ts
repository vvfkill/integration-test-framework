import { QueryClient } from '@tanstack/react-query'
import type {
  Agents,
  Analysis,
  Approval,
  Diagnosis,
  Format,
  Health,
  Mode,
  Plan,
  Project,
  Report,
  Result,
  Run,
  RunEvent,
  Spec,
} from './types'

const errors: Record<number, string> = {
  403: 'Доступ запрещён. Используйте локальный адрес интерфейса.',
  404: 'Запись не найдена.',
  409: 'Состояние изменилось. Обновите данные.',
  413: 'Файл слишком большой. Лимит — 1 000 000 байт.',
  422: 'Проверьте введённые данные.',
}
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}
async function request<T>(path: string, init?: RequestInit, raw = false): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api' + path, {
      ...init,
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(30000),
    })
  } catch {
    throw new ApiError(
      0,
      'Не удалось связаться с локальным сервером. Проверьте подключение и повторите запрос.',
    )
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail = typeof data?.detail === 'string' ? data.detail : errors[response.status]
    throw new ApiError(response.status, detail || 'Сервер недоступен. Проверьте, запущен ли FastAPI.')
  }
  return raw ? ((await response.text()) as T) : ((await response.json()) as T)
}
const json = (body: unknown, method = 'POST') => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})
const project = (id: string) => '/projects/' + encodeURIComponent(id)
const run = (id: string) => '/runs/' + encodeURIComponent(id)
export const api = {
  health: () => request<Health>('/health'),
  agents: () => request<Agents>('/agents'),
  projects: () => request<Project[]>('/projects'),
  project: (id: string) => request<Project>(project(id)),
  saveProject: (body: { name: string; environment: string }, id?: string) =>
    request<Project>(id ? project(id) : '/projects', json(body, id ? 'PATCH' : 'POST')),
  specs: (id: string) => request<Spec[]>(project(id) + '/specifications'),
  upload: (id: string, file: File) => {
    const body = new FormData()
    body.set('file', file)
    return request<Spec>(project(id) + '/specifications', { method: 'POST', body })
  },
  runs: (id: string) => request<Run[]>(project(id) + '/runs'),
  start: (id: string, options: { specification_id: string; mode: Mode; offline: boolean }) =>
    request<Run>(project(id) + '/runs', json(options)),
  run: (id: string) => request<Run>(run(id)),
  approve: (id: string, approval: Approval) => request<Run>(run(id) + '/approve', json(approval)),
  cancel: (id: string) => request<Run>(run(id) + '/cancel', { method: 'POST' }),
  requirements: (id: string) => request<Analysis>(run(id) + '/requirements'),
  scenarios: (id: string) => request<Plan>(run(id) + '/scenarios'),
  results: (id: string) => request<Result[]>(run(id) + '/results'),
  diagnostics: (id: string) => request<Diagnosis[]>(run(id) + '/diagnostics'),
  report: (id: string) => request<Report>(run(id) + '/reports'),
  file: (id: string, format: Format) =>
    request<string>(run(id) + '/reports?format=' + format, undefined, true),
  events: (id: string, after: number) => request<RunEvent[]>(run(id) + '/events?after=' + after),
  stream: (id: string, after: number) =>
    new EventSource('/api' + run(id) + '/events?stream=true&after=' + after),
}
export const cache = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 15000, networkMode: 'always' },
    mutations: { retry: false, networkMode: 'always' },
  },
})
export function updateRun(data: Run) {
  cache.setQueryData(['run', data.id], data)
  cache.setQueryData<Run[]>(['runs', data.project_id], (old) =>
    [data, ...(old ?? []).filter((r) => r.id !== data.id)].sort((a, b) =>
      b.started_at.localeCompare(a.started_at),
    ),
  )
  void cache.invalidateQueries({ queryKey: ['runs', data.project_id] })
}
