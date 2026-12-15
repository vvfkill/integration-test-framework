import { Reports } from '@/pages/Reports'
import { Agents } from '@/pages/Agents'
import { Integrity } from '@/pages/Integrity'
import { useEffect, useState } from 'react'
import { Link, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import {
  Bot,
  Boxes,
  ChevronRight,
  ClipboardCheck,
  Database,
  FileChartColumn,
  FileSearch,
  FolderKanban,
  LayoutDashboard,
  PanelLeft,
  PlayCircle,
  RefreshCw,
  Server,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Empty } from '@/components/common'
import { contextURL, useWorkspace } from '@/lib/workspace'
import { cache } from '@/lib/api'
import { short, date } from '@/lib/utils'
import { Projects, ProjectPage } from '@/pages/Projects'
import { AnalysisPage, ScenariosPage } from '@/pages/Analysis'
import { Runs, RunPage } from '@/pages/Runs'
import { Overview } from '@/pages/Overview'

const nav = [
  ['', 'Обзор', LayoutDashboard],
  ['projects', 'Проекты', FolderKanban],
  ['requirements', 'Анализ требований', FileSearch],
  ['scenarios', 'Тестовые сценарии', ClipboardCheck],
  ['runs', 'Запуски тестирования', PlayCircle],
  ['integrity', 'Целостность данных', Database],
  ['agents', 'Агенты', Bot],
  ['reports', 'Отчёты', FileChartColumn],
] as const
export function App() {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const [compact, setCompact] = useState(false)
  const [mobile, setMobile] = useState(false)
  const { projects, project, selected, runs, run, health } = useWorkspace()
  const [section, detail] = pathname.split('/').slice(1)
  const label = nav.find(([id]) => id === section)?.[1] ?? 'Страница не найдена'
  const contextual = ['requirements', 'scenarios', 'integrity', 'agents', 'reports'].includes(section)
  const [refreshing, refresh] = useState(false)
  useEffect(() => {
    setMobile(false)
    document.title = label + ' · Integration Testing Platform'
    window.scrollTo(0, 0)
  }, [label, pathname, search])
  const href = (id: string) =>
    !id ? '/' : id === 'projects' ? '/projects' : contextURL('/' + id, project?.id, run?.id)
  return (
    <div className={'shell ' + (compact ? 'compact ' : '') + (mobile ? 'mobile' : '')}>
      {mobile && (
        <button className="backdrop" aria-label="Закрыть меню" onClick={() => setMobile(false)} />
      )}
      <aside>
        <Link to="/" className="brand">
          <img src="/mark.svg" width="36" height="36" alt="" />
          <span>
            Integration<small>Testing Platform</small>
          </span>
        </Link>
        <nav>
          {nav.map(([id, text, Icon], i) => (
            <div key={id}>
              {[0, 2, 6].includes(i) && (
                <div className="group-title">
                  {i === 0 ? 'Рабочая область' : i === 2 ? 'Тестирование' : 'Мониторинг'}
                </div>
              )}
              <NavLink end={id === ''} to={href(id)} title={text}>
                <Icon size={19} />
                <span>{text}</span>
              </NavLink>
            </div>
          ))}
        </nav>
        <div className="server">
          <Server size={19} />
          <div>
            Локальный сервер
            <small>
              <i />
              {health.status === 'ok' ? 'Подключён' : health.status}
            </small>
          </div>
        </div>
      </aside>
      <main>
        <header>
          <div className="actions">
            <Button
              variant="ghost"
              size="icon"
              aria-label="Меню"
              onClick={() =>
                matchMedia('(max-width: 860px)').matches ? setMobile(!mobile) : setCompact(!compact)
              }
            >
              <PanelLeft />
            </Button>
            <span className="divider" />
            <div className="crumbs">
              <Link to="/">Платформа</Link>
              <ChevronRight />
              {detail ? (
                <>
                  <Link to={href(section)}>{label}</Link>
                  <ChevronRight />
                  <strong>{section === 'runs' ? '#' + short(detail) : project?.name}</strong>
                </>
              ) : (
                <strong>{label}</strong>
              )}
            </div>
          </div>
          <div className="actions">
            {section && section !== 'projects' && projects.length > 0 && (
              <div className="project-select">
                <Boxes size={16} />
                <select
                  aria-label="Текущий проект"
                  value={selected ?? ''}
                  onChange={(e) => navigate(contextURL('/' + section, e.target.value))}
                >
                  <option value="">Все проекты</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <Button
              variant="ghost"
              size="icon"
              title="Обновить данные"
              aria-label="Обновить данные"
              onClick={async () => {
                refresh(true)
                await cache.invalidateQueries()
                refresh(false)
              }}
            >
              <RefreshCw className={refreshing ? 'animate-spin' : ''} />
            </Button>
          </div>
        </header>
        <div className="content stack">
          {contextual && runs.length > 0 && (
            <div className="run-picker">
              <label htmlFor="context-run">Запуск</label>
              <select
                id="context-run"
                value={run?.id ?? ''}
                onChange={(e) => navigate(contextURL(pathname, selected, e.target.value))}
              >
                {!run && <option value="">Нет запусков</option>}
                {runs
                  .filter((r) => !selected || r.project_id === selected)
                  .map((r) => (
                    <option key={r.id} value={r.id}>
                      {projects.find((p) => p.id === r.project_id)?.name} · #{short(r.id)} ·{' '}
                      {date(r.started_at)}
                    </option>
                  ))}
              </select>
            </div>
          )}
          <Routes>
            <Route path="/reports" element={<Reports />} />
            <Route path="/agents" element={<Agents />} />
            <Route path="/integrity" element={<Integrity />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/runs/:id" element={<RunPage />} />
            <Route path="/requirements" element={<AnalysisPage />} />
            <Route path="/scenarios" element={<ScenariosPage />} />
            <Route path="/projects" element={<Projects />} />
            <Route path="/projects/:id" element={<ProjectPage />} />
            <Route path="/" element={<Overview />} />
            <Route
              path="*"
              element={
                <Empty title="Раздел не найден">
                  <Link to="/">Вернуться к обзору</Link>
                </Empty>
              }
            />
          </Routes>
        </div>
      </main>
    </div>
  )
}
