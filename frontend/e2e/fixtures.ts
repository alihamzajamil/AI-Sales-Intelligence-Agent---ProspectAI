import { test as base, expect, type Page } from '@playwright/test'

/** Seeded demo users (backend/app/db/seed/generator.py). */
export const USERS = {
  admin: { email: 'admin@prospectai.example', name: 'Jordan Blake' },
  manager: { email: 'manager@prospectai.example', name: 'Priya Raman' },
  rep: { email: 'sam.ortiz@prospectai.example', name: 'Sam Ortiz' },
} as const

export type Role = keyof typeof USERS

export function demoPassword(): string {
  const password = process.env.E2E_PASSWORD
  if (!password) throw new Error('E2E_PASSWORD is not set; run the suite through scripts/e2e.sh')
  return password
}

/**
 * Signs in through the login form. Each test signs in afresh: refresh tokens rotate and a
 * replayed one revokes the session, so a saved browser state can't be shared between tests.
 */
export async function signIn(page: Page, role: Role = 'manager') {
  await page.goto('/login')
  await page.getByLabel('Email').fill(USERS[role].email)
  await page.getByLabel('Password').fill(demoPassword())
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeVisible()
}

/** A suffix that keeps records created by one run distinct from earlier runs. */
export function uniqueSuffix(): string {
  return Date.now().toString(36)
}

/**
 * Fails a test on uncaught page errors and console errors. Failed network requests are left
 * out: the browser logs expected ones too, such as the 401 from the session check on the
 * login page, and the tests assert on what the user sees instead.
 */
export const test = base.extend<{ consoleErrors: string[] }>({
  consoleErrors: [
    async ({ page }, use) => {
      const errors: string[] = []
      page.on('pageerror', (error) => errors.push(error.message))
      page.on('console', (message) => {
        if (message.type() === 'error' && !message.text().startsWith('Failed to load resource')) {
          errors.push(message.text())
        }
      })
      await use(errors)
      expect(errors, 'console errors').toEqual([])
    },
    { auto: true },
  ],
})

export { expect }
