import createClient from 'openapi-fetch'

import type { components, paths } from './schema'

/**
 * Pydantic `default_factory` fields show up as optional in FastAPI's schema, but the server
 * always fills them in responses.
 */
type Filled<T, K extends keyof T> = Omit<T, K> & { [P in K]-?: NonNullable<T[P]> }

type Schemas = components['schemas']
export type Action = Filled<
  Schemas['Action'],
  'id' | 'provider_refs' | 'created_at' | 'updated_at'
>
export type ActionStatus = Schemas['ActionStatus']
export type Student = Filled<Schemas['Student'], 'id'>
export type Session = Filled<
  Schemas['Session'],
  'id' | 'topics_covered' | 'student_notes' | 'created_at' | 'updated_at'
>

/** GET /templates has no response_model yet, so its shape is declared here. */
export type Template = {
  id: string
  kind: string
  subject: string
  required: string[]
  lists: string[]
  links: string[]
}

/** Dev: "/api" goes through the Vite proxy. Prod: the Cloud Run URL. */
export const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'

export const api = createClient<paths>({ baseUrl: API_BASE })

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type FastApiError = { detail?: string | { loc?: unknown[]; msg?: string }[] }

function messageOf(error: unknown, fallback: string): string {
  const detail = (error as FastApiError | undefined)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((d) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`).join('; ')
  }
  return fallback
}

/** Turn an openapi-fetch result into data or a thrown ApiError. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call
  if (error !== undefined || data === undefined) {
    throw new ApiError(response.status, messageOf(error, response.statusText))
  }
  return data
}
