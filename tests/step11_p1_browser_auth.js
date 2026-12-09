// Step 11 Phase 1 live jsdom Browser E2E: desktop (1280x720) & phone (390x844)
// Verifies: no localStorage auth token storage, sign up -> verify -> log in -> create company -> log out (server revoke).

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const BASE_URL = process.env.ZONATA_E2E_BASE_URL;
if (!BASE_URL) {
  console.error('ZONATA_E2E_BASE_URL is required');
  process.exit(1);
}

class CookieJar {
  constructor() {
    this.map = new Map();
  }
  ingest(res) {
    const setCookies = typeof res.headers.getSetCookie === 'function'
      ? res.headers.getSetCookie()
      : [];
    for (const raw of setCookies) {
      const semi = raw.indexOf(';');
      const pair = semi === -1 ? raw : raw.slice(0, semi);
      const eq = pair.indexOf('=');
      if (eq === -1) continue;
      const k = pair.slice(0, eq).trim();
      const v = pair.slice(eq + 1).trim();
      if (/Max-Age=0\b/i.test(raw) || v === '') {
        this.map.delete(k);
      } else {
        this.map.set(k, v);
      }
    }
  }
  header() {
    const pairs = [];
    for (const [k, v] of this.map.entries()) {
      pairs.push(`${k}=${v}`);
    }
    return pairs.join('; ');
  }
  clientString() {
    const v = this.map.get('zonata_csrf_token');
    return v ? `zonata_csrf_token=${v}` : '';
  }
}

async function waitFor(fn, ms = 5000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      const val = fn();
      if (val) return val;
    } catch (e) {}
    await new Promise((r) => setTimeout(r, 80));
  }
  return null;
}

async function runViewportJourney(viewport) {
  const jar = new CookieJar();
  let lastSessionToken = null;

  const domErrors = [];
  const { VirtualConsole } = require('jsdom');
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => domErrors.push('jsdomError: ' + (e && e.message)));
  vc.on('error', (...a) => domErrors.push('console.error: ' + a.join(' ')));

  const dom = await JSDOM.fromURL(BASE_URL + '/', {
    runScripts: 'dangerously',
    resources: 'usable',
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(window) {
      window.innerWidth = viewport.width;
      window.innerHeight = viewport.height;
      window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      window.scrollTo = () => {};
      window.requestAnimationFrame = (cb) => setTimeout(() => cb(Date.now()), 0);
      window.HTMLCanvasElement.prototype.getContext = () => ({
        scale() {}, clearRect() {}, fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {},
        stroke() {}, fill() {}, arc() {}, closePath() {}, setTransform() {}, fillText() {},
        save() {}, restore() {}, measureText() { return { width: 0 }; },
        createLinearGradient() { return { addColorStop() {} }; }
      });
      window.matchMedia = (query) => ({
        matches: query.includes('860px') ? viewport.width <= 860 : false,
        media: query,
        addEventListener() {},
        removeEventListener() {},
        addListener() {},
        removeListener() {},
      });
      Object.defineProperty(window.document, 'cookie', {
        get() { return jar.clientString(); },
        set(val) {
          const pair = String(val).split(';')[0];
          const eq = pair.indexOf('=');
          if (eq !== -1) jar.map.set(pair.slice(0, eq).trim(), pair.slice(eq + 1).trim());
        },
        configurable: true,
      });
      window.fetch = async (url, init = {}) => {
        const target = String(url).startsWith('http') ? String(url) : `${BASE_URL}${url}`;
        const headers = new Headers(init.headers || {});
        const cookieHdr = jar.header();
        if (cookieHdr) headers.set('Cookie', cookieHdr);
        const res = await global.fetch(target, { ...init, headers });
        jar.ingest(res);
        if (jar.map.has('zonata_access_token')) {
          lastSessionToken = decodeURIComponent(jar.map.get('zonata_access_token'));
        }
        return res;
      };
    },
  });

  const signUpTab = await waitFor(() => dom.window.document.getElementById('tabSignUpBtn'), 15000);
  assert(signUpTab, `[${viewport.name}] Missing tabSignUpBtn in auth view. html=${dom.window.document.getElementById('authContainer')?.innerHTML?.slice(0,200)} errs=${domErrors.join(' | ')}`);
  signUpTab.click();

  const email = `p1_${viewport.name}_${Date.now()}@example.com`;
  const password = 'BrowserPassword!123';

  dom.window.document.getElementById('newHostName').value = `Owner ${viewport.name}`;
  dom.window.document.getElementById('newHostEmail').value = email;
  dom.window.document.getElementById('newHostPassword').value = password;
  dom.window.document.getElementById('newCountry').value = 'IN';
  dom.window.document.getElementById('newCurrency').value = 'INR';
  dom.window.document.getElementById('newTimezone').value = 'Asia/Kolkata';
  dom.window.document.getElementById('newIndustry').value = 'Software';

  const signUpForm = dom.window.document.getElementById('signUpForm');
  signUpForm.dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }));

  const verifyForm = await waitFor(() => {
    const f = dom.window.document.getElementById('verifyEmailForm');
    return f && f.style.display !== 'none' ? f : null;
  }, 5000);
  assert(verifyForm, `[${viewport.name}] Email verification form must appear after signup`);

  assert.strictEqual(
    dom.window.localStorage.getItem('zonata_auth_token'),
    null,
    `[${viewport.name}] localStorage.zonata_auth_token must remain null`
  );

  const outboxRes = await global.fetch(`${BASE_URL}/api/auth/test-outbox?email=${encodeURIComponent(email)}`);
  const outboxJson = await outboxRes.json();
  const verifyTok = outboxJson.messages.filter((m) => m.token_type === 'EMAIL_VERIFY').slice(-1)[0].token;
  dom.window.document.getElementById('verifyEmailTokenInput').value = verifyTok;
  verifyForm.dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }));

  const signInForm = await waitFor(() => {
    const f = dom.window.document.getElementById('signInForm');
    return f && f.style.display !== 'none' ? f : null;
  }, 5000);
  assert(signInForm, `[${viewport.name}] SignInForm must appear after email verification`);
  dom.window.document.getElementById('authEmail').value = email;
  dom.window.document.getElementById('authPassword').value = password;
  signInForm.dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }));

  const gotCookie = await waitFor(() => jar.map.has('zonata_access_token'), 5000);
  assert(gotCookie, `[${viewport.name}] HttpOnly access cookie must be set`);
  assert.strictEqual(
    dom.window.localStorage.getItem('zonata_auth_token'),
    null,
    `[${viewport.name}] localStorage.zonata_auth_token must remain null after cookie login`
  );

  const csrfMatch = dom.window.document.cookie.match(/zonata_csrf_token=([^;]+)/);
  assert(csrfMatch, `[${viewport.name}] zonata_csrf_token cookie missing`);
  const listRes = await dom.window.fetch('/api/v1/companies');
  assert.strictEqual(listRes.status, 200, `[${viewport.name}] List companies failed`);
  const listJson = await listRes.json();
  const existingCompany = (listJson.companies || [])[0];
  assert(existingCompany && existingCompany.id, `[${viewport.name}] Registered company missing`);
  const patchRes = await dom.window.fetch(`/api/v1/companies/${existingCompany.id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfMatch[1] },
    body: JSON.stringify({
      name: `${viewport.name} Co`,
      industry: 'Technology',
      country: 'IN',
    }),
  });
  assert.strictEqual(patchRes.status, 200, `[${viewport.name}] Update company failed`);
  const dupCompRes = await dom.window.fetch('/api/onboard', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfMatch[1] },
    body: JSON.stringify({
      name: `${viewport.name} Co`,
      industry: 'Technology',
      business_model: 'SaaS',
      country: 'IN',
      currency: 'INR',
      timezone: 'Asia/Kolkata',
    }),
  });
  assert.strictEqual(dupCompRes.status, 409, `[${viewport.name}] Duplicate onboard must return 409`);

  const revokedCandidate = lastSessionToken;
  await dom.window.revokeServerSession(false);
  await new Promise((r) => setTimeout(r, 200));

  const checkAfter = await global.fetch(`${BASE_URL}/api/auth/me`, {
    headers: { Authorization: `Bearer ${revokedCandidate}` },
  });
  assert.strictEqual(checkAfter.status, 401, `[${viewport.name}] Old token must be refused after UI logout`);
  dom.window.close();
  console.log(`[PASS] ${viewport.name} (${viewport.width}x${viewport.height})`);
}

(async () => {
  await runViewportJourney({ name: 'desktop', width: 1280, height: 720 });
  await runViewportJourney({ name: 'phone', width: 390, height: 844 });
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
