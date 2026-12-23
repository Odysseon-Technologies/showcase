/** The second workspace: the same engine, other rules. */
import { expect, test } from '@playwright/test'
import { allRead, open, signIn, upload } from './steps'

test('a freight bill waits for its delivery note', async ({ page }) => {
  await signIn(page, 'Sam Pinto')
  await allRead(page)
  await expect(page.getByRole('link', { name: 'Orders' })).toHaveCount(0)
  await open(page, '36-freight-bill.pdf')
  await expect(page.getByText('There is no delivery note for shipment SHP-2041 yet.')).toBeVisible()
  await page.getByRole('link', { name: 'Work queue' }).click()
  await upload(page, '41-delivery-note.pdf')
  await open(page, '36-freight-bill.pdf')
  await expect(page.getByText('Every check passed.')).toBeVisible()
  await expect(page.getByRole('link', { name: '41-delivery-note.pdf' })).toBeVisible()
})
