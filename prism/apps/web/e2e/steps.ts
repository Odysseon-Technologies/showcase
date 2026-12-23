import { expect, type Page } from '@playwright/test'
import { join } from 'node:path'

export const DOCUMENTS = join(import.meta.dirname, '../../../fixtures/documents')

export async function signIn(page: Page, name: string) {
  await page.goto('/')
  await page.getByRole('button', { name }).click()
  await page.getByLabel('Password').fill(process.env.PRISM_DEMO_PASSWORD!)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

export const open = (page: Page, file: string) => page.getByRole('link', { name: file }).click()

export async function allRead(page: Page) {
  await expect(page.locator('table.documents')).toBeVisible()
  await expect(page.getByRole('row').filter({ hasText: /Waiting|Reading/ })).toHaveCount(0, { timeout: 100_000 })
}

/** Uploads a sample and waits until PRISM has read it. */
export async function upload(page: Page, file: string) {
  await page.locator('input[type=file]').setInputFiles(join(DOCUMENTS, file))
  const row = page.getByRole('row').filter({ hasText: file })
  await expect(row.first()).toContainText(/Checks passed|Needs review/, { timeout: 55_000 })
}
