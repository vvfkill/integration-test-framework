import { useQuery } from '@tanstack/react-query'
import { Database } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api } from '@/lib/api'
import { terminal, type Run } from '@/lib/types'
import { runURL } from '@/lib/workspace'
import { ms, short } from '@/lib/utils'
import { RunContext } from '@/components/RunContext'
import { Badge, Heading, Empty, Failure, Json, Loading } from '@/components/common'
import { Diagnostics } from '@/components/Diagnostics'

function Checks({ run }: { run: Run }) {
  const results = useQuery({
    queryKey: ['results', run.id, run.result_count],
    queryFn: () => api.results(run.id),
    refetchInterval: terminal(run) ? false : 3000,
    staleTime: 0,
  })
  const skipped = results.data?.some((r) => r.steps.some((s) => s.operation === 'sql')) ?? false
  const plan = useQuery({
    queryKey: ['scenarios', run.id],
    queryFn: () => api.scenarios(run.id),
    enabled: skipped,
  })
  const diagnosed = run.calls.some((e) => e.stage === 'DIAGNOSTICS' && e.type === 'stage_completed')
  const diagnostics = useQuery({
    queryKey: ['diagnostics', run.id],
    queryFn: () => api.diagnostics(run.id),
    enabled: diagnosed,
  })
  const checks =
    results.data?.flatMap((r, i) =>
      r.steps.flatMap((s, j) => {
        if (!s.operation.startsWith('SQL ') && s.operation !== 'sql') return []
        const step = plan.data?.scenarios.find((item) => item.id === r.id)?.steps[s.step - 1]
        const name =
          s.operation === 'sql' && step?.kind === 'sql' ? step.rule : s.operation.replace(/^SQL /, '')
        const evidence = '#/results/' + i + '/steps/' + j
        return [
          {
            r,
            s,
            name,
            evidence,
            items: diagnostics.data?.filter((d) => d.evidence === evidence) ?? [],
          },
        ]
      }),
    ) ?? []
  const others = diagnostics.data?.filter((d) => !checks.some((c) => c.evidence === d.evidence)) ?? []
  return (
    <>
      <div className="row flex-wrap">
        <Link to={runURL(run)}>Запуск #{short(run.id)}</Link>
        <Badge value={run.state} />
      </div>
      {[results, plan, diagnostics].map((q, i) => (
        <Failure key={i} error={q.error} retry={() => void q.refetch()} />
      ))}
      {results.isPending || diagnostics.isLoading ? (
        <Loading />
      ) : (
        !results.error && (
          <section className="panel">
            <div className="panel-title">
              <h2>Проверки PostgreSQL</h2>
              <span className="counter">{checks.length}</span>
            </div>
            {!checks.length && (
              <Empty
                icon={Database}
                title="Нет результатов SQL-проверок"
                hint="В результатах этого запуска пока нет шагов PostgreSQL. HTTP-проверки доступны на странице запуска."
              />
            )}
            {checks.map(({ r, s, name, evidence, items }) => (
              <div key={evidence} className="pad stack border-t">
                <div className="row flex-wrap">
                  <div>
                    <h3>{name}</h3>
                    <span>
                      {r.name} · <code>{r.id}</code> · шаг {s.step} · {ms(s.duration_ms)}
                    </span>
                  </div>
                  <Badge value={s.status}>{s.status}</Badge>
                </div>
                {s.message && <p>{s.message}</p>}
                <div className="pair">
                  <div>
                    <strong>Ожидалось</strong>
                    <Json value={s.expected} />
                  </div>
                  <div>
                    <strong>Получено</strong>
                    <Json value={s.actual} />
                  </div>
                </div>
                {!!items.length && <Diagnostics items={items} />}
              </div>
            ))}
          </section>
        )
      )}
      {!!others.length && !!results.data && (
        <section className="panel">
          <div className="panel-title">
            <h2>Диагностика других шагов</h2>
          </div>
          <Diagnostics items={others} />
        </section>
      )}
    </>
  )
}
export function Integrity() {
  return (
    <>
      <Heading
        title="Целостность данных"
        subtitle="Результаты правил из конфигурации тестового окружения"
      />
      <RunContext>{(run) => <Checks run={run} />}</RunContext>
    </>
  )
}
