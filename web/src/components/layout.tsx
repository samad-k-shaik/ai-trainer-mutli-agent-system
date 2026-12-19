import { FileText, Inbox, NotebookPen, Settings, SquarePen, Users } from 'lucide-react'
import { NavLink, Outlet } from 'react-router'

import { useActions, useHealth } from '@/api/hooks'
import { cn } from '@/lib/utils'

const NAV = [
  { to: '/', label: 'Approval queue', icon: Inbox, end: true },
  { to: '/compose', label: 'Compose', icon: SquarePen },
  { to: '/students', label: 'Students', icon: Users },
  { to: '/sessions', label: 'Sessions', icon: NotebookPen },
  { to: '/templates', label: 'Templates', icon: FileText },
  { to: '/settings', label: 'Settings', icon: Settings },
]

function PendingCount() {
  const { data } = useActions()
  const n = data?.filter((a) => a.status === 'pending_approval').length ?? 0
  if (!n) return null
  return (
    <span className="ml-auto rounded-full bg-amber-500 px-1.5 text-xs font-medium text-white tabular-nums">
      {n}
    </span>
  )
}

function ApiStatus() {
  const { isSuccess, isError } = useHealth()
  return (
    <div className="flex items-center gap-2 px-3 text-xs text-muted-foreground">
      <span
        className={cn(
          'size-2 rounded-full',
          isSuccess && 'bg-emerald-500',
          isError && 'bg-destructive',
          !isSuccess && !isError && 'bg-muted-foreground/40',
        )}
      />
      {isSuccess ? 'API connected' : isError ? 'API unreachable' : 'Checking API…'}
    </div>
  )
}

export function Layout() {
  return (
    <div className="flex min-h-svh flex-col md:flex-row">
      <aside className="flex shrink-0 flex-col gap-4 border-b bg-sidebar p-3 md:w-60 md:border-r md:border-b-0">
        <div className="px-3 pt-1">
          <div className="text-sm font-semibold">Training Assistant</div>
          <div className="text-xs text-muted-foreground">Nothing sends without your approval</div>
        </div>
        <nav className="flex gap-1 overflow-x-auto md:flex-col">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-2 rounded-md px-3 py-2 text-sm whitespace-nowrap text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground',
                  isActive && 'bg-sidebar-accent font-medium text-sidebar-accent-foreground',
                )
              }
            >
              <Icon className="size-4" />
              {label}
              {to === '/' && <PendingCount />}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto hidden md:block">
          <ApiStatus />
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-8">
        <div className="mx-auto max-w-5xl">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
