import type { ActionStatus } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { STATUS_LABEL } from '@/lib/format'

const TONE: Record<ActionStatus, string> = {
  pending_approval: 'bg-amber-100 text-amber-900 dark:bg-amber-500/20 dark:text-amber-200',
  approved: 'bg-sky-100 text-sky-900 dark:bg-sky-500/20 dark:text-sky-200',
  executing: 'bg-sky-100 text-sky-900 dark:bg-sky-500/20 dark:text-sky-200',
  sent: 'bg-emerald-100 text-emerald-900 dark:bg-emerald-500/20 dark:text-emerald-200',
  failed: 'bg-destructive/10 text-destructive',
  rejected: 'bg-muted text-muted-foreground',
  expired: 'bg-muted text-muted-foreground',
}

export function StatusBadge({ status }: { status: ActionStatus }) {
  return (
    <Badge variant="secondary" className={TONE[status]}>
      {STATUS_LABEL[status]}
    </Badge>
  )
}
