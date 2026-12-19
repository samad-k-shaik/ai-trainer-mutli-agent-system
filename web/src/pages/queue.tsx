import { Inbox, SquarePen } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'

import type { Action } from '@/api/client'
import { useActions } from '@/api/hooks'
import { CommandBox } from '@/components/command-box'
import { PageHeader } from '@/components/page-header'
import { ErrorAlert, LoadingRows } from '@/components/query-state'
import { StatusBadge } from '@/components/status-badge'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { CLOSED, timeAgo } from '@/lib/format'

const FILTERS = {
  pending: { label: 'Pending', match: (a: Action) => a.status === 'pending_approval' },
  sent: { label: 'Sent', match: (a: Action) => a.status === 'sent' },
  closed: { label: 'Closed', match: (a: Action) => CLOSED.includes(a.status) },
  all: { label: 'All', match: () => true },
} as const

type Filter = keyof typeof FILTERS

export function QueuePage() {
  const [params, setParams] = useSearchParams()
  const filter = (params.get('show') as Filter | null) ?? 'pending'
  const { data, isPending, error } = useActions()

  const sorted = [...(data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const shown = sorted.filter(FILTERS[filter]?.match ?? FILTERS.pending.match)

  return (
    <>
      <PageHeader
        title="Approval queue"
        description="Drafts the agent proposed. Open one to review, edit, then approve or reject it."
        actions={
          <Button asChild>
            <Link to="/compose">
              <SquarePen /> New draft
            </Link>
          </Button>
        }
      />

      <CommandBox />

      <Tabs value={filter} onValueChange={(v) => setParams(v === 'pending' ? {} : { show: v })}>
        <TabsList className="mb-4">
          {(Object.keys(FILTERS) as Filter[]).map((key) => (
            <TabsTrigger key={key} value={key}>
              {FILTERS[key].label}
              <span className="ml-1 text-muted-foreground tabular-nums">
                {sorted.filter(FILTERS[key].match).length}
              </span>
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {isPending ? (
        <LoadingRows />
      ) : error ? (
        <ErrorAlert error={error} />
      ) : shown.length === 0 ? (
        <EmptyState filter={filter} />
      ) : (
        <ul className="divide-y rounded-lg border">
          {shown.map((a) => (
            <ActionRow key={a.id} action={a} />
          ))}
        </ul>
      )}
    </>
  )
}

function ActionRow({ action: a }: { action: Action }) {
  return (
    <li>
      <Link
        to={`/actions/${a.id}`}
        className="flex flex-col gap-1 px-4 py-3 hover:bg-muted/50 sm:flex-row sm:items-center sm:gap-4"
      >
        <div className="min-w-0 flex-1">
          <div className="truncate font-medium">{a.payload.subject}</div>
          <div className="truncate text-sm text-muted-foreground">
            To {a.payload.to.join(', ')} · {a.payload.template_id} · v{a.version}
          </div>
        </div>
        <div className="flex items-center gap-3 text-sm text-muted-foreground">
          <span className="whitespace-nowrap">{timeAgo(a.created_at)}</span>
          <StatusBadge status={a.status} />
        </div>
      </Link>
    </li>
  )
}

function EmptyState({ filter }: { filter: Filter }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed px-6 py-14 text-center">
      <Inbox className="size-8 text-muted-foreground" />
      <div className="font-medium">
        {filter === 'pending' ? 'Nothing waiting for approval' : 'No actions here yet'}
      </div>
      <p className="max-w-sm text-sm text-muted-foreground">
        Drafts appear here when you compose one or when the agent proposes one. Nothing is sent
        until you approve it.
      </p>
      <Button asChild variant="outline">
        <Link to="/compose">Compose a draft</Link>
      </Button>
    </div>
  )
}
