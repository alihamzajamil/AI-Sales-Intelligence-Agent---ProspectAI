import createClient from 'openapi-fetch'

import type { components, paths } from './schema'

type TokenResponse = components['schemas']['TokenResponse']
export type CurrentUser = components['schemas']['UserRead']

const AUTH_PATH = '/api/v1/auth/'

/** Error raised for any non-2xx API response, carrying the backend's error envelope. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown
  readonly requestId: string | null

  constructor(status: number, code: string, message: string, details: unknown, requestId: string | null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.requestId = requestId
  }
}

interface ErrorEnvelope {
  error?: { code?: string; message?: string; details?: unknown; request_id?: string }
}

function toApiError(status: number, body: unknown): ApiError {
  const envelope = (body ?? {}) as ErrorEnvelope
  const error = envelope.error ?? {}
  return new ApiError(
    status,
    error.code ?? 'unknown_error',
    error.message ?? `Request failed with status ${status}`,
    error.details,
    error.request_id ?? null,
  )
}

/**
 * Session state for the current tab.
 *
 * The access token lives only in memory, so it is gone on reload and never readable from
 * storage by injected scripts. The refresh token is an httpOnly cookie the browser sends
 * to `/api/v1/auth/*` only; `refreshSession` trades it for a new access token.
 */
type SessionListener = (user: CurrentUser | null) => void

let accessToken: string | null = null
let refreshInFlight: Promise<CurrentUser | null> | null = null
const listeners = new Set<SessionListener>()

function setSession(token: TokenResponse | null): CurrentUser | null {
  accessToken = token?.access_token ?? null
  const user = token?.user ?? null
  listeners.forEach((listener) => listener(user))
  return user
}

export function onSessionChange(listener: SessionListener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function hasAccessToken(): boolean {
  return accessToken !== null
}

const baseUrl = import.meta.env.VITE_API_BASE_URL ?? window.location.origin

async function postAuth(path: string, body?: unknown): Promise<Response> {
  return fetch(`${baseUrl}${AUTH_PATH}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
}

/**
 * Exchange the refresh cookie for a new access token.
 *
 * Refresh tokens rotate and the backend revokes the whole token family if a used one is
 * presented again, so concurrent callers must share one request rather than racing.
 */
export function refreshSession(): Promise<CurrentUser | null> {
  refreshInFlight ??= (async () => {
    try {
      const response = await postAuth('refresh')
      if (!response.ok) return setSession(null)
      return setSession((await response.json()) as TokenResponse)
    } finally {
      refreshInFlight = null
    }
  })()
  return refreshInFlight
}

export async function login(email: string, password: string): Promise<CurrentUser> {
  const response = await postAuth('login', { email, password })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) throw toApiError(response.status, body)
  return setSession(body as TokenResponse) as CurrentUser
}

export async function logout(): Promise<void> {
  try {
    await postAuth('logout')
  } finally {
    setSession(null)
  }
}

function withToken(request: Request): Request {
  if (accessToken) request.headers.set('Authorization', `Bearer ${accessToken}`)
  return request
}

/** Sends a request with the access token, refreshing it once if it has expired. */
async function authorizedFetch(request: Request): Promise<Response> {
  // The body stream is consumed by the first attempt, so keep a copy for the retry.
  const retry = request.clone()
  const response = await fetch(withToken(request))
  if (response.status !== 401 || new URL(request.url).pathname.startsWith(AUTH_PATH)) {
    return response
  }
  const user = await refreshSession()
  if (!user) return response
  return fetch(withToken(retry))
}

export const api = createClient<paths>({ baseUrl, fetch: authorizedFetch, credentials: 'include' })

interface FetchResult<T> {
  data?: T
  error?: unknown
  response: Response
}

/** Returns the response body or throws an `ApiError`, for use in query and mutation functions. */
export async function unwrap<T>(call: Promise<FetchResult<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw toApiError(response.status, error)
  return data as T
}

interface ValidationDetail {
  loc?: (string | number)[]
  msg?: string
}

/** A message fit to show the user; validation failures list each invalid field. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError && error.code === 'validation_error' && Array.isArray(error.details)) {
    const fields = (error.details as ValidationDetail[]).map((detail) => {
      // Drop the "body"/"query" prefix; the field name is what the user recognises.
      const field = (detail.loc ?? []).slice(1).join('.').replace(/_/g, ' ')
      const message = (detail.msg ?? 'is invalid').replace(/^Value error, /, '')
      return field ? `${field}: ${message}` : message
    })
    if (fields.length > 0) return fields.join('; ')
  }
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return 'Something went wrong.'
}
