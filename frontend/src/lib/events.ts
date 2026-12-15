import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, cache } from './api'
import { terminal, type Run, type RunEvent } from './types'

const names = [
  'created',
  'stage_started',
  'stage_completed',
  'agent_call',
  'waiting_for_approval',
  'approved',
  'test_started',
  'test_completed',
  'report_created',
  'completed',
  'cancelled',
  'error',
]
export function useEvents(run: Run) {
  const [connection, setConnection] = useState('Подключение…')
  const [error, setError] = useState<Error | null>(null)
  const id = run.id
  const done = terminal(run)
  const { data: events = [] } = useQuery<RunEvent[]>({
    queryKey: ['events', id],
    queryFn: () => api.events(id, 0),
    enabled: false,
  })
  useEffect(() => {
    let stopped = false,
      source: EventSource | undefined,
      reconnect: number | undefined,
      poll: number | undefined
    const key = ['events', id]
    const last = () => cache.getQueryData<RunEvent[]>(key)?.at(-1)?.sequence ?? 0
    function merge(batch: RunEvent[]) {
      if (stopped) return
      const fresh = batch.filter((e) => e.run_id === id && e.sequence > last())
      if (!fresh.length) return
      cache.setQueryData<RunEvent[]>(key, (old) => [...(old ?? []), ...fresh])
      if (!done) {
        void cache.invalidateQueries({ queryKey: ['run', id] })
        if (fresh.some((e) => e.type === 'test_completed'))
          void cache.invalidateQueries({ queryKey: ['results', id] })
        if (fresh.some((e) => ['COMPLETED', 'CANCELLED', 'FAILED'].includes(e.state))) {
          source?.close()
          void cache.invalidateQueries({ queryKey: ['runs', run.project_id] })
        }
      }
    }
    async function get() {
      try {
        const batch = await api.events(id, last())
        merge(batch)
        if (!stopped) setError(null)
      } catch (e) {
        if (!stopped) setError(e as Error)
      }
    }
    function fallback() {
      source?.close()
      if (stopped || reconnect !== undefined) return
      setConnection('Опрос по HTTP')
      void get()
      poll = window.setInterval(get, 2000)
      reconnect = window.setTimeout(() => {
        reconnect = undefined
        window.clearInterval(poll)
        connect()
      }, 5000)
    }
    function connect() {
      if (stopped) return
      if (!('EventSource' in window)) {
        fallback()
        return
      }
      const stream = api.stream(id, last())
      source = stream
      stream.onopen = () => {
        if (stopped || stream !== source) return
        setConnection('SSE подключён')
        setError(null)
      }
      const receive = (e: Event) => {
        // FastAPI использует имя error и для события этапа, и для сетевого разрыва EventSource.
        if (stopped || stream !== source) return
        if (!(e instanceof MessageEvent)) {
          fallback()
          return
        }
        try {
          const data: RunEvent = JSON.parse(e.data)
          if (data.sequence > last() + 1) {
            fallback()
            return
          }
          merge([data])
        } catch {
          fallback()
        }
      }
      names.forEach((name) => stream.addEventListener(name, receive))
    }
    setError(null)
    if (done) {
      setConnection('Журнал сохранён')
      void get()
    } else connect()
    return () => {
      stopped = true
      source?.close()
      window.clearInterval(poll)
      window.clearTimeout(reconnect)
    }
  }, [id, done, run.project_id])
  return { events, connection, error }
}
