/* JSDOM UI test for Prompt 06 — honest disconnected Terminal & Co-worker Node panel controls */
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const ROOT = path.resolve(__dirname, '..');
const PANEL_JS = fs.readFileSync(path.join(ROOT, 'web', 'coworker_node_panel.js'), 'utf8');

async function flush() {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 15));
  }
}

async function run() {
  const calls = [];
  let online = false;
  let nodes = [];

  const dom = new JSDOM('<!doctype html><html><body><div id="term"></div><div id="cw"></div></body></html>', {
    url: 'http://localhost:8080/#/terminal',
    runScripts: 'dangerously',
  });
  const win = dom.window;
  win.fetch = async (url, opts) => {
    const u = String(url);
    const method = (opts && opts.method) || 'GET';
    calls.push({ method, url: u });
    if (u.includes('/api/coworker/nodes/pair-code') && method === 'POST') {
      return {
        ok: true,
        status: 201,
        json: async () => ({ pairing_code: 'ZN-TEST-1234', expires_at: Date.now() / 1000 + 300 }),
      };
    }
    if (u.includes('/revoke') && method === 'POST') {
      nodes = nodes.map((n) => ({ ...n, status: 'REVOKED', online: false }));
      online = false;
      return { ok: true, status: 200, json: async () => ({ status: 'REVOKED' }) };
    }
    if (u.includes('/api/improvement/run') && method === 'POST') {
      return { ok: true, status: 200, json: async () => ({ status: 'NOT_CONFIGURED', proposed: 0 }) };
    }
    if (u.includes('/api/coworker/nodes/tasks')) {
      return { ok: true, status: 200, json: async () => ({ tasks: [], count: 0 }) };
    }
    if (u.includes('/api/coworker/nodes')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          nodes,
          node_connected: online,
          capabilities: [
            { capability: 'browser', label: 'Browser control', enabled: true, status: online ? 'ONLINE' : 'BLOCKED_NO_NODE', detail: online ? 'Ready' : 'No computer connected' },
            { capability: 'terminal', label: 'Linux terminal', enabled: true, status: online ? 'ONLINE' : 'BLOCKED_NO_NODE', detail: online ? 'Ready' : 'No computer connected' },
          ],
        }),
      };
    }
    if (u.includes('/api/improvement/proposals')) {
      return { ok: true, status: 200, json: async () => ({ proposals: [], count: 0 }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };

  win.eval(PANEL_JS);
  assert(win.CoworkerNodePanel, 'CoworkerNodePanel should be exposed');

  // 1. Disconnected terminal MUST show honest message and NEVER fake Container #419 / prompt
  win.CoworkerNodePanel.renderTerminal('term');
  await flush();
  const termText = win.document.getElementById('term').textContent;
  assert(termText.includes('No computer connected — connect one in Settings'), `Missing honest message: ${termText}`);
  assert(!termText.includes('Container #419'), 'Fake Container #419 must never appear!');
  assert(!termText.includes('LIVE TELEMETRY'), 'Fake LIVE TELEMETRY must never appear!');
  assert(!win.document.querySelector('[data-cw-term-input]'), 'Disconnected terminal must not show a fake command prompt');

  // 2. Co-worker panel empty state + Download link + Connect my computer button
  win.CoworkerNodePanel.render('cw');
  await flush();
  const cwEl = win.document.getElementById('cw');
  assert(cwEl.textContent.includes('Connect my computer'));
  assert(cwEl.textContent.includes('BLOCKED NO NODE'));
  assert(cwEl.textContent.includes('No computer paired yet'));
  assert(cwEl.querySelector('a[href="/api/coworker/nodes/package.tar.gz"]'), 'Download node link missing');

  // 3. Clicking Connect my computer requests a pairing code and renders it
  cwEl.querySelector('[data-cw-action="pair-code"]').click();
  await flush();
  assert(calls.some((c) => c.method === 'POST' && c.url.includes('/pair-code')), 'pair-code POST not fired');
  assert(cwEl.textContent.includes('ZN-TEST-1234'), 'Pairing code not displayed after click');

  // 4. Clicking Check for improvements fires /api/improvement/run
  cwEl.querySelector('[data-cw-action="run-improvement"]').click();
  await flush();
  assert(calls.some((c) => c.method === 'POST' && c.url.includes('/api/improvement/run')), 'improvement run POST not fired');

  // 5. Connected state displays node status + Revoke button; clicking Revoke updates to REVOKED
  online = true;
  nodes = [{ node_id: 'node_ui1', label: 'Owner Laptop', platform: 'linux', node_version: '0.2.0', status: 'ONLINE', online: true, free_disk_mb: 25000, last_seen_at: Date.now() / 1000 }];
  win.CoworkerNodePanel.render('cw');
  await flush();
  assert(cwEl.textContent.includes('Owner Laptop'));
  assert(cwEl.textContent.includes('25000 MB'));
  const revokeBtn = cwEl.querySelector('[data-cw-revoke="node_ui1"]');
  assert(revokeBtn, 'Revoke button missing for ONLINE node');
  revokeBtn.click();
  await flush();
  assert(calls.some((c) => c.method === 'POST' && c.url.includes('/node_ui1/revoke')), 'revoke POST not fired');
  assert(cwEl.textContent.includes('REVOKED'), 'Node should show REVOKED after kill switch');

  console.log('PASS coworker_terminal_ui_test.js');
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
