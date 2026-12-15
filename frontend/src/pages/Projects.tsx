import { NewRun } from '@/components/NewRun'
import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  CloudUpload,
  FileJson,
  FolderKanban,
  Pencil,
  Plus,
  Server,
  Download,
  LoaderCircle,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Heading, Empty, Failure, Loading, Modal, SearchBox } from '@/components/common'
import { api, cache } from '@/lib/api'
import { date, short } from '@/lib/utils'
import type { Project, Spec } from '@/lib/types'
import { useWorkspace } from '@/lib/workspace'
import { RunTable } from '@/components/RunTable'

export function ProjectButton({ project }: { project?: Project }) {
  const { health } = useWorkspace()
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const save = useMutation({
    mutationFn: (body: { name: string; environment: string }) => api.saveProject(body, project?.id),
    onSuccess(data) {
      cache.setQueryData(['project', data.id], data)
      cache.setQueryData<Project[]>(['projects'], (old) => [
        ...(old ?? []).filter((p) => p.id !== data.id),
        data,
      ])
      void cache.invalidateQueries({ queryKey: ['projects'] })
      setOpen(false)
      navigate('/projects/' + data.id)
    },
  })
  return (
    <>
      <Button
        variant={project ? 'outline' : 'default'}
        onClick={() => {
          save.reset()
          setOpen(true)
        }}
      >
        {project ? <Pencil /> : <Plus />}
        {project ? 'Изменить' : 'Создать проект'}
      </Button>
      {open && (
        <Modal title={project ? 'Настройки проекта' : 'Новый проект'} onClose={() => setOpen(false)}>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault()
              const form = new FormData(e.currentTarget)
              if (save.isPending) return
              save.mutate({
                name: String(form.get('name')).trim(),
                environment: String(form.get('environment')),
              })
            }}
          >
            <label className="field">
              Название проекта
              <input
                required
                maxLength={100}
                pattern=".*\S.*"
                name="name"
                defaultValue={project?.name}
                placeholder="Название сервиса или системы"
              />
            </label>
            <label className="field">
              Окружение
              <select name="environment" required defaultValue={project?.environment}>
                {health.environments.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <Failure error={save.error} />
            <div className="actions justify-end">
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>
                Отмена
              </Button>
              <Button disabled={save.isPending || !health.environments.length}>
                {save.isPending && <LoaderCircle className="animate-spin" />}
                {project ? 'Сохранить' : 'Создать'}
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </>
  )
}
export function Projects() {
  const { projects, runs } = useWorkspace()
  const [query, search] = useState('')
  const filtered = projects.filter((p) =>
    [p.name, p.environment, p.system].join(' ').toLowerCase().includes(query.toLowerCase()),
  )
  return (
    <>
      <Heading title="Проекты" subtitle="Системы, окружения и версии OpenAPI">
        <ProjectButton />
      </Heading>
      <section className="panel">
        <div className="panel-title justify-between flex-wrap">
          <h2>
            Все проекты <span className="counter">{projects.length}</span>
          </h2>
          <SearchBox value={query} onChange={search} placeholder="Найти проект" />
        </div>
        {filtered.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Проект</th>
                  <th>Система</th>
                  <th>Окружение</th>
                  <th>Запуски</th>
                  <th>Последний запуск</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((p) => {
                  const list = runs.filter((r) => r.project_id === p.id)
                  return (
                    <tr key={p.id}>
                      <td>
                        <Link
                          className="inline-flex items-center gap-2 font-medium"
                          to={'/projects/' + p.id}
                        >
                          <FolderKanban size={18} />
                          {p.name}
                        </Link>
                      </td>
                      <td>{p.system}</td>
                      <td>
                        <code>{p.environment}</code>
                      </td>
                      <td>{list.length}</td>
                      <td>{date(list[0]?.started_at ?? null)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            icon={FolderKanban}
            title={projects.length ? 'Нет совпадений' : 'Нет проектов'}
            hint={
              projects.length
                ? 'Измените поисковый запрос.'
                : 'Создайте проект и выберите настроенное окружение.'
            }
          />
        )}
      </section>
    </>
  )
}
function Upload({ project }: { project: Project }) {
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const upload = useMutation({
    mutationFn: async (file: File) => {
      if (
        !/^[\p{L}\p{N}_-][\p{L}\p{N}_. -]{0,135}\.(json|ya?ml)$/iu.test(file.name) ||
        file.name.includes('..')
      )
        throw new Error('Проверьте имя и расширение файла. Поддерживаются JSON, YAML и YML.')
      if (file.size > 1000000 || file.size === 0)
        throw new Error('Выберите непустой файл размером до 1 000 000 байт.')
      return api.upload(project.id, file)
    },
    onSuccess(data) {
      cache.setQueryData<Spec[]>(['specs', project.id], (old) => [...(old ?? []), data])
      void cache.invalidateQueries({ queryKey: ['specs', project.id] })
    },
  })
  function send(file?: File) {
    if (file && !upload.isPending) upload.mutate(file)
  }
  return (
    <div className="stack gap-3">
      <input
        hidden
        ref={input}
        type="file"
        aria-label="Файл OpenAPI"
        accept=".json,.yml,.yaml"
        onChange={(e) => {
          send(e.target.files?.[0])
          e.target.value = ''
        }}
      />
      <button
        type="button"
        className={'drop ' + (drag ? 'drag' : '')}
        disabled={upload.isPending}
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDrag(true)
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDrag(false)
          send(e.dataTransfer.files[0])
        }}
      >
        {upload.isPending ? <LoaderCircle className="animate-spin" /> : <CloudUpload size={27} />}
        <span>
          <strong>{upload.isPending ? 'Проверяем файл…' : 'Загрузить OpenAPI'}</strong>
          <small>Перетащите файл или выберите его на устройстве · YAML или JSON до 1 МБ</small>
        </span>
      </button>
      {project.environment === 'selfcheck' && (
        <a href="/selfcheck.json" className="inline-flex items-center gap-2 text-sm" download>
          <Download size={15} />
          Скачать спецификацию самопроверки
        </a>
      )}
      <Failure error={upload.error} />
      {upload.isSuccess && (
        <span className="good text-sm" role="status">
          Загружена версия {short(upload.data.id)} · {upload.data.name}
        </span>
      )}
    </div>
  )
}
export function ProjectPage() {
  const { project, runs } = useWorkspace()
  const p = project!
  const specs = useQuery({ queryKey: ['specs', p.id], queryFn: () => api.specs(p.id) })
  const history = runs.filter((r) => r.project_id === p.id)
  return (
    <>
      <Heading
        title={p.name}
        subtitle={
          <span className="actions">
            <Server size={15} />
            {p.system} · {p.environment} · {p.services.join(', ')}
          </span>
        }
      >
        <ProjectButton project={p} />
        {!!specs.data?.length && <NewRun />}
      </Heading>
      <section className="panel">
        <div className="pad stack">
          <h2>Спецификации OpenAPI</h2>
          <Upload key={p.id} project={p} />
          <Failure error={specs.error} retry={() => void specs.refetch()} />
          {specs.isPending && <Loading />}
        </div>
        {!!specs.data?.length && (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Файл</th>
                  <th>Версия</th>
                  <th>Загружен</th>
                  <th>Размер</th>
                </tr>
              </thead>
              <tbody>
                {[...specs.data].reverse().map((s) => (
                  <tr key={s.id}>
                    <td>
                      <span className="actions">
                        <FileJson className="text-primary" size={18} />
                        {s.name}
                      </span>
                    </td>
                    <td>
                      <code title={s.sha256}>{short(s.id)}</code>
                    </td>
                    <td>{date(s.created_at)}</td>
                    <td>{s.size.toLocaleString('ru-RU')} Б</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel">
        <div className="panel-title">
          <h2>История запусков</h2>
          <span className="counter">{history.length}</span>
        </div>
        <RunTable runs={history} />
      </section>
    </>
  )
}
