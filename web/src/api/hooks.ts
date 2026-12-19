import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Action, type Student, type Template, unwrap } from './client'

const keys = {
  actions: ['actions'] as const,
  action: (id: string) => ['actions', id] as const,
  students: (q: string) => ['students', q] as const,
  templates: ['templates'] as const,
  health: ['health'] as const,
}

// GET /events/stream (SSE) is not built yet, so the queue polls.
const POLL_MS = 5_000

export function useActions() {
  return useQuery({
    queryKey: keys.actions,
    queryFn: async () => (await unwrap(api.GET('/actions'))) as Action[],
    refetchInterval: POLL_MS,
  })
}

export function useAction(id: string) {
  return useQuery({
    queryKey: keys.action(id),
    queryFn: async () =>
      (await unwrap(
        api.GET('/actions/{action_id}', { params: { path: { action_id: id } } }),
      )) as Action,
    refetchInterval: POLL_MS,
  })
}

export function useStudents(q = '') {
  return useQuery({
    queryKey: keys.students(q),
    queryFn: async () =>
      (await unwrap(api.GET('/students', { params: { query: { q } } }))) as Student[],
  })
}

export function useTemplates() {
  return useQuery({
    queryKey: keys.templates,
    queryFn: async () => (await unwrap(api.GET('/templates'))) as Template[],
  })
}

export function useHealth() {
  return useQuery({
    queryKey: keys.health,
    queryFn: () => unwrap(api.GET('/health')),
    refetchInterval: 10_000,
    retry: false,
  })
}

/** After any change, refresh the list and the single action from the server's answer. */
function useActionMutation<V>(fn: (vars: V) => Promise<unknown>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (vars: V) => (await fn(vars)) as Action,
    onSuccess: (action) => {
      qc.setQueryData(keys.action(action.id), action)
      void qc.invalidateQueries({ queryKey: keys.actions })
    },
    onError: () => void qc.invalidateQueries({ queryKey: keys.actions }),
  })
}

export type ProposeEmail = { template_id: string; to: string[]; variables: Record<string, unknown> }

export function useProposeEmail() {
  return useActionMutation((body: ProposeEmail) =>
    unwrap(api.POST('/commands/propose-email', { body })),
  )
}

export type ActionEdit = { subject?: string; html?: string; to?: string[] }

export function useEditAction(id: string) {
  return useActionMutation((body: ActionEdit) =>
    unwrap(api.PATCH('/actions/{action_id}', { params: { path: { action_id: id } }, body })),
  )
}

/** Approve exactly the version the user looked at. A 409 means it changed or was handled. */
export function useApproveAction(id: string) {
  return useActionMutation((version: number) =>
    unwrap(
      api.POST('/actions/{action_id}/approve', {
        params: { path: { action_id: id } },
        body: { version },
      }),
    ),
  )
}

export function useRejectAction(id: string) {
  return useActionMutation(() =>
    unwrap(api.POST('/actions/{action_id}/reject', { params: { path: { action_id: id } } })),
  )
}
