import type { ReactNode } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { AlertCircle, Inbox, LoaderCircle, Search, X, type LucideIcon } from 'lucide-react'
import { Button } from './ui/button'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'
export function Heading({
  title,
  subtitle,
  children,
}: {
  title: string
  subtitle?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="heading">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted mt-1.5">{subtitle}</p>}
      </div>
      <div className="actions">{children}</div>
    </div>
  )
}
export function Loading() {
  return (
    <div className="empty" role="status">
      <LoaderCircle className="animate-spin text-primary" />
      Загрузка данных…
    </div>
  )
}
export function Failure({ error, retry }: { error: Error | null; retry?: () => void }) {
  if (!error) return null
  return (
    <div className="notice danger" role="alert">
      <AlertCircle size={18} />
      <span className="flex-1">
        {error instanceof ApiError && error.status > 0 ? 'HTTP ' + error.status + ' · ' : ''}
        {error.message}
      </span>
      {retry && (
        <Button variant="outline" size="sm" onClick={retry}>
          Повторить
        </Button>
      )}
    </div>
  )
}
export function Empty({
  title,
  hint,
  icon: Icon = Inbox,
  children,
}: {
  title: string
  hint?: string
  icon?: LucideIcon
  children?: ReactNode
}) {
  return (
    <div className="empty">
      <span className="tile">
        <Icon size={22} />
      </span>
      <strong>{title}</strong>
      {hint && <p>{hint}</p>}
      {children}
    </div>
  )
}
export function Modal({
  title,
  children,
  onClose,
}: {
  title: string
  children: ReactNode
  onClose: () => void
}) {
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v) onClose()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="modal stack" aria-describedby={undefined}>
          <div className="row">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Закрыть">
                <X />
              </Button>
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
const labels: Record<string, string> = {
  CREATED: 'Создан',
  RUNNING: 'Выполняется',
  WAITING_FOR_APPROVAL: 'Ждёт подтверждения',
  COMPLETED: 'Завершён',
  CANCELLED: 'Отменён',
  FAILED: 'Сбой',
  PASSED: 'Успешно',
  SKIPPED: 'Пропущено',
  BLOCKED: 'Заблокировано',
  ERROR: 'Ошибка',
}
export function Badge({ value, children }: { value: string; children?: ReactNode }) {
  return <span className={cn('badge', value)}>{children ?? labels[value] ?? value}</span>
}
export function SearchBox({
  value,
  onChange,
  placeholder = 'Поиск',
}: {
  value: string
  onChange: (s: string) => void
  placeholder?: string
}) {
  return (
    <div className="search">
      <Search size={16} />
      <input
        aria-label={placeholder}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  )
}
export function Json({ value }: { value: unknown }) {
  return <pre>{JSON.stringify(value, null, 2)}</pre>
}
export function Notes({ items, title = 'Ограничения' }: { items: string[]; title?: string }) {
  return items.length ? (
    <details className="notes">
      <summary>
        {title} · {items.length}
      </summary>
      <ul className="list-disc pl-5">
        {items.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ul>
    </details>
  ) : null
}
