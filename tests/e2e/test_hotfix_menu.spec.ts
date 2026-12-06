import { test, expect } from '@playwright/test';

const BASE = process.env.BASE_URL || 'http://127.0.0.1:8080';

async function signUpAndEnterWorkspace(page: import('@playwright/test').Page) {
  const email = `pw_hotfix_${Date.now()}_${Math.floor(Math.random() * 10000)}@hotfix.test`;
  const resp = await page.request.post(`${BASE}/api/auth/register`, {
    data: {
      name: 'Hotfix Owner',
      email,
      password: 'CorrectHorse!99',
      tenant_name: 'Hotfix Workspace',
    },
  });
  expect(resp.status()).toBe(201);
  const body = await resp.json();
  await page.goto(BASE, { waitUntil: 'domcontentloaded' });
  await page.evaluate((token) => {
    localStorage.setItem('zonata_token', token);
  }, body.token);
  await page.reload({ waitUntil: 'networkidle' });
}

test.describe('Prompt 01 H4: Records and Owner cockpit in menu', () => {
  test('desktop 1280px sidebar exposes Owner cockpit and Records', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await signUpAndEnterWorkspace(page);

    const ownerBtn = page.locator('#uraNav [data-nav="owner"]');
    const recordsBtn = page.locator('#uraNav [data-nav="records"]');
    await expect(ownerBtn).toBeVisible();
    await expect(recordsBtn).toBeVisible();

    await ownerBtn.click();
    await expect(page.locator('#view-owner')).toHaveClass(/active/);

    await recordsBtn.click();
    await expect(page.locator('#view-records')).toHaveClass(/active/);
  });

  test('phone 390px More drawer exposes Owner cockpit and Records', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signUpAndEnterWorkspace(page);

    await page.locator('#uraTabbar [data-more]').click();
    await expect(page.locator('#appSidebar')).toHaveClass(/drawer-open/);

    await page.locator('#uraNav [data-nav="owner"]').click();
    await expect(page.locator('#view-owner')).toHaveClass(/active/);

    await page.locator('#uraTabbar [data-more]').click();
    await page.locator('#uraNav [data-nav="records"]').click();
    await expect(page.locator('#view-records')).toHaveClass(/active/);
  });
});
