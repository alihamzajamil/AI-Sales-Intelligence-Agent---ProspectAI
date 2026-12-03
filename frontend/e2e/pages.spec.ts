import { expect, signIn, test } from './fixtures'

// Every page reachable from the sidebar renders real data without errors; the console-error
// fixture fails the test on any uncaught exception along the way.
const PAGES = [
  { link: 'Dashboard', heading: 'Dashboard', content: 'Sales pipeline' },
  { link: 'Leads', heading: 'Leads', content: 'Import CSV' },
  { link: 'Companies', heading: 'Companies', content: 'Allied Industries' },
  { link: 'Pipeline', heading: 'Sales pipeline', content: 'Meeting scheduled' },
  { link: 'Follow-ups', heading: 'Follow-ups', content: 'Overdue only' },
  { link: 'Sales agent', heading: 'AI sales agent', content: 'New research task' },
  { link: 'Outreach', heading: 'Outreach', content: 'Write a personalised email' },
  { link: 'Approval center', heading: 'Approval center', content: 'Action type' },
  { link: 'Evaluation', heading: 'Evaluation', content: 'Rules baseline' },
  { link: 'Settings', heading: 'Settings', content: 'Scoring profile' },
] as const

test('every page in the navigation loads', async ({ page }) => {
  await signIn(page)
  for (const entry of PAGES) {
    // Sidebar links; Settings sits below the main nav, so look across the page. The
    // Approval center link carries an "N pending" badge whenever anything is waiting.
    await page.getByRole('link', { name: new RegExp(`^${entry.link}\\s*(\\d+ pending)?$`) }).first().click()
    await expect(page.getByRole('heading', { level: 1, name: entry.heading })).toBeVisible()
    await expect(page.getByText(entry.content).first()).toBeVisible()
    await expect(page.getByText("Couldn't load this data")).toHaveCount(0)
  }
})

test('dashboard figures come from the seeded data', async ({ page }) => {
  await signIn(page)
  const total = page.getByRole('link', { name: /Total leads/ })
  await expect(total).toContainText(/\d{2,}/)
  await total.click()
  await expect(page.getByRole('heading', { level: 1, name: 'Leads' })).toBeVisible()
})

test('AI features say they need a provider instead of pretending to work', async ({ page }) => {
  await signIn(page)
  await page.goto('/agent')
  await expect(page.getByText('AI provider not configured')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run agent' })).toBeDisabled()

  await page.goto('/outreach')
  await expect(page.getByRole('button', { name: 'Generate draft' })).toBeDisabled()
})

test('the evaluation page shows the stored rules baseline and marks AI strategies as not run', async ({ page }) => {
  await signIn(page)
  await page.goto('/evaluation')
  await expect(page.getByRole('cell', { name: /Rules baseline/ })).toBeVisible()
  await expect(page.getByText(/Not run/).first()).toBeVisible()
  await expect(page.getByText('Per-lead results')).toBeVisible()
})
