import type { ActionStatus } from '@/api/client'

export const STATUS_LABEL: Record<ActionStatus, string> = {
  pending_approval: 'Waiting for approval',
  approved: 'Approved',
  executing: 'Sending',
  sent: 'Sent',
  failed: 'Failed',
  rejected: 'Rejected',
  expired: 'Expired',
}

export const CLOSED: ActionStatus[] = ['rejected', 'failed', 'expired']

const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['day', 86_400],
  ['hour', 3_600],
  ['minute', 60],
]

/** "3 minutes ago"; the API sends ISO timestamps in UTC. */
export function timeAgo(iso: string): string {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000
  for (const [unit, size] of STEPS) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit)
  }
  return 'just now'
}

export function humanize(name: string): string {
  const s = name.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** "Sat, 20 Dec 2026, 10:00" in the browser's time zone. */
export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  })
}

/** Split topics typed one per line or comma-separated. */
export function splitTopics(text: string): string[] {
  return text.split(/[\n,]+/).map((t) => t.trim()).filter(Boolean)
}

export function splitAddresses(text: string): string[] {
  return text
    .split(/[\s,;]+/)
    .map((a) => a.trim())
    .filter(Boolean)
}
