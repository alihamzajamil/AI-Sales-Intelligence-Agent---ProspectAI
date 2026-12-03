import type { Page } from '@playwright/test'

import { expect, signIn, test } from './fixtures'

// Captures the README screenshots from the seeded stack:
//   E2E_SCREENSHOTS=1 scripts/e2e.sh --project=screenshots
const OUT = '../docs/screenshots'

/** Waits for data to settle and finishes animations, so no shot shows a loading state. */
async function shot(page: Page, name: string) {
  await page.waitForLoadState('networkidle')
  await expect(page.locator('[data-slot=skeleton]')).toHaveCount(0)
  await page.screenshot({ path: `${OUT}/${name}.png`, animations: 'disabled' })
}

test('README screenshots', async ({ page }) => {
  await signIn(page)
  await shot(page, 'dashboard')

  await page.goto('/leads?stage=qualified&qualification=high&sort=-latest_score')
  await expect(page.getByRole('row').nth(1)).toBeVisible()
  await shot(page, 'leads')

  await page.getByRole('row').nth(1).getByRole('link').first().click()
  await expect(page.getByText('Recommended action:')).toBeVisible()
  await shot(page, 'lead-detail')

  await page.goto('/pipeline')
  await shot(page, 'pipeline')

  await page.goto('/approvals')
  await page.getByRole('button', { name: 'Propose bulk qualification' }).click()
  const dialog = page.getByRole('dialog', { name: 'Propose bulk qualification' })
  await dialog.getByLabel('At most').fill('8')
  await dialog.getByRole('button', { name: 'Create proposal' }).click()
  // Let the confirmation toast clear so it doesn't cover the audit trail.
  const toast = page.getByText(/Proposal created for/)
  await expect(toast).toBeVisible()
  await expect(toast).toBeHidden({ timeout: 10_000 })
  await page.getByRole('row').nth(1).getByRole('button', { name: 'Bulk qualify' }).click()
  await expect(page.getByRole('dialog', { name: 'Approval request' }).locator('li a[href^="/leads/"]').first()).toBeVisible()
  await shot(page, 'approvals')

  await page.goto('/evaluation')
  await expect(page.getByText('Per-lead results')).toBeVisible()
  await shot(page, 'evaluation')
})
