/**
 * ZONATA — Owner cockpit (/owner)
 *
 * Cash, decisions and autonomy from /api/owner/*. Read-only; every number comes
 * from a stored snapshot. A 403 is shown as an honest "owner role required",
 * never as fake data.
 */

(function () {
  'use strict';

  class OwnerCockpitWorkspace {
    async render(containerId = 'view-overview') {
      const el = document.getElementById(containerId);
      if (!el) return;
      el.innerHTML = '<div style="padding:32px;color:var(--text-secondary);">Loading owner cockpit…</div>';
      try {
        const [cashRes, decisionsRes, autonomyRes] = await Promise.all([
          fetch('/api/owner/cash'),
          fetch('/api/owner/decisions'),
          fetch('/api/owner/autonomy')
        ]);
        if (cashRes.status === 403) {
          el.innerHTML = '<div style="padding:32px;">Owner or executive role required for the owner cockpit.</div>';
          return;
        }
        const cash = cashRes.ok ? (await cashRes.json()).data : null;
        const decisions = decisionsRes.ok ? (await decisionsRes.json()).data : null;
        const autonomy = autonomyRes.ok ? (await autonomyRes.json()).data : null;
        el.innerHTML = this._view(cash, decisions, autonomy);
      } catch (err) {
        el.innerHTML = '<div style="padding:32px;">Owner cockpit is unavailable right now.</div>';
      }
    }

    _money(value, currency) {
      const n = Number(value || 0);
      return `${currency || 'USD'} ${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
    }

    _card(label, value, hint) {
      return `
        <div style="background:var(--bg-surface); border:1px solid var(--border-color); border-radius:18px; padding:18px 20px;">
          <div style="font-size:12px; color:var(--text-muted); text-transform:uppercase; letter-spacing:.04em;">${label}</div>
          <div style="font-size:24px; font-weight:700; color:var(--text-primary); font-variant-numeric:tabular-nums; margin-top:6px;">${value}</div>
          ${hint ? `<div style="font-size:12px; color:var(--text-secondary); margin-top:4px;">${hint}</div>` : ''}
        </div>`;
    }

    _view(cash, decisions, autonomy) {
      if (!cash) {
        return '<div style="padding:32px;">No cockpit snapshot exists yet. Create a company and record money to populate it.</div>';
      }
      const currency = cash.currency || 'USD';
      const rows = (decisions && decisions.decisions ? decisions.decisions : []).map((d) => `
        <li style="padding:10px 0; border-bottom:1px solid var(--border-color);">
          ${d.title || d.decision || d.goal_id || 'Decision'}
          <span style="color:var(--text-muted); font-size:12px;"> ${d.status || ''}</span>
        </li>`).join('');
      const controls = autonomy && autonomy.controls ? autonomy.controls : {};
      return `
        <div style="max-width:1200px; margin:0 auto; padding:8px 4px 60px; display:flex; flex-direction:column; gap:20px;">
          <div>
            <h1 style="font-size:24px; margin:0 0 4px;">Owner cockpit</h1>
            <p style="margin:0; color:var(--text-secondary);">Cash, decisions and autonomy, from the latest stored snapshot.</p>
          </div>
          <div style="display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:14px;">
            ${this._card('Cash', this._money(cash.cash, currency))}
            ${this._card('Profit', this._money(cash.profit, currency))}
            ${this._card('30-day forecast', this._money(cash.forecast_next_30d, currency))}
            ${this._card('Open decisions', String(decisions ? decisions.open_decisions : 0))}
          </div>
          <div style="display:grid; grid-template-columns:2fr 1fr; gap:14px;">
            <div style="background:var(--bg-surface); border:1px solid var(--border-color); border-radius:18px; padding:18px 20px;">
              <div style="font-weight:600; margin-bottom:6px;">Decisions waiting on you</div>
              ${rows ? `<ul style="list-style:none; margin:0; padding:0;">${rows}</ul>` : '<div style="color:var(--text-secondary);">Nothing is waiting.</div>'}
            </div>
            <div style="background:var(--bg-surface); border:1px solid var(--border-color); border-radius:18px; padding:18px 20px;">
              <div style="font-weight:600; margin-bottom:6px;">Autonomy</div>
              <div style="font-size:13px; color:var(--text-secondary); line-height:1.7;">
                Spend needs owner approval: ${controls.spend_requires_owner ? 'yes' : 'no'}<br>
                Irreversible actions need owner approval: ${controls.irreversible_actions_require_owner ? 'yes' : 'no'}<br>
                Human takeover: ${controls.human_takeover_available ? 'available' : 'unavailable'}
              </div>
            </div>
          </div>
        </div>`;
    }
  }

  window.OwnerCockpitWorkspace = new OwnerCockpitWorkspace();
})();
