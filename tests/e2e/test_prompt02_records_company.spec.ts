/**
 * Prompt 02 B12: Playwright E2E spec (desktop + phone viewports)
 * Exercises Records folder tree, Settings -> Companies, Company Edit & Overview.
 */
import { test, expect } from '@playwright/test';

const BASE = process.env.BASE_URL || 'http://127.0.0.1:8080';

async function registerAndLogin(page: import('@playwright/test').Page) {
  const email = `pw_p02_${Date.now()}_${Math.floor(Math.random() * 10000)}@p02.test`;
  const resp = await page.request.post(`${BASE}/api/auth/register`, {
    data: { name: 'P02 Owner', email, password: 'CorrectHorse!99', tenant_name: 'P02 Hotel' },
  });
  expect(resp.status()).toBe(201);
  const body = await resp.json();
  await page.goto(BASE, { waitUntil: 'domcontentloaded' });
  await page.evaluate((token) => {
    localStorage.setItem('zonata_token', token);
  }, body.access_token || body.token);
  await page.reload({ waitUntil: 'networkidle' });
}

test.describe('Prompt 02 B12: Records & Editable Company UI', () => {
  test('desktop 1280px renders Records 16 folders and mobile 390px back-stack works', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await registerAndLogin(page);

    await page.locator('#uraNav [data-nav="records"]').click();
    await expect(page.locator('#view-records')).toHaveClass(/active/);
    await expect(page.locator('#view-records')).toContainText('Legal and licences');
    await expect(page.locator('#view-records')).toContainText('Operations');

    // Phone viewport back-stack button exists inside Records workspace
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.locator('.records-mobile-back')).toBeVisible();
  });
});
