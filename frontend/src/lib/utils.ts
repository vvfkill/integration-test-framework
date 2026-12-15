import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
export const short = (id: string) => id.slice(0, 8)
export const date = (v: string | null) =>
  v
    ? new Date(v).toLocaleString('ru-RU', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '—'
export const ms = (n: number | null) =>
  n === null
    ? '—'
    : n < 1000
      ? Math.round(n) + ' мс'
      : n < 60000
        ? (n / 1000).toFixed(1) + ' с'
        : Math.floor(n / 60000) + ' мин ' + Math.floor((n % 60000) / 1000) + ' с'
