/* Step 8 JSDOM Test — web/org_builder_panel.js
 * Covers mode pill, build status, empty states, regulatory verification badges,
 * and ensures zero dead controls.
 */
'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

async function run() {
  const dom = new JSDOM('<!doctype html><html><body><div id="view-organization"></div></body></html>', {
    url: 'http://127.0.0.1:8080/#/organization',
    runScripts: 'outside-only',
  });
  const win = dom.window;

  const mockOverview = {
    success: true,
    built: true,
    tailored: false,
    build_mode: 'TEMPLATE_ONLY',
    build_status: 'NO_MODEL',
    disclosure: 'TEMPLATE_ONLY — not designed by AI CEO (no language model configured).',
    archetype_label: 'Hotel & Resort',
    version: 1,
    departments: [{ code: 'HOTEL', name: 'Hotel Operations' }],
    roles: [],
    sops: [],
    workflows: [],
    training: { programmes: [] },
    regulatory_checklist: [
      {
        title: 'RBI Master Directions',
        authority: 'RBI',
        requirement_summary: 'KYC dossier prep',
        verification_status: 'VERIFIED',
        source_url: 'https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566',
        checked_on: '2026-12-23',
      },
      {
        title: 'GST Registration',
        authority: 'CBIC / GSTN',
        requirement_summary: 'GST readiness',
        verification_status: 'UNVERIFIED_SOURCE',
        source_url: null,
        source_note: 'source not yet verified, confirm with a qualified adviser',
      },
      {
        title: 'Legacy Portal Check',
        authority: 'Authority',
        requirement_summary: 'Unreachable source test',
        verification_status: 'UNREACHABLE',
        source_url: 'https://example.invalid/rules',
      },
    ],
    owner_review_pack: { decisions: [] },
  };

  let lastPost = null;
  win.CurrentCompanyContext = { getCompanyId: () => 'comp_test_jsdom' };
  win.Icon = ({ name }) => `<svg data-icon="${name}"></svg>`;
  win.URACore = {
    escapeHtml: (s) => String(s || '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[c])),
    toast: () => {},
    api: async (url, opts) => {
      if (opts && opts.method === 'POST') {
        lastPost = { url, body: JSON.parse(opts.body || '{}') };
        return { build_mode: 'TEMPLATE_ONLY', version: 2, status: 'PROPOSED' };
      }
      if (url.includes('/capability-gaps')) return { gaps: [] };
      return mockOverview;
    },
  };

  const script = fs.readFileSync(path.join(__dirname, '..', 'web', 'org_builder_panel.js'), 'utf8');
  win.eval(script);

  const el = win.document.getElementById('view-organization');
  await win.URAOrgBuilderPanel.render(el);

  // Mode pill + build status
  assert(el.innerHTML.includes('TEMPLATE_ONLY'), 'missing mode pill');
  assert(el.innerHTML.includes('NO_MODEL'), 'missing build_status pill');
  assert(el.innerHTML.includes('Propose evolution'), 'evolve button must reflect propose-only');

  // Empty states on Roles/SOPs/Workflows tabs
  for (const [tab, expected] of [
    ['roles', 'No roles built yet.'],
    ['sops', 'No SOPs built yet.'],
    ['workflows', 'No corporate workflows seeded yet.'],
    ['training', 'No capability gaps reported.'],
  ]) {
    el.querySelector(`[data-org-tab="${tab}"]`).click();
    assert(el.innerHTML.includes(expected), `tab ${tab} missing empty state: ${expected}`);
  }

  // Verification badges on Regulatory tab
  el.querySelector('[data-org-tab="regulatory"]').click();
  assert(el.innerHTML.includes('Verified'), 'missing Verified badge');
  assert(el.innerHTML.includes('Unverified source'), 'missing Unverified source badge');
  assert(el.innerHTML.includes('Unreachable'), 'missing Unreachable badge');
  assert(el.innerHTML.includes('confirm with a qualified adviser'), 'missing adviser confirmation note');

  // Propose evolution button is wired (no dead control)
  el.querySelector('#orgBtnEvolve').click();
  await new Promise((r) => setTimeout(r, 30));
  assert(lastPost && lastPost.url === '/api/org/evolve', 'Propose evolution button did not call /api/org/evolve');

  console.log('PASS org_builder_panel_ui_test.js');
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
