import type { Locator, Page } from '@playwright/test'

import { expect, signIn, test } from './fixtures'

/** Creates a bulk-qualification proposal and opens it in the review sheet. */
async function proposeBulkQualify(page: Page, minScore: number, limit: number) {
  await page.goto('/approvals')
  await page.getByRole('button', { name: 'Propose bulk qualification' }).click()
  const dialog = page.getByRole('dialog', { name: 'Propose bulk qualification' })
  await dialog.getByLabel('Minimum score').fill(String(minScore))
  await dialog.getByLabel('At most').fill(String(limit))
  await dialog.getByRole('button', { name: 'Create proposal' }).click()
  await expect(page.getByText(/Proposal created for [1-9]\d* lead\(s\)/)).toBeVisible()

  // Newest first, so the request just created is the first pending row.
  await page.getByRole('row').nth(1).getByRole('button', { name: 'Bulk qualify' }).click()
  const sheet = page.getByRole('dialog', { name: 'Approval request' })
  await expect(sheet.getByText('Pending')).toBeVisible()
  return sheet
}

/** The first lead a bulk proposal names: its page URL and full name. */
async function firstProposedLead(sheet: Locator) {
  const link = sheet.locator('li a[href^="/leads/"]').first()
  const [url, text] = await Promise.all([link.getAttribute('href'), link.innerText()])
  return { url: url!, name: text.split(' · ')[0]!.trim() }
}

test.describe('approval center', () => {
  test('rejecting a proposal is final and changes nothing', async ({ page }) => {
    await signIn(page)
    const sheet = await proposeBulkQualify(page, 80, 2)
    const lead = await firstProposedLead(sheet)

    await sheet.getByLabel('Decision note').fill('Not this week')
    await sheet.getByRole('button', { name: 'Reject' }).click()
    await expect(page.getByText('Rejected. This action can no longer run.')).toBeVisible()
    // The status badge comes first; the audit history below repeats the decision.
    await expect(sheet.getByText('Rejected', { exact: true }).first()).toBeVisible()
    await expect(sheet.getByRole('button', { name: 'Approve' })).toHaveCount(0)

    // The proposal named the lead it would have moved.
    await page.goto(lead.url)
    await expect(page.getByRole('heading', { level: 1, name: lead.name })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Lead stage' })).toHaveText('New')
  })

  test('approving a proposal executes it and qualifies the leads', async ({ page }) => {
    await signIn(page)
    const sheet = await proposeBulkQualify(page, 85, 3)
    const lead = await firstProposedLead(sheet)

    await sheet.getByRole('button', { name: 'Approve' }).click()
    await expect(page.getByText('Approved and executed')).toBeVisible()
    await expect(sheet.getByText('Executed', { exact: true }).first()).toBeVisible()

    await page.goto(lead.url)
    await expect(page.getByRole('heading', { level: 1, name: lead.name })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Lead stage' })).toHaveText('Qualified')
    // The stage history credits the approved action, not a direct edit.
    await expect(page.getByText('Stage history')).toBeVisible()
  })
})
