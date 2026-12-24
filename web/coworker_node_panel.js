/* ==========================================================================
   Co-worker Computer Node Panel & Honest Governed Terminal (Prompt 06)
   Uses tokens from web/ura_ui.css and stroke icons from web/icons.js.
   Honest empty state: NEVER shows a fake terminal prompt or simulated logs.
   ========================================================================== */
(function () {
  'use strict';

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function icon(name, size) {
    if (window.URAIcons && typeof window.URAIcons.svg === 'function') {
      return window.URAIcons.svg(name, size || 16);
    }
    return '';
  }

  function authHeaders() {
    var h = { 'Content-Type': 'application/json' };
    try {
      var tok = localStorage.getItem('zonata_auth_token') || localStorage.getItem('auth_token') || localStorage.getItem('token') || '';
      if (tok) h['Authorization'] = 'Bearer ' + tok;
      var cid = (window.URACore && window.URACore.activeCompanyId && window.URACore.activeCompanyId()) || '';
      if (cid) h['X-Company-Id'] = cid;
    } catch (e) {}
    return h;
  }

  function apiJson(url, opts) {
    opts = opts || {};
    opts.headers = Object.assign({}, authHeaders(), opts.headers || {});
    return fetch(url, opts).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function statusPill(status) {
    var s = String(status || 'UNKNOWN').toUpperCase();
    var cls = 'ura-pill';
    if (s === 'ONLINE' || s === 'COMPLETED' || s === 'CONFIGURED' || s === 'PR_OPENED') cls += ' ura-pill-ok';
    else if (s === 'BLOCKED_NO_NODE' || s === 'NOT_CONFIGURED' || s === 'OFFLINE' || s === 'QUEUED' || s === 'PARTIAL' || s === 'UNVERIFIED_ON_REAL_HOST') cls += ' ura-pill-warn';
    else if (s === 'REVOKED' || s === 'REFUSED_POLICY' || s === 'KILL_SWITCH' || s === 'FAILED' || s === 'NOT_IMPLEMENTED') cls += ' ura-pill-err';
    return '<span class="' + cls + '">' + esc(s.replace(/_/g, ' ')) + '</span>';
  }

  function fmtTime(ts) {
    if (!ts) return 'never';
    try { return new Date(ts * 1000).toLocaleString(); } catch (e) { return String(ts); }
  }

  var state = {
    pairCode: null,
    lastResult: null,
    terminalMsg: ''
  };

  function resolveEl(containerOrId) {
    if (!containerOrId) return null;
    if (typeof containerOrId === 'string') return document.getElementById(containerOrId);
    return containerOrId;
  }

  function renderCoworkerPanel(containerOrId) {
    var el = resolveEl(containerOrId);
    if (!el) return;
    el.innerHTML = '<div class="ura-card" style="padding:20px;">Loading co-worker computer status...</div>';
    Promise.all([
      apiJson('/api/coworker/nodes'),
      apiJson('/api/coworker/nodes/tasks'),
      apiJson('/api/improvement/proposals')
    ]).then(function (results) {
      var nodesRes = results[0].data || {};
      var tasksRes = results[1].data || {};
      var impRes = results[2].data || {};
      var nodes = nodesRes.nodes || [];
      var caps = nodesRes.capabilities || [];
      var actionStatuses = nodesRes.action_statuses || {};
      var tasks = tasksRes.tasks || [];
      var proposals = impRes.proposals || [];
      var connected = !!nodesRes.node_connected;

      var html = '<div class="cw-node-wrap" style="display:flex;flex-direction:column;gap:16px;">';
      html += '<div class="ura-card" style="padding:20px;border-radius:18px;border:1px solid var(--ura-border);background:var(--ura-surface);">';
      html += '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">';
      html += '<div><h2 style="margin:0;font-size:18px;">Co-worker computer</h2>';
      html += '<p style="margin:4px 0 0;color:var(--ura-text-muted);font-size:13px;">' +
        (connected ? 'Connected via signed outbound channel.' : 'No computer connected — connect one to enable browser, terminal, and desktop tasks.') +
        '</p></div>';
      html += '<div style="display:flex;gap:8px;flex-wrap:wrap;">';
      html += '<a class="ura-btn" href="/api/coworker/nodes/package.tar.gz" download="zonata-coworker-node.tar.gz">' + icon('download', 14) + ' Download node</a>';
      html += '<button type="button" class="ura-btn ura-btn-primary" data-cw-action="pair-code">' + icon('plus', 14) + ' Connect my computer</button>';
      html += '</div></div>';

      if (state.pairCode) {
        html += '<div style="margin-top:14px;padding:14px;border-radius:12px;border:1px solid var(--ura-accent);background:var(--ura-surface-2);">';
        html += '<div style="font-size:13px;font-weight:600;">One-time pairing code (expires ' + esc(fmtTime(state.pairCode.expires_at)) + ')</div>';
        html += '<div style="margin:6px 0;font-family:var(--ura-font-mono);font-size:18px;font-variant-numeric:tabular-nums;">' + esc(state.pairCode.pairing_code) + '</div>';
        html += '<div style="font-size:12px;color:var(--ura-text-muted);">Run on your PC: <code>python agent.py pair --server ' + esc(window.location.origin) + ' --code ' + esc(state.pairCode.pairing_code) + ' --workspace ~/zonata-workspace</code></div>';
        html += '</div>';
      }

      if (nodes.length === 0) {
        html += '<div style="margin-top:14px;padding:14px;border-radius:12px;border:1px dashed var(--ura-border);color:var(--ura-text-muted);font-size:13px;">No computer paired yet.</div>';
      } else {
        html += '<div style="margin-top:14px;display:grid;gap:10px;">';
        nodes.forEach(function (n) {
          html += '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;padding:12px;border-radius:12px;border:1px solid var(--ura-border);">';
          html += '<div><strong>' + esc(n.label || n.node_id) + '</strong> ' + statusPill(n.status) +
            '<div style="font-size:12px;color:var(--ura-text-muted);margin-top:4px;font-variant-numeric:tabular-nums;">' +
            'Platform: ' + esc(n.platform) + ' · v' + esc(n.node_version) +
            ' · Disk free: ' + (n.free_disk_mb != null ? esc(n.free_disk_mb + ' MB') : 'unknown') +
            ' · Last seen: ' + esc(fmtTime(n.last_seen_at)) +
            (n.current_task ? ' · Doing: ' + esc(n.current_task) : '') +
            '</div></div>';
          if (n.status !== 'REVOKED') {
            html += '<button type="button" class="ura-btn" data-cw-revoke="' + esc(n.node_id) + '">Revoke node</button>';
          }
          html += '</div>';
        });
        html += '</div>';
      }
      html += '</div>';

      // Capabilities truth table
      html += '<div class="ura-card" style="padding:20px;border-radius:18px;border:1px solid var(--ura-border);background:var(--ura-surface);">';
      html += '<h3 style="margin:0 0 12px;font-size:15px;">Capabilities</h3>';
      html += '<div style="display:grid;gap:8px;">';
      caps.forEach(function (c) {
        html += '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;padding:8px 0;border-bottom:1px solid var(--ura-border);">';
        html += '<div><div style="font-size:13px;font-weight:500;">' + esc(c.label) + '</div><div style="font-size:12px;color:var(--ura-text-muted);">' + esc(c.detail) + '</div></div>';
        html += statusPill(c.status);
        html += '</div>';
      });
      var notImplActs = Object.keys(actionStatuses).filter(function (k) { return actionStatuses[k] === 'NOT_IMPLEMENTED'; });
      if (notImplActs.length) {
        html += '<div style="margin-top:8px;font-size:12px;color:var(--ura-text-muted);"><strong>Not implemented yet (refused at dispatch):</strong> ' + esc(notImplActs.join(', ')) + '</div>';
      }
      html += '</div></div>';

      // Recent tasks
      html += '<div class="ura-card" style="padding:20px;border-radius:18px;border:1px solid var(--ura-border);background:var(--ura-surface);">';
      html += '<h3 style="margin:0 0 10px;font-size:15px;">Recent tasks</h3>';
      if (tasks.length === 0) {
        html += '<div style="font-size:13px;color:var(--ura-text-muted);">No tasks recorded yet.</div>';
      } else {
        tasks.slice(0, 10).forEach(function (t) {
          html += '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--ura-border);font-size:13px;">';
          html += '<span><code>' + esc(t.action_type) + '</code> ' + esc(t.error_message || (t.payload && t.payload.command) || '') + '</span>';
          html += statusPill(t.status);
          html += '</div>';
        });
      }
      html += '</div>';

      // Improvement loop proposals
      html += '<div class="ura-card" style="padding:20px;border-radius:18px;border:1px solid var(--ura-border);background:var(--ura-surface);">';
      html += '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">';
      html += '<h3 style="margin:0;font-size:15px;">Daily improvement proposals</h3>';
      html += '<button type="button" class="ura-btn" data-cw-action="run-improvement">Check for improvements</button></div>';
      if (proposals.length === 0) {
        html += '<div style="margin-top:8px;font-size:13px;color:var(--ura-text-muted);">No proposals yet. Proposals require a configured model and real evidence.</div>';
      } else {
        proposals.slice(0, 5).forEach(function (p) {
          html += '<div style="margin-top:8px;font-size:13px;display:flex;justify-content:space-between;gap:8px;"><span>' + esc(p.title) + '</span>' + statusPill(p.status) + '</div>';
        });
      }
      html += '</div></div>';

      el.innerHTML = html;

      var pairBtn = el.querySelector('[data-cw-action="pair-code"]');
      if (pairBtn) {
        pairBtn.addEventListener('click', function () {
          apiJson('/api/coworker/nodes/pair-code', { method: 'POST', body: JSON.stringify({ label: 'Owner PC', ttl_seconds: 300 }) })
            .then(function (r) {
              if (r.ok && r.data.pairing_code) {
                state.pairCode = r.data;
              }
              renderCoworkerPanel(el);
            });
        });
      }
      el.querySelectorAll('[data-cw-revoke]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var nid = btn.getAttribute('data-cw-revoke');
          apiJson('/api/coworker/nodes/' + encodeURIComponent(nid) + '/revoke', { method: 'POST', body: JSON.stringify({ reason: 'owner_ui_revoke' }) })
            .then(function () { renderCoworkerPanel(el); });
        });
      });
      var impBtn = el.querySelector('[data-cw-action="run-improvement"]');
      if (impBtn) {
        impBtn.addEventListener('click', function () {
          apiJson('/api/improvement/run', { method: 'POST', body: JSON.stringify({ signals: [] }) })
            .then(function () { renderCoworkerPanel(el); });
        });
      }
    });
  }

  function renderTerminal(containerOrId) {
    var el = resolveEl(containerOrId);
    if (!el) return;
    el.innerHTML = '<div class="ura-card" style="padding:20px;">Checking connected computer...</div>';
    Promise.all([
      apiJson('/api/coworker/nodes'),
      apiJson('/api/coworker/nodes/tasks')
    ]).then(function (results) {
      var nodesRes = results[0].data || {};
      var tasksRes = results[1].data || {};
      var connected = !!nodesRes.node_connected;
      var active = (nodesRes.nodes || []).find(function (n) { return n.online; });
      var termTasks = (tasksRes.tasks || []).filter(function (t) { return t.capability === 'terminal'; });

      var html = '<div class="ura-card" style="padding:20px;border-radius:18px;border:1px solid var(--ura-border);background:var(--ura-surface);">';
      html += '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">';
      html += '<h2 style="margin:0;font-size:18px;">Linux terminal</h2>';
      html += statusPill(connected ? 'ONLINE' : 'BLOCKED_NO_NODE') + '</div>';

      if (!connected) {
        html += '<div style="margin-top:14px;padding:18px;border-radius:12px;border:1px dashed var(--ura-border);color:var(--ura-text-muted);font-size:14px;">' +
          '<strong>No computer connected — connect one in Settings.</strong>' +
          '<p style="margin:6px 0 0;font-size:13px;">The server never runs arbitrary shell commands. Connect your computer in Settings → Co-worker to run governed Linux commands (WSL on Windows).</p>' +
          '<div style="margin-top:12px;"><a class="ura-btn ura-btn-primary" href="#/settings/browser_automation">Open Settings</a></div>' +
          '</div></div>';
        el.innerHTML = html;
        return;
      }

      html += '<p style="margin:6px 0 12px;font-size:13px;color:var(--ura-text-muted);">Connected node: <strong>' + esc(active.label) + '</strong> (' + esc(active.platform) + ') · <strong>PARTIAL</strong>: policy-level confinement only, not an OS sandbox.</p>';
      html += '<form data-cw-term-form style="display:flex;gap:8px;flex-wrap:wrap;">';
      html += '<input type="text" data-cw-term-input placeholder="Enter allow-listed command (e.g. uname -a)" style="flex:1;min-width:200px;padding:8px 12px;border-radius:10px;border:1px solid var(--ura-border);font-family:var(--ura-font-mono);" />';
      html += '<button type="submit" class="ura-btn ura-btn-primary">Queue command</button></form>';
      if (state.terminalMsg) {
        html += '<div style="margin-top:8px;font-size:12px;color:var(--ura-text-muted);">' + esc(state.terminalMsg) + '</div>';
      }
      html += '<div style="margin-top:14px;font-family:var(--ura-font-mono);font-size:12px;display:flex;flex-direction:column;gap:8px;">';
      if (termTasks.length === 0) {
        html += '<div style="color:var(--ura-text-muted);">No terminal commands queued yet.</div>';
      } else {
        termTasks.slice(0, 15).forEach(function (t) {
          var out = (t.result && t.result.output) || t.error_message || '';
          html += '<div style="padding:10px;border-radius:10px;border:1px solid var(--ura-border);background:var(--ura-surface-2);">' +
            '<div style="display:flex;justify-content:space-between;gap:8px;"><span>$ ' + esc((t.payload && t.payload.command) || '') + '</span>' + statusPill(t.status) + '</div>' +
            (out ? '<pre style="margin:6px 0 0;white-space:pre-wrap;word-break:break-word;">' + esc(out) + '</pre>' : '') +
            '</div>';
        });
      }
      html += '</div></div>';
      el.innerHTML = html;

      var form = el.querySelector('[data-cw-term-form]');
      if (form) {
        form.addEventListener('submit', function (e) {
          e.preventDefault();
          var inp = el.querySelector('[data-cw-term-input]');
          var cmd = (inp && inp.value || '').trim();
          if (!cmd) return;
          apiJson('/api/coworker/nodes/tasks', {
            method: 'POST',
            body: JSON.stringify({ capability: 'terminal', action_type: 'terminal.exec', payload: { command: cmd } })
          }).then(function (r) {
            state.terminalMsg = r.ok ? ('Queued task ' + (r.data.task_id || '') + '.') : ('Refused: ' + (r.data.error || r.data.code || r.status));
            renderTerminal(el);
          });
        });
      }
    });
  }

  window.CoworkerNodePanel = {
    render: renderCoworkerPanel,
    renderTerminal: renderTerminal
  };
})();
