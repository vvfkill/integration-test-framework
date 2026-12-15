import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { Play, LoaderCircle, ShieldAlert } from 'lucide-react'
import { api, updateRun } from '@/lib/api'
import { useWorkspace, runURL } from '@/lib/workspace'
import { date, short } from '@/lib/utils'
import type { Mode } from '@/lib/types'
import { Button } from './ui/button'
import { Failure, Loading, Modal } from './common'
export function NewRun() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button onClick={() => setOpen(true)}>
        <Play />
        Новый запуск
      </Button>
      {open && <RunForm close={() => setOpen(false)} />}
    </>
  )
}
function RunForm({ close }: { close: () => void }) {
  const { projects, project } = useWorkspace()
  const [pid, setProject] = useState(project?.id ?? projects[0]?.id)
  const [spec, setSpec] = useState('')
  const [mode, setMode] = useState<Mode>('step_by_step')
  const [offline, setOffline] = useState(false)
  const specs = useQuery({ queryKey: ['specs', pid], queryFn: () => api.specs(pid), enabled: !!pid })
  const version = spec || specs.data?.at(-1)?.id
  const navigate = useNavigate()
  const start = useMutation({
    mutationFn: () => api.start(pid, { specification_id: version!, mode, offline }),
    onSuccess: (r) => {
      updateRun(r)
      close()
      navigate(runURL(r))
    },
  })
  return (
    <Modal title="Новый запуск" onClose={close}>
      {!projects.length ? (
        <Link to="/projects" onClick={close}>
          Сначала создайте проект
        </Link>
      ) : (
        <form
          className="stack gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (version && !start.isPending) start.mutate()
          }}
        >
          <label className="field">
            Проект
            <select
              value={pid}
              onChange={(e) => {
                setProject(e.target.value)
                setSpec('')
              }}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} · {p.environment}
                </option>
              ))}
            </select>
          </label>
          {specs.isPending ? (
            <Loading />
          ) : specs.error ? (
            <Failure error={specs.error} retry={() => void specs.refetch()} />
          ) : !specs.data.length ? (
            <div className="notice">
              <Link onClick={close} to={'/projects/' + pid}>
                Загрузите OpenAPI на странице проекта
              </Link>
            </div>
          ) : (
            <label className="field">
              Версия спецификации
              <select value={version} onChange={(e) => setSpec(e.target.value)}>
                {[...specs.data].reverse().map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} · {short(s.id)} · {date(s.created_at)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <fieldset>
            <legend className="mb-2 font-medium text-sm">Режим запуска</legend>
            {(['step_by_step', 'automatic'] as const).map((m) => (
              <label className="option" key={m}>
                <input type="radio" name="mode" checked={mode === m} onChange={() => setMode(m)} />
                <span>
                  <strong>{m === 'step_by_step' ? 'Пошаговый' : 'Автоматический'}</strong>
                  <small>
                    {m === 'step_by_step'
                      ? 'Подтвердите планирование и выберите сценарии.'
                      : 'Только ранее разрешённые сценарии.'}
                  </small>
                </span>
              </label>
            ))}
          </fieldset>
          {mode === 'automatic' && (
            <div className="notice warning">
              <ShieldAlert size={18} />
              Сохранённые разрешения могут привести к изменению данных тестового окружения. API для
              отзыва разрешений пока нет.
            </div>
          )}
          <label className="check">
            <input type="checkbox" checked={offline} onChange={(e) => setOffline(e.target.checked)} />
            Без языковой модели (offline)
          </label>
          <small>
            {offline
              ? 'Ollama отключена. HTTP- и SQL-проверки остаются доступны.'
              : 'Смысловой анализ выполнит локальная Qwen3:4b через Ollama.'}
          </small>
          <Failure error={start.error} />
          <div className="actions justify-end">
            <Button type="button" variant="outline" onClick={close}>
              Отмена
            </Button>
            <Button disabled={!version || start.isPending}>
              {start.isPending ? <LoaderCircle className="animate-spin" /> : <Play />}Создать запуск
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}
