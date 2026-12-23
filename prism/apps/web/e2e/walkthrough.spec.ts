/** The demo, clicked through in a real browser against a real server, database and reader. They run in this order. */
import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { allRead, open, signIn, upload } from './steps'

test('a wrong password is refused', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /Neha Kulkarni/ }).click()
  await page.getByLabel('Password').fill('not the password')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
})

test('a reviewer finds a wrong total, corrects it and sends the invoice on', async ({ page }) => {
  await signIn(page, 'Neha Kulkarni')
  await allRead(page)
  await open(page, '02-wrong-total.pdf')
  await expect(page.getByRole('list').getByText(/the grand total says 1,188.00/)).toBeVisible()
  await expect(page.getByRole('complementary', { name: 'Selected value' })).toContainText('Page 1 says 1,188.00')
  await page.getByLabel('Correct value').fill('1180')
  await page.getByLabel('Reason').fill('Supplier confirmed the typo')
  await page.getByRole('button', { name: 'Save correction' }).click()
  await expect(page.getByText(/the grand total says/)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toHaveCount(0)
})

test('a line can be added and removed', async ({ page }) => {
  await signIn(page, 'Neha Kulkarni')
  await open(page, '05-two-pages.pdf')
  const lines = page.locator('table.lines caption')
  const before = Number((await lines.textContent())!.match(/\d+/)![0])
  await page.getByRole('button', { name: 'Add a line' }).click()
  await page.getByLabel('Why is a line missing?').fill('Trying it out')
  await page.getByRole('button', { name: 'Add line', exact: true }).click()
  await expect(lines).toContainText(String(before + 1))
  await page.getByLabel('Reason').fill('It was only a test')
  await page.getByRole('button', { name: `Remove line ${before + 1}` }).click()
  await expect(lines).toContainText(`${before} line`)
})

test('a person says what an unreadable document is', async ({ page }) => {
  await signIn(page, 'Neha Kulkarni')
  await open(page, '09-unreadable-scan.pdf')
  await page.getByLabel('What is this document?').selectOption({ label: 'Supplier invoice' })
  await page.getByRole('button', { name: 'Read it again' }).click()
  await expect(page.locator('table.fields').first()).toContainText('Invoice number', { timeout: 50_000 })
  await expect(page.locator('table.fields').first()).toContainText('Not found')
})

test('an approver accepts a price, and another person approves and exports', async ({ browser }) => {
  const [reviewer, approver] = await Promise.all([browser.newPage(), browser.newPage()])
  await signIn(reviewer, 'Neha Kulkarni')
  await upload(reviewer, '01-correct-total.pdf')
  await open(reviewer, '01-correct-total.pdf')
  await reviewer.getByRole('button', { name: 'Send for approval' }).click()
  await expect(reviewer.getByText('An approver decides next.')).toBeVisible()

  await signIn(approver, 'Farhan Shaikh')
  await open(approver, '01-correct-total.pdf')
  await approver.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(approver.getByText('Approved by Farhan Shaikh.')).toBeVisible()
  await approver.getByRole('link', { name: 'Go to export' }).click()
  await approver.getByRole('button', { name: 'Export 1 invoice' }).click()
  const file = approver.waitForEvent('download')
  await approver.getByRole('link', { name: 'File 1 as CSV' }).click()
  expect(await readFile(await (await file).path(), 'utf8')).toContain('Kestrel Fasteners')
})

test('the keyboard is enough to reach and trace a value', async ({ page }) => {
  await signIn(page, 'Neha Kulkarni')
  await page.getByRole('link', { name: '05-two-pages.pdf' }).focus()
  await page.keyboard.press('Enter')
  const first = page.locator('button.value').first()
  await first.focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('complementary', { name: 'Selected value' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('complementary', { name: 'Selected value' })).toHaveCount(0)
})

for (const width of [1440, 390]) {
  test(`no accessibility faults or sideways scrolling at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 860 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    const check = async (name: string) => {
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze()
      expect.soft(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`), name).toEqual([])
      expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${name}, sideways`).toBeLessThanOrEqual(0)
    }
    await page.goto('/')
    await expect(page.getByText('Demo accounts')).toBeVisible()
    await check('sign in')
    await signIn(page, 'Neha Kulkarni')
    await expect(page.locator('table.documents')).toBeVisible()
    await check('work queue')
    for (const [path, ready] of [['/orders', 'table.orders'], ['/export', 'table.files'], ['/insights', '.insights']]) {
      await page.goto(path!)
      await expect(page.locator(ready!).first()).toBeVisible()
      await check(path!)
    }
    await page.goto('/')
    await open(page, '14-too-many-billed.pdf')
    await expect(page.locator('.finding').first()).toBeVisible()
    await check('review, order')
    await page.getByRole('button', { name: 'Values', exact: true }).click()
    await check('review, values')
  })
}
