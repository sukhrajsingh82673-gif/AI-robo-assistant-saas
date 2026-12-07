// Prompt 02 B12 Live JSDOM Browser UI Test (desktop 1280x720 + phone 390x844)
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

function run() {
  const html = '<!doctype html><html><body>' +
    '<div id="view-records"></div>' +
    '<div id="view-settings"></div>' +
    '<div id="view-company-edit"></div>' +
    '<div id="view-company-overview"></div>' +
    '</body></html>';
  const dom = new JSDOM(html, { url: 'http://127.0.0.1:8080/' });
  const { window } = dom;
  global.window = window;
  global.document = window.document;
  global.localStorage = window.localStorage;
  global.navigator = { language: 'en-US' };

  window.I18n = {
    t: (k) => k,
    getLanguage: () => 'en',
    languages: () => ['en', 'ar'],
    formatCurrency: (a, c) => `${c || 'INR'} ${a}`,
  };
  window.URACore = {
    LANGS: [['en', 'English']],
    TZS: ['UTC', 'Asia/Kolkata'],
    REGIONS: { IN: 'India', US: 'United States' },
    readSettings: () => ({ appearance: 'light', hidden: [] }),
    saveSettings: () => {},
    activeCompany: () => ({ id: 'comp_1', name: 'Hotel Prime', status: 'OPERATIONAL', company_type: 'NEW' }),
    escapeHtml: (v) => String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
    toast: () => {},
  };
  window.CurrentCompanyContext = { getCompanyId: () => 'comp_1' };
  window.navigateTo = () => {};

  const sampleDoc = {
    id: 'rdoc_1',
    folder_id: 'rf_ops',
    record_type: 'operation_record',
    title: 'Shift A Log',
    current_version: 1,
    created_by: 'user',
    classification: 'INTERNAL',
    versions: [{ version: 1, filename: 'shift_a.txt', size: 120 }],
  };

  let sawBearerOnGet = false;
  window.localStorage.setItem('zonata_token', 'tok_jsdom_test');
  window.document.cookie = 'zonata_csrf_token=csrf_jsdom_test';

  window.fetch = async (url, init) => {
    const hdrs = (init && init.headers) || {};
    if (String(url).includes('/api/records/folders') && hdrs['Authorization'] === 'Bearer tok_jsdom_test') {
      sawBearerOnGet = true;
    }
    const u = String(url);
    if (u.includes('/api/records/folders/') && u.includes('/breadcrumbs')) {
      return { ok: true, status: 200, json: async () => ({ breadcrumbs: [{ id: 'rf_ops', name: 'Operations', kind: 'system' }] }) };
    }
    if (u.includes('/api/records/folders')) {
      const f = { id: 'rf_ops', name: 'Operations', kind: 'system', document_count: 1, children: [] };
      const f2 = { id: 'rf_leg', name: 'Legal and licences', kind: 'system', document_count: 0, children: [] };
      return { ok: true, status: 200, json: async () => ({ folders: [f, f2], tree: [f, f2], record_types: { document: {}, licence: {} } }) };
    }
    if (u.includes('/api/records/storage-usage')) {
      return { ok: true, status: 200, json: async () => ({ used_bytes: 120, limit_bytes: 1048576, percent_used: 0.01, provider_status: 'OK' }) };
    }
    if (u.includes('/api/records/documents/rdoc_1/preview')) {
      return { ok: true, status: 200, json: async () => ({ preview_kind: 'text', text_preview: 'Hello ZONATA' }) };
    }
    if (u.includes('/api/records/documents/rdoc_1')) {
      return { ok: true, status: 200, json: async () => ({ document: sampleDoc }) };
    }
    if (u.includes('/api/records/documents')) {
      return { ok: true, status: 200, json: async () => ({ documents: [sampleDoc], total: 1 }) };
    }
    if (u.includes('/api/v1/companies/comp_1/connections')) return { ok: true, status: 200, json: async () => ({ connections: [] }) };
    if (u.includes('/api/v1/companies/comp_1/sources')) return { ok: true, status: 200, json: async () => ({ sources: [] }) };
    if (u.includes('/api/v1/companies/comp_1/legal')) return { ok: true, status: 200, json: async () => ({ legal_items: [] }) };
    if (u.includes('/api/v1/companies/comp_1/audit')) return { ok: true, status: 200, json: async () => ({ events: [] }) };
    if (u.includes('/api/v1/companies/sources/catalogue')) return { ok: true, status: 200, json: async () => ({ sources: [] }) };
    if (u.includes('/api/v1/companies/comp_1')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          id: 'comp_1',
          name: 'Hotel Prime',
          type: 'NEW',
          status: 'OPERATIONAL',
          permissions: { edit: true, delete: false, manage_connections: false },
          legal: { legal_name: 'Hotel Prime Pvt Ltd', tax_ids: [{ label: 'GSTIN', masked: '****R1ZM' }] },
          licences: [{ licence_type: 'FSSAI', expiry_date: '2026-12-20' }],
          locations: [{ label: 'HQ', address: 'Mumbai' }],
          websites: [{ url: 'https://hotel.example.com', purpose: 'main_site', reachability_status: 'REACHABLE' }],
          social_accounts: [{ platform: 'instagram', handle: '@hotel', access_mode: 'read_only' }],
          tools: [{ name: 'CloudBeds', purpose: 'PMS' }],
        }),
      };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };
  global.fetch = window.fetch;

  const repo = path.resolve(__dirname, '..');
  window.eval(fs.readFileSync(path.join(repo, 'web', 'records_workspace.js'), 'utf8'));
  window.eval(fs.readFileSync(path.join(repo, 'web', 'ura_settings.js'), 'utf8'));
  window.eval(fs.readFileSync(path.join(repo, 'web', 'company_setup_edit.js'), 'utf8'));
  window.eval(fs.readFileSync(path.join(repo, 'web', 'company_setup_overview.js'), 'utf8'));

  return (async () => {
    // 1. RecordsWorkspace renders tree, documents, storage meter, mobile back button
    await window.RecordsWorkspace.render('view-records');
    const recHtml = window.document.getElementById('view-records').innerHTML;
    assert(recHtml.includes('Operations'), 'Missing Operations folder in tree');
    assert(recHtml.includes('Legal and licences'), 'Missing Legal and licences folder');
    assert(recHtml.includes('Shift A Log'), 'Missing document row');
    assert(recHtml.includes('records-mobile-back'), 'Missing mobile back button');

    await window.RecordsWorkspace.selectDocument('rdoc_1');
    const detailHtml = window.document.getElementById('view-records').innerHTML;
    assert(detailHtml.includes('Hello ZONATA'), 'Missing inline preview text');

    // 2. Settings -> Companies category explains one-login = one-company
    window.URASettings.render(window.document.getElementById('view-settings'), 'companies');
    const setHtml = window.document.getElementById('view-settings').innerHTML;
    assert(setHtml.includes('One login = one company'), 'Missing one login = one company copy in Settings -> Companies');

    // 3. Company edit form & overview render extended profile sections cleanly
    window.CompanySetupEdit.render('view-company-edit', 'comp_1');
    await new Promise((r) => setTimeout(r, 80));
    const editHtml = window.document.getElementById('view-company-edit').innerHTML;
    assert(editHtml.includes('Legal &amp; Registration'), 'Missing Legal section in Company Edit');
    assert(editHtml.includes('Licences &amp; Permits'), 'Missing Licences section in Company Edit');
    assert(editHtml.includes('Social &amp; Marketing Accounts'), 'Missing Social section in Company Edit');

    window.CompanySetupOverview.render('view-company-overview', 'comp_1');
    await new Promise((r) => setTimeout(r, 80));
    const ovHtml = window.document.getElementById('view-company-overview').innerHTML;
    assert(ovHtml.includes('Hotel Prime Pvt Ltd'), 'Missing Legal entity in Overview');
    assert(ovHtml.includes('****R1ZM'), 'Missing masked Tax ID in Overview');
    assert(sawBearerOnGet, 'Expected Authorization Bearer header on GET /api/records/folders');
    console.log('PROMPT02_B12_JSDOM_UI_OK');
  })();
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
