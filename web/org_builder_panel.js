/* ==========================================================================
   URA Organisation Builder Panel (Prompt 05)
   Apple-style control surface using ura_ui.css tokens and web/icons.js.
   Shows honest TEMPLATE_ONLY vs AI_CEO disclosure, Roles & KRAs/KPIs
   ("no data yet" when unmeasured), Human-required locks, SOP Library,
   12 Corporate Workflows, O6 Capability Gaps, Training & Human SOP Quiz,
   Cited Regulatory Checklist (source_url + checked_on), and Owner Review Pack.
   ========================================================================== */
(function () {
  'use strict';

  var activeTab = 'overview';
  var cachedOverview = null;
  var cachedGaps = [];

  function esc(v) {
    return window.URACore ? window.URACore.escapeHtml(String(v == null ? '' : v)) : String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[c];
    });
  }

  function icon(name) {
    return window.Icon ? window.Icon({ name: name, size: 16 }) : '';
  }

  function activeCompanyId() {
    try {
      if (window.CurrentCompanyContext && typeof window.CurrentCompanyContext.getCompanyId === 'function') {
        return window.CurrentCompanyContext.getCompanyId() || '';
      }
    } catch (e) { /* noop */ }
    return '';
  }

  async function apiCall(path, opts) {
    if (window.URACore && typeof window.URACore.api === 'function') {
      return window.URACore.api(path, opts);
    }
    var r = await fetch(path, opts);
    return r.json();
  }

  function toast(msg) {
    if (window.URACore && typeof window.URACore.toast === 'function') {
      window.URACore.toast(msg);
    }
  }

  async function load(el) {
    var cid = activeCompanyId();
    var q = cid ? ('?company_id=' + encodeURIComponent(cid)) : '';
    try {
      var ov = await apiCall('/api/org/overview' + q);
      cachedOverview = ov || {};
      var gaps = await apiCall('/api/org/capability-gaps' + q);
      cachedGaps = (gaps && gaps.gaps) || [];
    } catch (err) {
      el.innerHTML = '<div class="ura-card" style="padding:20px"><h3>Organisation</h3><p>Could not load organisation data.</p></div>';
      return;
    }
    paint(el);
  }

  function paintTabs() {
    var tabs = [
      ['overview', 'Overview'],
      ['roles', 'Roles & KPIs'],
      ['sops', 'SOP library'],
      ['workflows', 'Workflows'],
      ['training', 'Training & gaps'],
      ['regulatory', 'Regulatory & pack']
    ];
    return '<div class="ura-tabs" role="tablist" style="display:flex;flex-wrap:wrap;gap:6px;margin-block:12px">' +
      tabs.map(function (t) {
        var on = activeTab === t[0];
        return '<button type="button" role="tab" aria-selected="' + (on ? 'true' : 'false') +
          '" data-org-tab="' + t[0] + '" class="ura-btn ' + (on ? 'ura-btn-primary' : 'ura-btn-quiet') + '">' +
          esc(t[1]) + '</button>';
      }).join('') +
    '</div>';
  }

  function paintBody(ov) {
    if (activeTab === 'roles') {
      var roles = ov.roles || [];
      if (!roles.length) return '<div class="ura-empty">No roles built yet.</div>';
      return '<div class="ura-card" style="padding:16px;overflow-x:auto"><table class="ura-table" style="width:100%;border-collapse:collapse">' +
        '<thead><tr><th style="text-align:start">Role</th><th style="text-align:start">Department</th><th style="text-align:start">Type</th><th style="text-align:start">KRAs</th><th style="text-align:start">Spend limit</th><th style="text-align:start">KPI status</th></tr></thead><tbody>' +
        roles.map(function (r) {
          var firstKpi = (r.kpis || [])[0];
          var kpiText = firstKpi ? (esc(firstKpi.name) + ': ' + esc(firstKpi.display_value)) : 'no data yet';
          var badge = r.human_required ? '<span class="ura-pill ura-pill-orange">Human required</span>' : '<span class="ura-pill">AI employee</span>';
          return '<tr><td><strong>' + esc(r.title) + '</strong></td><td>' + esc(r.department_name) + '</td><td>' + badge + '</td><td style="font-variant-numeric:tabular-nums">' + (r.kras || []).length + '</td><td style="font-variant-numeric:tabular-nums">$' + Number(r.spending_limit_usd || 0).toFixed(0) + '</td><td>' + kpiText + '</td></tr>';
        }).join('') +
      '</tbody></table></div>';
    }
    if (activeTab === 'sops') {
      var sops = ov.sops || [];
      if (!sops.length) return '<div class="ura-empty">No SOPs built yet.</div>';
      return '<div class="ura-grid" style="display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))">' +
        sops.map(function (s) {
          var tag = s.is_tailored ? '<span class="ura-pill ura-pill-green">Tailored</span>' : '<span class="ura-pill ura-pill-orange">Not tailored</span>';
          return '<div class="ura-card" style="padding:16px"><div style="display:flex;justify-content:space-between;gap:8px"><strong>' + esc(s.code) + '</strong>' + tag + '</div><div style="margin-block-start:6px;font-weight:600">' + esc(s.title) + '</div><p class="ura-muted" style="margin-block-start:4px">' + esc(s.purpose) + '</p></div>';
        }).join('') +
      '</div>';
    }
    if (activeTab === 'workflows') {
      var wfs = ov.workflows || [];
      if (!wfs.length) return '<div class="ura-empty">No corporate workflows seeded yet.</div>';
      return '<div class="ura-card" style="padding:16px;overflow-x:auto"><table class="ura-table" style="width:100%;border-collapse:collapse">' +
        '<thead><tr><th style="text-align:start">Workflow</th><th style="text-align:start">Category</th><th style="text-align:start">SLA (h)</th><th style="text-align:start">Status</th></tr></thead><tbody>' +
        wfs.map(function (w) {
          return '<tr><td><strong>' + esc(w.title) + '</strong></td><td>' + esc(w.category) + '</td><td style="font-variant-numeric:tabular-nums">' + Number(w.sla_hours || 0).toFixed(0) + '</td><td><span class="ura-pill">' + esc(w.status) + '</span></td></tr>';
        }).join('') +
      '</tbody></table></div>';
    }
    if (activeTab === 'training') {
      var progs = ((ov.training || {}).programmes) || [];
      return '<div class="ura-grid" style="display:grid;gap:12px">' +
        '<div class="ura-card" style="padding:16px"><h3>Training programmes (' + progs.length + ')</h3>' +
        (progs.length ? progs.map(function (p) {
          return '<div class="ura-row" style="display:flex;justify-content:space-between;gap:8px;padding-block:6px"><span>' + esc(p.title) + '</span><span class="ura-pill">' + esc(p.audience) + '</span></div>';
        }).join('') : '<p class="ura-muted">No training programmes yet.</p>') + '</div>' +
        '<div class="ura-card" style="padding:16px"><h3>Capability gaps (O6) (' + cachedGaps.length + ')</h3>' +
        (cachedGaps.length ? cachedGaps.map(function (g) {
          return '<div class="ura-row" style="display:flex;justify-content:space-between;gap:8px;padding-block:6px"><span>' + esc(g.requested_capability) + ' (' + esc(g.license_spdx || 'unlicensed') + ')</span><span class="ura-pill">' + esc(g.status) + '</span></div>';
        }).join('') : '<p class="ura-muted">No capability gaps reported.</p>') + '</div></div>';
    }
    if (activeTab === 'regulatory') {
      var regs = ov.regulatory_checklist || [];
      var decs = ((ov.owner_review_pack || {}).decisions) || [];
      return '<div class="ura-grid" style="display:grid;gap:12px">' +
        '<div class="ura-card" style="padding:16px"><h3>Regulatory checklist (inform-only, never files)</h3>' +
        (regs.length ? regs.map(function (item) {
          var vstat = item.verification_status || 'UNVERIFIED_SOURCE';
          var badge = vstat === 'VERIFIED'
            ? '<span class="ura-pill ura-pill-green">Verified</span>'
            : (vstat === 'UNREACHABLE' ? '<span class="ura-pill ura-pill-orange">Unreachable</span>' : '<span class="ura-pill ura-pill-orange">Unverified source</span>');
          var srcHtml = item.source_url
            ? ('Source: <a href="' + esc(item.source_url) + '" target="_blank" rel="noopener">' + esc(item.source_url) + '</a>' + (item.checked_on ? ' · Checked ' + esc(item.checked_on) : ''))
            : esc(item.source_note || 'source not yet verified, confirm with a qualified adviser');
          return '<div style="padding-block:8px;border-block-end:1px solid var(--ura-line)"><strong>' + esc(item.title) + '</strong> ' + badge + ' <span class="ura-pill">' + esc(item.authority) + '</span><p class="ura-muted">' + esc(item.requirement_summary) + '</p><small>' + srcHtml + '</small></div>';
        }).join('') : '<p class="ura-muted">No checklist items.</p>') + '</div>' +
        '<div class="ura-card" style="padding:16px"><h3>Owner review pack</h3>' +
        (decs.length ? decs.map(function (d) {
          return '<div style="padding-block:6px"><strong>' + esc(d.title) + '</strong><p class="ura-muted">' + esc(d.recommendation || '') + '</p></div>';
        }).join('') : '<p class="ura-muted">No pending owner decisions.</p>') + '</div></div>';
    }
    // Overview tab
    var strat = ov.strategy || {};
    var modePill = ov.build_mode === 'AI_CEO'
      ? '<span class="ura-pill ura-pill-green">AI CEO tailored</span>'
      : '<span class="ura-pill ura-pill-orange">' + esc(ov.build_mode || 'TEMPLATE_ONLY') + '</span>';
    return '<div class="ura-grid" style="display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))">' +
      '<div class="ura-card" style="padding:16px"><div class="ura-muted">Mode</div><div style="margin-block-start:6px;display:flex;gap:6px;flex-wrap:wrap">' + modePill + '<span class="ura-pill">' + esc(ov.build_status || (ov.tailored ? 'DONE' : 'NO_MODEL')) + '</span></div><p class="ura-muted" style="margin-block-start:8px">' + esc(ov.disclosure || '') + '</p></div>' +
      '<div class="ura-card" style="padding:16px"><div class="ura-muted">Archetype & version</div><div style="font-size:18px;font-weight:600;margin-block-start:6px">' + esc(ov.archetype_label || 'Not built') + '</div><div class="ura-muted" style="font-variant-numeric:tabular-nums">v' + esc(ov.version || 0) + ' · ' + (ov.departments || []).length + ' depts · ' + (ov.roles || []).length + ' roles</div></div>' +
      '<div class="ura-card" style="padding:16px"><div class="ura-muted">Controls & compliance</div><div style="font-size:18px;font-weight:600;margin-block-start:6px;font-variant-numeric:tabular-nums">' + (ov.sops || []).length + ' SOPs · ' + (ov.workflows || []).length + ' workflows</div><div class="ura-muted">' + (ov.regulatory_checklist || []).length + ' cited regulatory checks</div></div>' +
      '</div>' +
      '<div class="ura-card" style="padding:16px;margin-block-start:12px"><h3>Strategy & vision</h3><p>' + esc(strat.vision || 'Not set yet.') + '</p><p class="ura-muted">Competitors: ' + esc(strat.competitors_status || 'not researched') + '</p></div>';
  }

  function paint(el) {
    var ov = cachedOverview || {};
    el.innerHTML = '<div style="padding:16px;max-width:1280px;margin-inline:auto">' +
      '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px">' +
        '<div><h2 style="margin:0">' + icon('building') + ' Organisation</h2><p class="ura-muted" style="margin:4px 0 0">Structure, roles, KRAs/KPIs, SOPs, workflows, training and cited checklists.</p></div>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap">' +
          '<button type="button" class="ura-btn ura-btn-primary" id="orgBtnBuild">Build with AI CEO</button>' +
          '<button type="button" class="ura-btn ura-btn-quiet" id="orgBtnEvolve">Propose evolution</button>' +
        '</div>' +
      '</div>' +
      paintTabs() +
      paintBody(ov) +
    '</div>';

    el.querySelectorAll('[data-org-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        activeTab = btn.getAttribute('data-org-tab') || 'overview';
        paint(el);
      });
    });

    var bBtn = el.querySelector('#orgBtnBuild');
    if (bBtn) {
      bBtn.addEventListener('click', async function () {
        bBtn.disabled = true;
        try {
          var cid = activeCompanyId();
          var res = await apiCall('/api/org/build', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ company_id: cid, tailor_with_ai: true, force_rebuild: true })
          });
          toast('Organisation updated (' + ((res && res.build_mode) || 'done') + ')');
          await load(el);
        } catch (err) {
          toast('Could not build organisation');
        } finally {
          bBtn.disabled = false;
        }
      });
    }

    var eBtn = el.querySelector('#orgBtnEvolve');
    if (eBtn) {
      eBtn.addEventListener('click', async function () {
        eBtn.disabled = true;
        try {
          var cid = activeCompanyId();
          var res = await apiCall('/api/org/evolve', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ company_id: cid, trigger: 'ui_refresh', refresh_regulatory: true })
          });
          toast('Organisation evolved to v' + ((res && res.version) || '?'));
          await load(el);
        } catch (err) {
          toast('Could not evolve organisation');
        } finally {
          eBtn.disabled = false;
        }
      });
    }
  }

  window.URAOrgBuilderPanel = { render: load };
})();
