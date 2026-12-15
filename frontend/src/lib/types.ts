export type Health = { status: string; environments: string[] }
export type Project = {
  id: string
  name: string
  environment: string
  system: string
  services: string[]
}
export type Spec = {
  id: string
  name: string
  project_id: string
  size: number
  sha256: string
  created_at: string
}
export type State = 'CREATED' | 'RUNNING' | 'WAITING_FOR_APPROVAL' | 'COMPLETED' | 'FAILED' | 'CANCELLED'
export type Stage = 'ANALYSIS' | 'PLANNING' | 'EXECUTION' | 'DIAGNOSTICS' | 'REPORTING'
export type Status = 'PASSED' | 'FAILED' | 'ERROR' | 'SKIPPED' | 'BLOCKED'
export type Mode = 'step_by_step' | 'automatic'
export type RunEvent = {
  run_id: string
  sequence: number
  timestamp: string
  stage: Stage
  component: string
  type: string
  state: State
  message: string
  duration_ms: number | null
  scenario_id: string | null
}
export type Run = {
  id: string
  project_id: string
  specification_id: string
  environment: string
  mode: Mode
  offline: boolean
  stage: Stage
  state: State
  started_at: string
  finished_at: string | null
  sequence: number
  calls: RunEvent[]
  errors: string[]
  artifacts: Record<string, string>
  eligible_ids: string[]
  approved: string[]
  remember: boolean
  result_count: number
}
export type Requirement = {
  id: string
  kind: 'technical' | 'business' | 'ambiguity' | 'assumption' | 'question'
  description: string
  method: string
  endpoint: string
  source_pointer: string
  status: 'VERIFIED' | 'UNVERIFIED' | 'CONTRADICTED'
  limitations: string[]
  assertion: { context: string; property: string; constraint: string; value: unknown } | null
}
export type Operation = {
  method: string
  endpoint: string
  summary: string | null
  description: string | null
  parameters: { name: string; location: string; required: boolean; shape: Record<string, unknown> }[]
  responses: Record<string, unknown>
  source_pointer: string
  body: unknown
  body_required: boolean
  limitations: string[]
}
export type Analysis = {
  api: Record<string, unknown>
  operations: Operation[]
  requirements: Requirement[]
  limitations: string[]
  incomplete: boolean
}
export type Step =
  | { kind: 'sql'; rule: string }
  | {
      kind: 'http'
      service: string
      method: string
      path: string
      expected_status: number | null
      response_schema: unknown
      fields: Record<string, unknown>
      body: unknown
      headers: Record<string, string>
      query: Record<string, unknown>
      path_params: Record<string, unknown>
      extract: Record<string, string>
      confidence: string
    }
export type Scenario = {
  id: string
  name: string
  description: string
  requirements: string[]
  preconditions: string[]
  steps: Step[]
  data: Record<string, unknown>
  priority: string
  limitations: string[]
  setup: string[]
  cleanup: string[]
  enabled: boolean
}
export type Plan = {
  scenarios: Scenario[]
  eligible_ids: string[]
  limitations: string[]
  suggestions: string[]
}
export type StepResult = {
  step: number
  operation: string
  status: Status
  category: string | null
  message: string
  expected: unknown
  actual: unknown
  duration_ms: number
  requirements: string[]
}
export type Result = {
  id: string
  name: string
  status: Status
  steps: StepResult[]
  duration_ms: number
  limitations: string[]
}
export type Diagnosis = {
  evidence: string
  category: string
  observation: string
  hypotheses: string[]
  related: string[]
  recommendation: string
  sources: string[]
}
export type Format = 'markdown' | 'junit' | 'json'
export type Report = {
  system: string
  environment: string
  started_at: string
  duration_ms: number
  planned: number
  executed: number
  counts: Record<Status, number>
  verified: number
  covered: string[]
  uncovered: string[]
  coverage_percent: number | null
  results: Result[]
  diagnostics: Diagnosis[]
  limitations: string[]
  explanation: string | null
}
export type Agents = {
  model: string
  provider: string
  framework: string
  hybrid: string[]
  deterministic: string[]
}
export type Approval =
  { stage: 'PLANNING' } | { stage: 'EXECUTION'; scenario_ids: string[]; remember: boolean }
export const terminal = (run: Run) => ['COMPLETED', 'FAILED', 'CANCELLED'].includes(run.state)
export const stages: Record<Stage, string> = {
  ANALYSIS: 'Анализ',
  PLANNING: 'Планирование',
  EXECUTION: 'Выполнение',
  DIAGNOSTICS: 'Диагностика',
  REPORTING: 'Отчёт',
}
