/* JSDOM UI test for Prompt 06 — honest disconnected Terminal & Co-worker Node panel */
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const ROOT = path.resolve(__dirname, '..');
const PANEL_JS = fs.readFileSync(path.join(ROOT, 'web', 'coworker_node_panel.js'), 'utf8');

async function flush() {
  for (let i = 0; i < 6; i++) {
    await new Promise((r) => setTimeout(r, 15));
  }
}

async function run() {
  const dom = new JSDOM('<!doctype html><html><body><div id="term"></div><div id="cw"></div></body></html>', {
    url: 'http://localhost:8080/#/terminal',
    runScripts: 'dangerously',
  });
  const win = dom.window;
  win.fetch = async (url) => {
    if (String(url).includes('/api/coworker/nodes/tasks')) {
      return { ok: true, status: 200, json: async () => ({ tasks: [], count: 0 }) };
    }
    if (String(url).includes('/api/coworker/nodes')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          nodes: [],
          node_connected: false,
          capabilities: [
            { capability: 'browser', label: 'Browser control', enabled: true, status: 'BLOCKED_NO_NODE', detail: 'No computer connected' },
            { capability: 'terminal', label: 'Linux terminal', enabled: true, status: 'BLOCKED_NO_NODE', detail: 'No computer connected' },
          ],
        }),
      };
    }
    if (String(url).includes('/api/improvement/proposals')) {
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

  // 2. Co-worker panel shows Download node + Connect my computer + BLOCKED NO NODE badges
  win.CoworkerNodePanel.render('cw');
  await flush();
  const cwText = win.document.getElementById('cw').textContent;
  assert(cwText.includes('Connect my computer'), cwText);
  assert(cwText.includes('BLOCKED NO NODE'), cwText);
  assert(cwText.includes('No computer paired yet'), cwText);

  console.log('PASS coworker_terminal_ui_test.js');
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
