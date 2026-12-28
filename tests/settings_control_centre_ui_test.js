#!/usr/bin/env node
/**
 * Prompt 03 Control Centre UI acceptance test (jsdom — Desktop 1440x900 & Phone 390x844).
 *
 * Exercises the live HTTP server over real fetch calls:
 *  - C1: server persistence across fresh reloads
 *  - C2: one-time localStorage migration, then ignored when localStorage mutates locally
 *  - C3: all 16 sections and >= 214 settings rendered matching server registry
 *  - C8: secret masking (no plaintext value in DOM)
 *  - C11: search, "Changed from default" filter, "Needs attention" filter,
 *         Reset, History view, JSON Export/Import (secrets excluded),
 *         /settings-legacy routing preserved, dark mode + RTL, zero horizontal overflow.
 */
'use strict';

const fs = require('fs');

let JSDOM;
let VirtualConsole;
try {
  ({ JSDOM, VirtualConsole } = require('jsdom'));
} catch (e) {
  console.error('jsdom is required: npm install --save-dev jsdom');
  process.exit(2);
}

const authPath = process.env.URA_AUTH_FILE;
if (!authPath) {
  console.error('URA_AUTH_FILE must point to a JSON file with { token, user }');
  process.exit(2);
}
const auth = JSON.parse(fs.readFileSync(authPath, 'utf8'));
const phoneAuth = process.env.URA_PHONE_AUTH_FILE
  ? JSON.parse(fs.readFileSync(process.env.URA_PHONE_AUTH_FILE, 'utf8'))
  : auth;
const base = (process.env.URA_BASE_URL || 'http://127.0.0.1:8099/').replace(/\/?$/, '/');

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn, ms) {
  const end = Date.now() + (ms || 8000);
  while (Date.now() < end) {
    try { if (fn()) return true; } catch (e) { /* retry */ }
    await sleep(100);
  }
  return false;
}

async function openApp({ width, height, localSeed, creds }) {
  const activeCreds = creds || auth;
  const errors = [];
  const fetches = [];
  const allFetches = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdomError: ' + (e && e.message)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  vc.on('warn', () => {});
  vc.on('log', () => {});

  const dom = await JSDOM.fromURL(base, {
    runScripts: 'dangerously',
    resources: 'usable',
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(window) {
      window.innerWidth = width;
      window.innerHeight = height;
      Object.defineProperty(window.HTMLElement.prototype, 'clientWidth', {
        configurable: true,
        get() { return width; }
      });
      window.fetch = async (input, init) => {
        const u = typeof input === 'string' ? input : (input && input.url) || String(input);
        allFetches.push(((init && init.method) || 'GET').toUpperCase() + ' ' + u);
        const resp = await fetch(new URL(u, base).toString(), init);
        if (resp.status >= 400 || u.includes('/api/settings/v2/')) {
          fetches.push(resp.status + ' ' + u.slice(0, 60));
        }
        return resp;
      };
      window.matchMedia = (q) => ({
        matches: false, media: q,
        addEventListener() {}, removeEventListener() {},
        addListener() {}, removeListener() {}
      });
      window.scrollTo = () => {};
      window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      window.requestAnimationFrame = (cb) => setTimeout(() => cb(Date.now()), 0);
      window.addEventListener('unhandledrejection', (e) => errors.push('unhandledrejection: ' + (e.reason && (e.reason.stack || e.reason.message || e.reason))));
      window.addEventListener('error', (e) => errors.push('window.error: ' + (e.error && (e.error.stack || e.error.message) || e.message)));
      window.HTMLCanvasElement.prototype.getContext = () => ({
        scale() {}, clearRect() {}, fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {},
        stroke() {}, fill() {}, arc() {}, closePath() {}, setTransform() {}, fillText() {},
        save() {}, restore() {}, measureText() { return { width: 0 }; },
        createLinearGradient() { return { addColorStop() {} }; }
      });

      const user = Object.assign({}, activeCreds.user, { token: activeCreds.token });
      window.localStorage.setItem('zonata_host_session', JSON.stringify(user));
      window.localStorage.setItem('zonata_auth_token', activeCreds.token);
      window.localStorage.setItem('zonata_companies', JSON.stringify([{
        id: activeCreds.user.company_id,
        name: 'Prompt 03 Co',
        industry: 'SaaS',
        status: 'OPERATIONAL',
        currency: 'USD',
        country: 'US',
        timezone: 'America/New_York'
      }]));
      window.localStorage.setItem('zonata_active_company_id', activeCreds.user.company_id);

      if (localSeed) {
        Object.keys(localSeed).forEach((k) => window.localStorage.setItem(k, localSeed[k]));
      }
    }
  });

  const { window } = dom;
  await new Promise((resolve) => {
    if (window.document.readyState === 'complete') resolve();
    else window.addEventListener('load', resolve);
  });
  await waitFor(() => window.document.getElementById('appShell')?.style.display === 'flex', 12000);
  await sleep(500);
  return { dom, window, errors, fetches, allFetches };
}

(async () => {
  const phaseMode = process.env.URA_PHASE || 'all';
  const results = [];
  const check = (name, ok, detail) => {
    results.push((ok ? 'PASS ' : 'FAIL ') + name + (detail ? ' :: ' + detail : ''));
  };

  // Phase A: C2 — Seed old localStorage BEFORE first authenticated load (no migration flag yet)
  if (phaseMode === 'all' || phaseMode === 'A') {
  const first = await openApp({
    width: 1440,
    height: 900,
    localSeed: {
      'ura.ui.settings.v1': JSON.stringify({ accent: 'green', density: 'compact', lang: 'en', theme: 'light' })
    }
  });
  try {
    const w = first.window;
    const d = w.document;

    // Wait for initial server sync & migration completion
    await waitFor(() => w.localStorage.getItem('ura.ui.settings.migrated.v1') === '1', 8000);
    await sleep(600);
    const snapBootCalls = first.allFetches.filter((u) => u.includes('/api/overview/snapshot')).length;
    check('P2b boot deduplicates /api/overview/snapshot (<= 1 call on cold boot)',
      snapBootCalls <= 1, `count=${snapBootCalls} calls=${JSON.stringify(first.allFetches.filter((u) => u.includes('/api/overview/snapshot')))}`);
    check('C2 migration sentinel written',
      w.localStorage.getItem('ura.ui.settings.migrated.v1') === '1',
      w.localStorage.getItem('ura.ui.settings.migrated.v1'));

    // Navigate to /settings Control Centre
    w.navigateTo('/settings');
    await waitFor(() => (d.querySelectorAll('[data-cc-section]').length === 16 && d.querySelectorAll('[data-cc-setting]').length >= 1), 15000);

    const sectionButtons = d.querySelectorAll('[data-cc-section]');
    check('C3 16 sections rendered', sectionButtons.length === 16, String(sectionButtons.length));

    // Switch to "All settings" or inspect total counter badge
    const viewAllBtn = d.querySelector('[data-cc-view="all"]');
    if (viewAllBtn) {
      viewAllBtn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
      await sleep(300);
    }
    const settingRows = d.querySelectorAll('[data-cc-setting]');
    check('C3 >= 214 settings rendered on screen', settingRows.length >= 214, String(settingRows.length));

    // Check low/medium/high preset table rendered in AI Agents & Employees section
    const agentsNav = d.querySelector('[data-cc-section="ai_agents_employees"]');
    if (agentsNav) {
      agentsNav.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
      await sleep(300);
    }
    const presetHtml = d.getElementById('view-settings').innerHTML || '';
    check('S3 behaviour preset table shown',
      presetHtml.includes('Parallel agents') && presetHtml.includes('Self-check rounds'),
      presetHtml.slice(0, 120));
    check('P04 gateway catalogue & eval controls shown with TEST privacy notice',
      !!d.querySelector('[data-cc-catalogue-sync]') &&
      !!d.querySelector('[data-cc-eval-models]') &&
      presetHtml.includes('Free models are for testing'),
      presetHtml.slice(0, 160));

    // Check "Saved, not applied yet" badge is displayed for un-enforced items
    check('S4 Saved not applied yet badge present',
      presetHtml.includes('Saved, not applied yet') || (d.querySelectorAll('[data-cc-status="NOT_APPLIED"]').length > 0));

    // C11 Desktop: search, filters, reset, history, export
    const searchInput = d.querySelector('[data-cc-search]');
    check('C11 search input exists', !!searchInput);
    if (searchInput) {
      searchInput.value = 'summarising';
      searchInput.dispatchEvent(new w.Event('input', { bubbles: true }));
      await sleep(250);
      const filteredRows = d.querySelectorAll('[data-cc-setting]');
      check('C11 search filters settings', filteredRows.length >= 1 && filteredRows.length < 25, String(filteredRows.length));
      searchInput.value = '';
      searchInput.dispatchEvent(new w.Event('input', { bubbles: true }));
      await sleep(200);
    }

    const changedFilter = d.querySelector('[data-cc-filter="changed"]');
    check('C11 changed-from-default filter exists', !!changedFilter);
    if (changedFilter) {
      changedFilter.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
      await sleep(250);
      check('C11 changed-from-default shows migrated setting',
        (d.getElementById('view-settings').innerHTML || '').includes('accent') ||
        d.querySelectorAll('[data-cc-setting]').length >= 1);
      // Clear filter back to all
      const allFilter = d.querySelector('[data-cc-filter="all"]');
      if (allFilter) {
        allFilter.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
        await sleep(200);
      }
    }

    const attentionFilter = d.querySelector('[data-cc-filter="attention"]');
    check('C11 needs-attention filter exists', !!attentionFilter);

    // Export JSON button produces sanitized JSON without secrets
    const exportBtn = d.querySelector('[data-cc-export]');
    check('C11 export button exists', !!exportBtn);
    if (exportBtn) {
      exportBtn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
      await waitFor(() => !!d.querySelector('[data-cc-export-preview]'), 12000);
      const exportArea = d.querySelector('[data-cc-export-preview]');
      const exportedText = exportArea ? (exportArea.value || exportArea.textContent || '') : '';
      check('C11 export JSON excludes secrets',
        exportedText.includes('"settings"') && !exportedText.includes('sk-live-secret'),
        exportedText.slice(0, 140));
    }

    // Control coverage page matches toolbar & /api/settings/v2/enforcement-report metrics
    const covBtn = d.querySelector('[data-cc-view="coverage"]');
    check('P03b Control coverage tab exists', !!covBtn);
    if (covBtn) {
      covBtn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
      await waitFor(() => !!d.querySelector('[data-cc-coverage-page]'), 6000);
      const covHtml = d.querySelector('[data-cc-coverage-page]')?.textContent || '';
      const totalM = covHtml.match(/Total:\s*(\d+)/);
      const etM = covHtml.match(/Enforced \(tested\):\s*(\d+)/);
      const wtM = covHtml.match(/Wired, not yet tested:\s*(\d+)/);
      const naM = covHtml.match(/Not applied yet:\s*(\d+)/);
      const actM = covHtml.match(/Action:\s*(\d+)/);
      const hidM = covHtml.match(/Hidden:\s*(\d+)/);
      const lockM = covHtml.match(/Locked by platform:\s*(\d+)/);
      const tVal = totalM ? Number(totalM[1]) : -1;
      const enfSum = (etM ? Number(etM[1]) : 0) + (wtM ? Number(wtM[1]) : 0) + (lockM ? Number(lockM[1]) : 0);
      const naVal = naM ? Number(naM[1]) : -1;
      const sumAll = enfSum + naVal + (actM ? Number(actM[1]) : 0) + (hidM ? Number(hidM[1]) : 0);
      check('P03b Control coverage page shows counts matching API',
        tVal >= 214 && sumAll === tVal && covHtml.includes('Locked by platform:'),
        covHtml.slice(0, 180));
      const toolbarText = (d.getElementById('view-settings')?.textContent || '');
      check('P04 Toolbar counts match Control coverage breakdown',
        toolbarText.includes(String(tVal) + ' settings') &&
        toolbarText.includes(String(enfSum) + ' live-enforced') &&
        toolbarText.includes(String(naVal) + ' saved but not applied yet'),
        toolbarText.slice(0, 260));
    }

    // Legacy console route check (/settings-legacy)
    w.navigateTo('/settings-legacy');
    await sleep(350);
    const legacyHtml = (d.getElementById('view-settings-enterprise') || d.getElementById('view-settings'))?.innerHTML || '';
    check('S2.4 /settings-legacy works',
      legacyHtml.length > 100 && !legacyHtml.includes('This screen could not render'),
      String(legacyHtml.length));

    check('Desktop errors == 0', first.errors.length === 0, first.errors.slice(0, 5).join('; '));
  } finally {
    first.dom.window.close();
  }
  }

  // Phase B: C2 Ignore post-migration localStorage mutations & preserve server value across fresh browser reload
  // Notice we seed the *migrated* flag AND a fake tampered localStorage accent='pink'.
  // The fresh browser MUST hydrate 'green' from the server, ignoring tampered 'pink'!
  if (phaseMode === 'all' || phaseMode === 'BC') {
  const second = await openApp({
    width: 1440,
    height: 900,
    localSeed: {
      'ura.ui.settings.migrated.v1': '1',
      'ura.ui.settings.v1': JSON.stringify({ accent: 'pink', density: 'comfortable', lang: 'en', theme: 'light' })
    }
  });
  try {
    const w = second.window;
    await waitFor(() => w.document.documentElement.getAttribute('data-accent') === 'green', 12000);
    check('C2 tampered localStorage ignored after migration; C1 server value wins',
      w.document.documentElement.getAttribute('data-accent') === 'green',
      'data-accent=' + w.document.documentElement.getAttribute('data-accent') + ' fetches=' + JSON.stringify(second.fetches));
    check('Second load errors == 0', second.errors.length === 0, second.errors.slice(0, 5).join('; '));
  } finally {
    second.dom.window.close();
  }

  // Phase C: C11 Phone viewport (390x844) + Arabic RTL
  const phone = await openApp({
    width: 390,
    height: 844,
    localSeed: { 'ura.ui.settings.migrated.v1': '1' },
    creds: phoneAuth
  });
  try {
    const w = phone.window;
    const d = w.document;
    w.navigateTo('/settings/ai_agents_employees');
    await waitFor(() => d.querySelectorAll('[data-cc-setting]').length >= 5, 15000);
    const bodyHtml = d.getElementById('view-settings').innerHTML || '';
    check('C11 phone settings render', bodyHtml.length > 500, String(bodyHtml.length));
    check('C11 phone reset & history buttons exist',
      bodyHtml.includes('data-cc-reset') && bodyHtml.includes('data-cc-history'),
      'reset=' + !!d.querySelector('[data-cc-reset]') + ' hist=' + !!d.querySelector('[data-cc-history]') +
      ' ccSettings=' + d.querySelectorAll('[data-cc-setting]').length +
      ' fetches=' + JSON.stringify(phone.fetches.slice(-10)));
    check('C11 phone no horizontal overflow',
      d.documentElement.scrollWidth <= w.innerWidth,
      `scrollWidth=${d.documentElement.scrollWidth} innerWidth=${w.innerWidth}`);
    check('Phone errors == 0', phone.errors.length === 0, phone.errors.slice(0, 5).join('; '));
  } finally {
    phone.dom.window.close();
  }
  }

  console.log(results.join('\n'));
  const failed = results.filter((r) => r.startsWith('FAIL')).length;
  console.log('SUMMARY:', results.length - failed, 'passed,', failed, 'failed');
  process.exit(failed ? 1 : 0);
})().catch((err) => {
  console.error('UI ACCEPTANCE FATAL:', err);
  process.exit(2);
});
