import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it } from 'vitest'

import { manager } from '@/test/fixtures'
import { apiError, server } from '@/test/server'

import { api, ApiError, errorMessage, hasAccessToken, login, logout, refreshSession, unwrap } from './client'

const token = (value: string) => ({ access_token: value, token_type: 'bearer', expires_in: 900, user: manager })

afterEach(async () => {
  server.use(http.post('*/api/v1/auth/logout', () => new HttpResponse(null, { status: 204 })))
  await logout()
})

describe('unwrap and errorMessage', () => {
  it('turns the error envelope into an ApiError', async () => {
    server.use(http.get('*/api/v1/leads/:id', () => apiError(404, 'not_found', 'Lead not found')))
    const error = await unwrap(api.GET('/api/v1/leads/{lead_id}', { params: { path: { lead_id: 'x' } } })).catch(
      (caught: unknown) => caught,
    )
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404, code: 'not_found', message: 'Lead not found', requestId: 'req-test' })
  })

  it('lists each invalid field for validation errors', () => {
    const error = new ApiError(
      422,
      'validation_error',
      'Request validation failed',
      [
        { loc: ['body', 'first_name'], msg: 'Field required' },
        { loc: ['body', 'email'], msg: 'Value error, not a valid email' },
      ],
      null,
    )
    expect(errorMessage(error)).toBe('first name: Field required; email: not a valid email')
  })
})

describe('session handling', () => {
  it('shares one refresh request between concurrent callers', async () => {
    let refreshes = 0
    server.use(
      http.post('*/api/v1/auth/refresh', () => {
        refreshes += 1
        return HttpResponse.json(token('fresh'))
      }),
    )
    const [first, second] = await Promise.all([refreshSession(), refreshSession()])
    expect(refreshes).toBe(1)
    expect(first).toEqual(manager)
    expect(second).toEqual(manager)
    expect(hasAccessToken()).toBe(true)
  })

  it('sends the access token and retries once after refreshing an expired one', async () => {
    const authHeaders: (string | null)[] = []
    server.use(
      http.post('*/api/v1/auth/login', () => HttpResponse.json(token('stale'))),
      http.post('*/api/v1/auth/refresh', () => HttpResponse.json(token('fresh'))),
      http.get('*/api/v1/users', ({ request }) => {
        const header = request.headers.get('Authorization')
        authHeaders.push(header)
        return header === 'Bearer fresh' ? HttpResponse.json([manager]) : apiError(401, 'token_expired', 'Expired')
      }),
    )
    await login('manager@example.test', 'not-a-real-password')
    const users = await unwrap(api.GET('/api/v1/users', {}))
    expect(users).toEqual([manager])
    expect(authHeaders).toEqual(['Bearer stale', 'Bearer fresh'])
  })

  it('returns the 401 when the refresh cookie is no longer valid', async () => {
    server.use(
      http.post('*/api/v1/auth/refresh', () => apiError(401, 'invalid_token', 'Session expired')),
      http.get('*/api/v1/users', () => apiError(401, 'not_authenticated', 'Not authenticated')),
    )
    const error = await unwrap(api.GET('/api/v1/users', {})).catch((caught: unknown) => caught)
    expect(error).toMatchObject({ status: 401, code: 'not_authenticated' })
    expect(hasAccessToken()).toBe(false)
  })

  it('surfaces login failures as ApiError', async () => {
    server.use(http.post('*/api/v1/auth/login', () => apiError(401, 'invalid_credentials', 'Invalid email or password')))
    await expect(login('manager@example.test', 'wrong')).rejects.toMatchObject({ message: 'Invalid email or password' })
  })
})
