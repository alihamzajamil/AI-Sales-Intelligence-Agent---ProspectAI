import { expect, signIn, test } from './fixtures'

test.describe('role-based access', () => {
  test('sales reps get no manager or admin actions', async ({ page }) => {
    await signIn(page, 'rep')

    await page.goto('/approvals')
    await expect(page.getByRole('heading', { level: 1, name: 'Approval center' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Propose bulk qualification' })).toHaveCount(0)

    await page.goto('/settings?tab=users')
    await expect(page.getByRole('tab', { name: 'Users' })).toHaveCount(0)
    await expect(page.getByRole('tab', { name: 'Lead scoring' })).toHaveAttribute('aria-selected', 'true')
  })

  test('admins can manage users', async ({ page }) => {
    await signIn(page, 'admin')
    await page.goto('/settings?tab=users')
    await expect(page.getByRole('tab', { name: 'Users' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByText('sam.ortiz@prospectai.example')).toBeVisible()
  })
})
