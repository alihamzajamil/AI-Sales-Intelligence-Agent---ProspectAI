import { expect, signIn, test, USERS } from './fixtures'

test.describe('authentication', () => {
  test('protected pages redirect to sign-in, then back after signing in', async ({ page }) => {
    await page.goto('/leads')
    await expect(page).toHaveURL(/\/login$/)
    await page.getByLabel('Email').fill(USERS.manager.email)
    await page.getByLabel('Password').fill(process.env.E2E_PASSWORD ?? '')
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page.getByRole('heading', { level: 1, name: 'Leads' })).toBeVisible()
  })

  test('wrong password shows an error and stays signed out', async ({ page }) => {
    await page.goto('/login')
    await page.getByLabel('Email').fill(USERS.manager.email)
    await page.getByLabel('Password').fill('definitely-not-the-password')
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page.getByRole('alert')).toContainText(/invalid/i)
    await expect(page).toHaveURL(/\/login$/)
  })

  test('the session survives a reload and sign-out ends it', async ({ page }) => {
    await signIn(page)
    // The access token is memory-only; the reload proves the refresh cookie restores it.
    await page.reload()
    await expect(page.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeVisible()

    await page.getByRole('button', { name: new RegExp(USERS.manager.name) }).click()
    await page.getByRole('menuitem', { name: 'Sign out' }).click()
    await expect(page).toHaveURL(/\/login$/)

    // The refresh cookie was revoked server-side, so a reload stays signed out.
    await page.goto('/')
    await expect(page).toHaveURL(/\/login$/)
  })
})
