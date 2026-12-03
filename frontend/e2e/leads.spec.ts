import { expect, signIn, test, uniqueSuffix } from './fixtures'

test.describe('leads', () => {
  test('filters the list through the URL and opens a scored lead', async ({ page }) => {
    await signIn(page)
    await page.goto('/leads?stage=qualified&qualification=high&sort=-latest_score')
    await expect(page.getByRole('heading', { level: 1, name: 'Leads' })).toBeVisible()

    const firstLead = page.getByRole('row').nth(1).getByRole('link').first()
    const name = await firstLead.innerText()
    await firstLead.click()

    await expect(page.getByRole('heading', { level: 1, name })).toBeVisible()
    await expect(page.getByText('Recommended action:')).toBeVisible()
    await expect(page.getByRole('table', { name: 'Score breakdown by criterion' })).toBeVisible()

    // A rules rescore is deterministic and needs no AI provider.
    await page.getByRole('button', { name: 'Rules score' }).click()
    await expect(page.getByText(/^Scored \d+ \((high|medium|low)\)$/)).toBeVisible()
    await expect(page.getByText('Score history')).toBeVisible()
  })

  test('create a lead, move it through the pipeline, follow up and delete it', async ({ page }) => {
    const suffix = uniqueSuffix()
    const email = `e2e.${suffix}@allied-industries.example`
    await signIn(page)

    await page.goto('/leads')
    await page.getByRole('button', { name: 'New lead' }).click()
    const dialog = page.getByRole('dialog', { name: 'New lead' })
    await dialog.getByLabel('First name').fill('Avery')
    await dialog.getByLabel('Last name').fill(`Tester ${suffix}`)
    await dialog.getByLabel('Email').fill(email)
    await dialog.getByLabel('Job title').fill('Finance Director')
    await dialog.getByRole('combobox', { name: 'Company' }).click()
    await page.getByLabel('Search companies').fill('Allied Industries')
    await page.getByRole('option', { name: /Allied Industries/ }).click()
    await dialog.getByRole('button', { name: 'Create lead' }).click()
    await expect(page.getByText('Lead created')).toBeVisible()

    await page.getByLabel('Search leads').fill(email)
    await page.getByRole('link', { name: `Avery Tester ${suffix}` }).click()
    await expect(page.getByRole('heading', { level: 1, name: `Avery Tester ${suffix}` })).toBeVisible()

    // Stage change, recorded in the history.
    await page.getByRole('combobox', { name: 'Lead stage' }).click()
    await page.getByRole('option', { name: 'Contacted' }).click()
    await expect(page.getByText('Moved to Contacted')).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Lead stage' })).toHaveText('Contacted')

    // A follow-up created from the lead, then completed.
    await page.getByRole('button', { name: 'Add' }).click()
    const taskDialog = page.getByRole('dialog', { name: 'New follow-up' })
    await taskDialog.getByLabel('Title').fill(`Send case study ${suffix}`)
    await taskDialog.getByRole('button', { name: 'Create follow-up' }).click()
    await expect(page.getByText('Follow-up created')).toBeVisible()
    await expect(page.getByText(`Send case study ${suffix}`)).toBeVisible()
    await page.getByRole('button', { name: 'Done' }).click()
    await expect(page.getByText('Marked as done')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Done' })).toHaveCount(0)

    // Managers can delete; the lead is gone afterwards.
    await page.getByRole('button', { name: 'Delete lead' }).click()
    await page.getByRole('alertdialog').getByRole('button', { name: 'Delete lead' }).click()
    await expect(page.getByText('Lead deleted')).toBeVisible()
    await expect(page.getByRole('heading', { level: 1, name: 'Leads' })).toBeVisible()
    await page.getByLabel('Search leads').fill(email)
    await expect(page.getByText('No leads match these filters')).toBeVisible()
  })
})
