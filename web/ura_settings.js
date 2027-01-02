/* ==========================================================================
   URA Settings Control Centre — 16 sections, server source of truth,
   one-time localStorage migration cache, presets, secrets, audit, export/import.
   Classic browser script: exposes window.URASettings.
   ========================================================================== */
(function () {
  'use strict';

  var C = window.URACore;
  if (!C) return;

  var ACCENTS = [
    ['blue', '#0071e3'], ['indigo', '#5856d6'], ['purple', '#9d3fc4'],
    ['pink', '#d6246e'], ['orange', '#b85400'], ['green', '#1a7f37'],
    ['graphite', '#48484d']
  ];

  // Quick-control UI cats (backwards compatible with legacy shell routes & suggestions)
  var CATS = [
    { id: 'appearance', icon: 'sun', name: 'Appearance', blurb: 'Theme, colour, size, motion and contrast.' },
    { id: 'language', icon: 'globe', name: 'Language and region', blurb: 'Language, time zone, dates, numbers and currency.' },
    { id: 'ceo', icon: 'crown', name: 'AI CEO and autonomy', blurb: 'How much the CEO decides alone and how it answers.' },
    { id: 'companies', icon: 'briefcase', name: 'Companies', blurb: 'One login owns one company — new or existing.' },
    { id: 'notifications', icon: 'bell', name: 'Notifications', blurb: 'What reaches the bell and the red badge.' },
    { id: 'reports', icon: 'file-text', name: 'Reports', blurb: 'How often reports arrive and what they contain.' },
    { id: 'security', icon: 'shield', name: 'Security and privacy', blurb: 'Sign-in, sessions, audit retention and data region.' },
    { id: 'menu', icon: 'sliders', name: 'Menu and team', blurb: 'Hide screens and manage who has access.' }
  ];

  var SECTION_ICONS = {
    general_organization: 'globe',
    companies: 'briefcase',
    team_access: 'people',
    ai_agents_employees: 'chip',
    spending_budgets: 'dollar',
    integrations: 'layers',
    browser_automation: 'terminal',
    security_compliance: 'shield',
    reports_documents: 'file-text',
    notifications: 'bell',
    data_storage_backups: 'folder',
    infrastructure_stack: 'activity',
    billing_plan: 'dollar',
    appearance_accessibility: 'sun',
    audit_activity: 'lock',
    advanced_danger: 'sliders'
  };

  // Alias routes so both /settings/<legacyCat> and /settings/<16sectionId> resolve cleanly
  var ALIAS_TO_SECTION = {
    appearance: 'appearance_accessibility',
    language: 'general_organization',
    ceo: 'ai_agents_employees',
    ai: 'ai_agents_employees',
    notifications: 'notifications',
    reports: 'reports_documents',
    security: 'security_compliance',
    menu: 'team_access',
    companies: 'companies'
  };

  function deviceLang() {
    var lang = String(navigator.language || 'en').slice(0, 2).toLowerCase();
    return C.LANGS.some(function (l) { return l[0] === lang; }) ? lang : 'en';
  }

  function ctx() {
    var company = C.activeCompany();
    var companies = [];
    try { companies = (typeof state !== 'undefined' && state.companies) || []; } catch (e) { companies = []; }
    var countries = {};
    companies.forEach(function (c) { if (c && c.country) countries[c.country] = true; });
    return {
      company: company,
      companies: companies,
      deviceLang: deviceLang(),
      osReduce: !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches),
      osDark: !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches),
      manyCompanies: companies.length > 3,
      spansCountries: Object.keys(countries).length > 1,
      companyLang: (company && company.language) || null,
      companyRegion: (company && (company.region || company.country)) || null
    };
  }

  function s(v, why) { return { value: v, why: why }; }

  var SET = [
    { key: 'theme', cat: 'appearance', label: 'Theme', hint: 'Light, dark or the same as your device.', type: 'seg',
      options: [['system', 'System'], ['light', 'Light'], ['dark', 'Dark']],
      suggest: function () { return s('system', 'Following your device keeps the app comfortable day and night.'); } },
    { key: 'accent', cat: 'appearance', label: 'Accent colour', hint: 'The one colour used for actions and selected items.', type: 'swatch',
      options: ACCENTS, suggest: function () { return s('blue', 'Blue is the calm default and stays readable in both themes.'); } },
    { key: 'density', cat: 'appearance', label: 'Density', hint: 'Comfortable spacing or a tighter view for long lists.', type: 'seg',
      options: [['comfortable', 'Comfortable'], ['compact', 'Compact']],
      suggest: function (c) {
        return s('comfortable', c.manyCompanies
          ? 'You manage many companies, so Compact shows more rows at once.'
          : 'Comfortable is easiest to read when you are new.');
      } },
    { key: 'sidebar', cat: 'appearance', label: 'Sidebar', hint: 'Show the full menu or just the icons.', type: 'seg',
      options: [['full', 'Full'], ['rail', 'Icons only']],
      suggest: function () { return s('full', 'New users find screens faster with the labels visible.'); } },
    { key: 'textSize', cat: 'appearance', label: 'Text size', hint: 'Scales every screen without breaking the layout.', type: 'seg',
      options: [['90', '90%'], ['100', '100%'], ['115', '115%'], ['130', '130%']],
      suggest: function () { return s('100', '100% matches your device default.'); } },
    { key: 'reduceMotion', cat: 'appearance', label: 'Reduce motion', hint: 'Turns off animation except the live status dot.', type: 'switch',
      suggest: function (c) { return s(c.osReduce, c.osReduce ? 'Your device already asks apps to reduce motion.' : 'Motion is short and only answers your actions.'); } },
    { key: 'contrast', cat: 'appearance', label: 'Higher contrast', hint: 'Stronger borders and darker secondary text.', type: 'switch',
      suggest: function () { return s(false, 'The default palette already meets 4.5:1 contrast.'); } },

    { key: 'lang', cat: 'language', label: 'Language', hint: 'Menus, page titles and common buttons.', type: 'select',
      options: C.LANGS.map(function (l) { return [l[0], l[1]]; }),
      suggest: function (c) {
        var proposed = c.companyLang || c.deviceLang;
        var why = c.companyLang ? 'Your active company works in this language.' : 'This matches your device language.';
        return s(proposed, why);
      } },
    { key: 'tz', cat: 'language', label: 'Time zone', hint: 'Used for the company clock, reports and quiet hours.', type: 'select',
      options: [['auto', 'Automatic']].concat(C.TZS.map(function (z) { return [z, z]; })),
      suggest: function (c) {
        var proposed = (c.company && c.company.timezone) || 'auto';
        return s(proposed, proposed === 'auto' ? 'Automatic follows your device.' : 'This is your active company time zone.');
      } },
    { key: 'hour', cat: 'language', label: 'Clock', hint: '12-hour or 24-hour time.', type: 'seg',
      options: [['auto', 'Automatic'], ['12', '12-hour'], ['24', '24-hour']],
      suggest: function () { return s('auto', 'Automatic follows your language and device.'); } },
    { key: 'dateFmt', cat: 'language', label: 'Date style', hint: 'Day first, month first or year first.', type: 'seg',
      options: [['auto', 'Automatic'], ['dmy', 'Day first'], ['mdy', 'Month first'], ['iso', 'Year first']],
      suggest: function (c) { return s(c.spansCountries ? 'iso' : 'auto', c.spansCountries ? 'Year first is unambiguous across countries.' : 'Automatic follows your language.'); } },
    { key: 'numFmt', cat: 'language', label: 'Number style', hint: 'Grouping and decimal marks for amounts.', type: 'select',
      options: [['auto', 'Automatic'], ['en-US', '1,234.56'], ['en-IN', '1,23,456.78'], ['de-DE', '1.234,56'], ['fr-FR', '1 234,56']],
      suggest: function () { return s('auto', 'Automatic follows your language and company country.'); } },
    { key: 'currency', cat: 'language', label: 'Display currency', hint: 'Amounts keep their real source value until a rate source is connected.', type: 'select',
      options: [['company', 'Each company\'s own currency'], ['USD', 'US dollar'], ['INR', 'Indian rupee'], ['EUR', 'Euro'], ['GBP', 'Pound sterling'], ['AED', 'UAE dirham'], ['JPY', 'Japanese yen']],
      suggest: function () { return s('company', 'Each company shows its own currency, which avoids wrong conversions.'); } },

    { key: 'autonomy', cat: 'ceo', label: 'Autonomy', hint: 'What the CEO may do without asking you.', type: 'seg',
      options: [['ask', 'Ask me first'], ['balanced', 'Balanced'], ['auto', 'Mostly autonomous']],
      suggest: function () { return s('balanced', 'Balanced lets routine work run and asks you for risky or costly decisions.'); } },
    { key: 'payLimit', cat: 'ceo', label: 'Payment limit', hint: 'Anything above this always needs your approval.', type: 'select',
      options: [['0', 'No spend without me'], ['250', 'Up to $250'], ['1000', 'Up to $1,000'], ['5000', 'Up to $5,000'], ['25000', 'Up to $25,000']],
      suggest: function () { return s('1000', '$1,000 covers routine tools while keeping large spend under your control.'); } },
    { key: 'hours', cat: 'ceo', label: 'Working hours', hint: 'Shown in the CEO status pill.', type: 'seg',
      options: [['247', '24/7'], ['biz', 'Business hours'], ['night', 'Overnight']],
      suggest: function () { return s('247', 'Your CEO can keep watching while your team sleeps.'); } },
    { key: 'tone', cat: 'ceo', label: 'How the CEO answers', hint: 'Brief answers or the full detail.', type: 'seg',
      options: [['brief', 'Brief'], ['detailed', 'Detailed']],
      suggest: function () { return s('brief', 'Brief answers make the decision faster; ask for detail when you need it.'); } },

    { key: 'n_approvals', cat: 'notifications', label: 'Approvals', hint: 'When something waits for your decision.', type: 'switch',
      suggest: function () { return s(true, 'Approvals are the one thing only you can clear.'); } },
    { key: 'n_security', cat: 'notifications', label: 'Security', hint: 'High-risk findings and blocked actions.', type: 'switch',
      suggest: function () { return s(true, 'Security warnings are worth seeing immediately.'); } },
    { key: 'n_reports', cat: 'notifications', label: 'Reports', hint: 'When a scheduled report is ready.', type: 'switch',
      suggest: function () { return s(true, 'Reports are sent on the schedule you choose.'); } },
    { key: 'n_builds', cat: 'notifications', label: 'Builds', hint: 'Company build progress and finished steps.', type: 'switch',
      suggest: function () { return s(true, 'Build updates tell you when a company is ready to operate.'); } },
    { key: 'quiet', cat: 'notifications', label: 'Quiet hours', hint: 'Hides the red badge from 22:00 to 07:00. Items still wait in the bell.', type: 'switch',
      suggest: function (c) { return s(c.spansCountries, c.spansCountries ? 'Your companies span time zones, so quiet hours protect your night.' : 'Your companies share a time zone, so a badge is useful around the clock.'); } },

    { key: 'repFreq', cat: 'reports', label: 'Frequency', hint: 'How often the owner report is prepared.', type: 'seg',
      options: [['daily', 'Daily'], ['weekly', 'Weekly'], ['monthly', 'Monthly']],
      suggest: function () { return s('weekly', 'Weekly is enough to see profit move without inbox noise.'); } },
    { key: 'repEmail', cat: 'reports', label: 'Send to', hint: 'The address that receives the report.', type: 'email',
      suggest: function () {
        var email = '';
        try { email = (typeof state !== 'undefined' && state.host && state.host.email) || ''; } catch (e) { email = ''; }
        return s(email, 'Your signed-in owner address is the safest recipient.');
      } },
    { key: 'repProfit', cat: 'reports', label: 'Include profit', hint: 'Revenue, costs and net profit.', type: 'switch',
      suggest: function () { return s(true, 'Profit is the main reason to read the report.'); } },
    { key: 'repSales', cat: 'reports', label: 'Include sales', hint: 'Leads, pipeline and wins.', type: 'switch',
      suggest: function () { return s(true, 'Sales explains where next month\'s profit comes from.'); } },
    { key: 'repSec', cat: 'reports', label: 'Include security', hint: 'Score, findings and blocked actions.', type: 'switch',
      suggest: function () { return s(false, 'Security detail belongs in its own screen unless you must forward it.'); } },

    { key: 'session', cat: 'security', label: 'Stay signed in', hint: 'How long a session lasts before it asks again.', type: 'seg',
      options: [['15m', '15 min'], ['1h', '1 hour'], ['8h', '8 hours'], ['never', 'Until I sign out']],
      suggest: function () { return s('1h', 'One hour balances safety with not interrupting your work.'); } },
    { key: 'audit', cat: 'security', label: 'Keep audit history', hint: 'How long decisions and actions are kept.', type: 'seg',
      options: [['30', '30 days'], ['90', '90 days'], ['365', '1 year']],
      suggest: function () { return s('365', 'A year covers annual reviews and disputes.'); } },
    { key: 'region', cat: 'security', label: 'Data region', hint: 'Where company data should be stored.', type: 'select',
      options: Object.keys(C.REGIONS).map(function (k) { return [k, C.REGIONS[k]]; }),
      suggest: function (c) { return s(c.companyRegion || 'in', 'Keeping data in the company region is the simplest policy to explain.'); } },
    { key: 'terminalOn', cat: 'security', label: 'Show the Terminal', hint: 'The Terminal disappears from the menu and search when off.', type: 'switch',
      suggest: function () { return s(true, 'The Terminal is how agents install tools, so keep it on unless policy forbids it.'); } }
  ];

  // Server Control Centre client state
  var cc = {
    loaded: false,
    loading: false,
    registry: null,
    values: [],
    byKey: {},
    secretsByKey: {},
    approvalsPending: {},
    presets: null,
    scopeType: 'company',
    scopeId: '',
    viewAll: false,
    viewCoverage: false,
    search: '',
    filter: 'all', // all | changed | attention
    activeSection: '',
    historyByKey: {},
    openHistoryKey: '',
    exportPayload: '',
    showImportBox: false,
    importText: '',
    importPreview: null,
    enforcementReport: null,
    antivirusStatus: null,
    savedPresets: [],
    lastError: '',
    llmTestResult: null,
    catalogue: [],
    evals: null,
    catalogueMsg: '',
    evalsMsg: '',
    storageUsage: null
  };
  var _lastContainer = null;

  function esc(v) { return C.escapeHtml(v); }
  function icon(name, tone) {
    return window.Icon ? window.Icon({ name: name || 'sliders', size: 16, tone: tone || 'accent' }) : '';
  }

  function suggestions() {
    var c = ctx();
    var out = {};
    SET.forEach(function (item) {
      try {
        var res = item.suggest(c);
        out[item.key] = { value: String(res.value), why: res.why };
      } catch (e) {
        out[item.key] = { value: String(C.DEFAULTS[item.key]), why: 'Default value.' };
      }
    });
    return out;
  }

  function get(key) { return C.readSettings()[key]; }

  async function persistUiKeyToServer(key, value) {
    var mapped = C.toServerSetting ? C.toServerSetting(key, value) : null;
    if (!mapped) return;
    if (C.beginPendingWrite) C.beginPendingWrite(key);
    try {
      var cur = cc.byKey[mapped.key];
      var expected = cur && cur.overridden_here ? Number(cur.version || 1) : 0;
      var postBody = {
        key: mapped.key,
        value: mapped.value,
        scope_type: mapped.scope_type,
        expected_version: expected,
        reason: 'Updated from Control Centre'
      };
      var res;
      try {
        res = await C.api('/api/settings/v2/values', { method: 'POST', body: postBody });
      } catch (err) {
        if (err && (err.status === 409 || String(err.code || '') === 'VERSION_CONFLICT')) {
          var fresh = await C.api('/api/settings/v2/effective?key=' + encodeURIComponent(mapped.key) + '&scope=' + encodeURIComponent(mapped.scope_type));
          var fSet = fresh && fresh.setting;
          postBody.expected_version = fSet && fSet.overridden_here ? Number(fSet.version || 0) : 0;
          res = await C.api('/api/settings/v2/values', { method: 'POST', body: postBody });
        } else {
          throw err;
        }
      }
      if (res && res.result) {
        cc.byKey[mapped.key] = Object.assign({}, cc.byKey[mapped.key] || {}, res.result, { overridden_here: true });
      }
    } catch (e) { /* leave cache working while keeping honest error on explicit Control Centre saves */ }
    finally {
      if (C.endPendingWrite) C.endPendingWrite(key);
    }
  }

  function set(key, value) {
    var patch = {};
    patch[key] = value;
    C.saveSettings(patch);
    apply();
    document.dispatchEvent(new CustomEvent('ura:settings', { detail: { key: key, value: value } }));
    persistUiKeyToServer(key, value);
  }

  function apply() {
    var s = C.readSettings();
    var root = document.documentElement;
    var effective = s.theme;
    if (s.theme === 'system') {
      effective = (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
    }
    root.setAttribute('data-theme', effective);
    root.setAttribute('data-accent', s.accent);
    root.setAttribute('data-density', s.density);
    root.setAttribute('data-contrast', s.contrast ? 'high' : 'normal');
    root.setAttribute('data-motion', s.reduceMotion ? 'reduce' : 'full');
    root.style.setProperty('--ura-text-scale', String(Number(s.textSize) / 100 || 1));
    root.setAttribute('lang', s.lang);
    root.setAttribute('dir', s.lang === 'ar' ? 'rtl' : 'ltr');
    localStorage.setItem('zonata_theme_preference', s.theme === 'system' ? 'auto' : s.theme);
    var sidebar = document.getElementById('appSidebar');
    if (sidebar) sidebar.classList.toggle('rail', s.sidebar === 'rail');
    if (window.URAShell && window.URAShell.onSettingsApplied) window.URAShell.onSettingsApplied();
  }

  function cycleTheme() {
    var order = ['system', 'light', 'dark'];
    var current = C.readSettings().theme;
    var next = order[(order.indexOf(current) + 1) % order.length];
    set('theme', next);
    C.toast('Theme: ' + next.charAt(0).toUpperCase() + next.slice(1), 'info');
  }

  function useSuggestions(catId) {
    var all = suggestions();
    var keys = SET.filter(function (item) { return !catId || item.cat === catId; }).map(function (item) { return item.key; });
    var patch = {};
    keys.forEach(function (key) { if (all[key]) patch[key] = all[key].value; });
    C.saveSettings(patch);
    apply();
    document.dispatchEvent(new CustomEvent('ura:settings', { detail: { all: keys } }));
    if (C.toServerSetting) {
      var changes = keys.map(function (k) { return C.toServerSetting(k, patch[k]); }).filter(Boolean);
      if (changes.length) {
        C.api('/api/settings/v2/values/bulk', {
          method: 'POST',
          body: { changes: changes, reason: 'Applied Control Centre suggestions' }
        }).then(function () { loadServerState(true); }).catch(function () {});
      }
    }
    C.toast(keys.length + ' suggestion' + (keys.length === 1 ? '' : 's') + ' applied', 'success');
  }

  function allApplied(catId) {
    var all = suggestions();
    var current = C.readSettings();
    return SET.filter(function (item) { return !catId || item.cat === catId; }).every(function (item) {
      return String(current[item.key]) === String(all[item.key].value);
    });
  }

  // ---------------------------------------------------------------------------
  // Server state loader (registry, 322 settings, secrets metadata, presets, approvals)
  // ---------------------------------------------------------------------------
  function isSettingsRouteActive() {
    return !!document.getElementById('view-settings')?.classList.contains('active') || /^#\/settings(\/|$)/.test(window.location.hash || '');
  }

  async function loadServerState(silent) {
    var wantExtras = !!silent || (isSettingsRouteActive() && !cc.extrasLoaded);
    if (cc.loading) {
      if (silent || wantExtras || !cc.loaded) cc.reloadPending = true;
      return;
    }
    cc.loading = true;
    try {
      var fetchSeq = C.currentSettingsSeq ? C.currentSettingsSeq() : 0;
      var regPromise = cc.registry ? Promise.resolve({ registry: cc.registry }) : C.api('/api/settings/v2/registry');
      var valUrl = '/api/settings/v2/values';
      if (cc.scopeType === 'department' && cc.scopeId) valUrl += '?department_id=' + encodeURIComponent(cc.scopeId) + '&scope=department';
      else if (cc.scopeType === 'agent' && cc.scopeId) valUrl += '?agent_id=' + encodeURIComponent(cc.scopeId) + '&scope=agent';
      var valPromise = (C.syncFromServer && !cc.scopeId)
        ? C.syncFromServer(false).then(function (arr) {
            return Array.isArray(arr) ? { settings: arr } : C.api(valUrl);
          })
        : C.api(valUrl);

      var coreArr = await Promise.all([regPromise, valPromise]);
      var regRes = coreArr[0], valRes = coreArr[1];
      if (regRes && regRes.registry) cc.registry = regRes.registry;
      if (valRes && Array.isArray(valRes.settings)) {
        cc.values = valRes.settings;
        cc.byKey = {};
        valRes.settings.forEach(function (v) { cc.byKey[v.key] = v; });
        if (C.applyServerValuesToCache && !cc.scopeId) C.applyServerValuesToCache(valRes.settings, fetchSeq);
        cc.loaded = true;
      }
      if (_lastContainer && isSettingsRouteActive()) {
        render(_lastContainer, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
      }

      if (wantExtras || isSettingsRouteActive()) {
        var extraArr = await Promise.all([
          C.api('/api/settings/v2/secrets').catch(function () { return { secrets: [] }; }),
          C.api('/api/settings/v2/presets').catch(function () { return null; }),
          C.api('/api/settings/v2/approvals?status=PENDING').catch(function () { return { approvals: [] }; }),
          C.api('/api/settings/v2/enforcement-report?verify=0').catch(function () { return null; }),
          C.api('/api/settings/v2/antivirus-status').catch(function () { return null; }),
          C.api('/api/settings/v2/saved-presets').catch(function () { return { saved_presets: [] }; }),
          (!cc.storageUsage && isSettingsRouteActive())
            ? C.api('/api/records/folders').catch(function () { return null; })
            : Promise.resolve(null),
          C.api('/api/llm/catalogue?include_retired=1').catch(function () { return { models: [] }; }),
          C.api('/api/llm/evaluations').catch(function () { return null; })
        ]);
        var secRes = extraArr[0], preRes = extraArr[1], appRes = extraArr[2], enRes = extraArr[3], avRes = extraArr[4], savRes = extraArr[5], st = extraArr[6], catRes = extraArr[7], evalRes = extraArr[8];
        cc.extrasLoaded = true;
        if (catRes && Array.isArray(catRes.models)) cc.catalogue = catRes.models;
        if (evalRes) cc.evals = evalRes;
        if (enRes && enRes.summary) cc.enforcementReport = enRes;
        if (avRes && avRes.mode) cc.antivirusStatus = avRes;
        if (savRes && Array.isArray(savRes.saved_presets)) cc.savedPresets = savRes.saved_presets;
        if (secRes) {
          cc.secretsVaultStatus = secRes.vault_status || 'CONFIGURED';
          cc.secretsVaultMessage = secRes.vault_message || '';
          cc.secretsByKey = {};
          if (Array.isArray(secRes.secrets)) {
            secRes.secrets.forEach(function (sec) { cc.secretsByKey[sec.name] = sec; });
          }
        }
        if (preRes && preRes.presets) cc.presets = preRes.presets;
        if (appRes) {
          cc.approvalsPending = {};
          if (Array.isArray(appRes.approvals)) {
            appRes.approvals.forEach(function (a) { cc.approvalsPending[a.key] = a; });
          }
        }
        if (st && st.usage) cc.storageUsage = st.usage;
        if (_lastContainer && isSettingsRouteActive()) {
          render(_lastContainer, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
        }
      }
    } catch (e) {
      // Unauthenticated or transient offline; shell handles sign-in state
    } finally {
      cc.loading = false;
      if (cc.reloadPending) {
        cc.reloadPending = false;
        setTimeout(function () { loadServerState(isSettingsRouteActive()); }, 0);
      }
    }
  }

  document.addEventListener('ura:settings-hydrated', function () {
    if (_lastContainer && document.getElementById('view-settings')?.classList.contains('active')) {
      render(_lastContainer, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
    }
  });

  // Boot initial server migration + hydration immediately when script loads
  setTimeout(function () { loadServerState(false); }, 0);

  // ---------------------------------------------------------------------------
  // Rendering helpers (Quick controls + Full 16-section server registry controls)
  // ---------------------------------------------------------------------------
  function control(item, value, sug) {
    if (item.type === 'seg') {
      return '<div class="ura-seg" role="group" aria-label="' + esc(item.label) + '">' +
        item.options.map(function (opt) {
          var on = String(value) === String(opt[0]);
          var dot = String(sug.value) === String(opt[0]) ? '<span class="ura-sug-dot" aria-hidden="true"></span>' : '';
          return '<button type="button" class="' + (on ? 'is-on' : '') + '" aria-pressed="' + on + '" data-set="' + esc(item.key) + '" data-value="' + esc(opt[0]) + '">' +
            esc(opt[1]) + dot + '</button>';
        }).join('') + '</div>';
    }
    if (item.type === 'switch') {
      var checked = value === true || value === 'true';
      return '<button type="button" class="ura-switch" role="switch" aria-checked="' + checked + '" aria-label="' + esc(item.label) + '" data-toggle="' + esc(item.key) + '"></button>';
    }
    if (item.type === 'swatch') {
      return '<div class="ura-swatch-row" role="group" aria-label="' + esc(item.label) + '">' +
        item.options.map(function (opt) {
          return '<button type="button" class="ura-swatch' + (String(value) === opt[0] ? ' is-on' : '') + '" style="background:' + opt[1] + '" aria-label="' + esc(opt[0]) + '" aria-pressed="' + (String(value) === opt[0]) + '" data-set="' + esc(item.key) + '" data-value="' + opt[0] + '"></button>';
        }).join('') + '</div>';
    }
    if (item.type === 'email') {
      return '<input class="ura-input" type="email" value="' + esc(value || '') + '" aria-label="' + esc(item.label) + '" data-email="' + esc(item.key) + '" style="max-width:280px;">';
    }
    return '<select class="ura-select" aria-label="' + esc(item.label) + '" data-select="' + esc(item.key) + '">' +
      item.options.map(function (opt) {
        return '<option value="' + esc(opt[0]) + '"' + (String(value) === String(opt[0]) ? ' selected' : '') + '>' + esc(opt[1]) + '</option>';
      }).join('') + '</select>';
  }

  function suggestionBox(item, value, sug) {
    var match = String(value) === String(sug.value);
    if (match) {
      return '<div class="ura-suggest ok">' + icon('check-circle') + '<span><b>Matches our suggestion.</b> ' + esc(sug.why) + '</span></div>';
    }
    return '<div class="ura-suggest">' + icon('sparkles') + '<span><b>Suggested: ' + esc(sug.value) + '.</b> ' + esc(sug.why) +
      ' <button type="button" class="ura-link-btn" data-set="' + esc(item.key) + '" data-value="' + esc(sug.value) + '">Use this</button></span></div>';
  }

  function serverControl(st) {
    if (st.secret) {
      if (cc.secretsVaultStatus === 'NOT_CONFIGURED') {
        return '<div class="ura-cc-secret" data-cc-vault-status="NOT_CONFIGURED">' +
          '<span class="ura-badge not-applied">NOT_CONFIGURED</span>' +
          '<span style="font-size:12px;color:var(--ura-fg-3);">Set ZONATA_SETTINGS_MASTER_KEY to store secrets.</span>' +
          '<input class="ura-input" type="password" disabled placeholder="Vault not configured" aria-label="' + esc(st.label) + '" data-cc-secret-input="' + esc(st.key) + '" style="max-width:190px;">' +
          '<button type="button" class="ura-btn small" disabled data-cc-secret-save="' + esc(st.key) + '">Save key</button>' +
        '</div>';
      }
      var secMeta = cc.secretsByKey[st.key] || st.secret_metadata || {};
      var badge = secMeta.configured
        ? '<span class="ura-badge enforced">Set (••••' + esc(secMeta.last4 || '****') + ')</span>'
        : '<span class="ura-badge">Not set</span>';
      return '<div class="ura-cc-secret">' +
        badge +
        '<input class="ura-input" type="password" autocomplete="new-password" placeholder="Enter new key…" aria-label="' + esc(st.label) + '" data-cc-secret-input="' + esc(st.key) + '" style="max-width:190px;">' +
        '<button type="button" class="ura-btn small primary" data-cc-secret-save="' + esc(st.key) + '">Save key</button>' +
      '</div>';
    }
    if (st.locked_by_platform || st.read_only) {
      return '<div style="display:flex;align-items:center;gap:6px;">' +
        '<span class="ura-badge locked">Locked by platform (read-only)</span>' +
      '</div>';
    }
    if (st.status === 'action') {
      return '<button type="button" class="ura-btn danger small" data-cc-action="' + esc(st.action_id || st.key) + '">Run action</button>';
    }
    if (st.type === 'toggle') {
      var on = !!st.value;
      return '<button type="button" class="ura-switch" role="switch" aria-checked="' + on + '" aria-label="' + esc(st.label) + '" data-cc-toggle="' + esc(st.key) + '"></button>';
    }
    var opts = (st.validation && Array.isArray(st.validation.options) && st.validation.options) || [];
    if ((st.type === 'select' || st.type === 'radio') && opts.length) {
      if (opts.length <= 3) {
        return '<div class="ura-seg" role="group" aria-label="' + esc(st.label) + '">' +
          opts.map(function (o) {
            var active = String(st.value) === String(o);
            return '<button type="button" class="' + (active ? 'is-on' : '') + '" data-cc-set="' + esc(st.key) + '" data-value="' + esc(String(o)) + '">' + esc(String(o)) + '</button>';
          }).join('') + '</div>';
      }
      return '<select class="ura-select" aria-label="' + esc(st.label) + '" data-cc-select="' + esc(st.key) + '">' +
        opts.map(function (o) {
          return '<option value="' + esc(String(o)) + '"' + (String(st.value) === String(o) ? ' selected' : '') + '>' + esc(String(o)) + '</option>';
        }).join('') + '</select>';
    }
    if (st.type === 'number' || st.type === 'currency' || st.type === 'slider') {
      return '<div style="display:flex;gap:6px;align-items:center;">' +
        '<input class="ura-input" type="number" value="' + esc(st.value !== undefined && st.value !== null ? st.value : '') + '" aria-label="' + esc(st.label) + '" data-cc-input="' + esc(st.key) + '" style="max-width:130px;">' +
        '<button type="button" class="ura-btn small" data-cc-save="' + esc(st.key) + '">Save</button>' +
      '</div>';
    }
    var txtVal = Array.isArray(st.value) ? st.value.join(', ') : (st.value !== undefined && st.value !== null ? String(st.value) : '');
    if ((st.key === 'llm_model' || /^ai_model_/.test(st.key)) && cc.catalogue && cc.catalogue.length) {
      var costModeObj = cc.byKey.ai_model_cost_mode;
      var freeOnlyVal = !costModeObj || String(costModeObj.value || 'free_only').toLowerCase() === 'free_only';
      var catChoices = cc.catalogue.filter(function (m) {
        if (String(m.status || '').toUpperCase() === 'RETIRED') return false;
        if (freeOnlyVal && !m.is_free && m.model_id !== 'openrouter/free') return false;
        return true;
      }).slice(0, 60);
      var inList = catChoices.some(function (m) { return m.model_id === txtVal; });
      var retiredMatch = cc.catalogue.find(function (m) {
        return m.model_id === txtVal && String(m.status || '').toUpperCase() === 'RETIRED';
      });
      var modelOpts = catChoices.map(function (m) {
        var tag = m.is_free ? ' [free]' : '';
        var ctxTag = m.context_length ? ' (' + Math.round(m.context_length / 1000) + 'k)' : '';
        return '<option value="' + esc(m.model_id) + '"' + (txtVal === m.model_id ? ' selected' : '') + '>' + esc(m.model_id + tag + ctxTag) + '</option>';
      }).join('');
      if (txtVal && !inList) {
        modelOpts = '<option value="' + esc(txtVal) + '" selected>' + esc(txtVal) + (retiredMatch ? ' [RETIRED]' : ' [custom]') + '</option>' + modelOpts;
      }
      return '<div style="display:flex;flex-direction:column;gap:4px;align-items:flex-end;">' +
        '<select class="ura-select" aria-label="' + esc(st.label) + ' picker" data-cc-select="' + esc(st.key) + '" style="max-width:260px;">' +
          modelOpts +
        '</select>' +
        (retiredMatch ? '<span class="ura-badge" style="color:var(--ura-red);">RETIRED from provider catalogue</span>' : '') +
        '<div style="display:flex;gap:6px;align-items:center;">' +
          '<input class="ura-input" type="text" value="' + esc(txtVal) + '" aria-label="' + esc(st.label) + '" data-cc-input="' + esc(st.key) + '" data-is-list="0" style="max-width:190px;">' +
          '<button type="button" class="ura-btn small" data-cc-save="' + esc(st.key) + '">Save</button>' +
        '</div>' +
      '</div>';
    }
    return '<div style="display:flex;gap:6px;align-items:center;">' +
      '<input class="ura-input" type="text" value="' + esc(txtVal) + '" aria-label="' + esc(st.label) + '" data-cc-input="' + esc(st.key) + '" data-is-list="' + (st.type === 'multiselect' ? '1' : '0') + '" style="max-width:210px;">' +
      '<button type="button" class="ura-btn small" data-cc-save="' + esc(st.key) + '">Save</button>' +
    '</div>';
  }

  function formatValBrief(st, val) {
    if (st.secret || st.sensitive) return '••••••••';
    if (val === undefined || val === null || val === '') return '—';
    if (Array.isArray(val)) return val.length ? val.join(', ') : '—';
    return String(val);
  }

  function renderServerSettingRow(st) {
    var pending = cc.approvalsPending[st.key];
    var isPlatformLocked = !!st.locked_by_platform || st.enforcement_status === 'LOCKED_BY_PLATFORM';
    var statusCode = st.enforcement_status || (
      isPlatformLocked ? 'LOCKED_BY_PLATFORM'
        : (st.status === 'action' ? 'ACTION'
          : (st.enforced ? 'WIRED_NOT_TESTED' : 'NOT_APPLIED'))
    );
    var badgeText = st.badge_label || (
      isPlatformLocked ? 'Locked by platform'
        : (st.status === 'action' ? 'Action'
          : (st.enforced ? (statusCode === 'ENFORCED_TESTED' ? 'Enforced (tested)' : 'Wired, not yet tested') : 'Not applied yet'))
    );
    var statusBadgeClass = statusCode === 'LOCKED_BY_PLATFORM'
      ? 'locked'
      : (statusCode === 'ENFORCED_TESTED'
          ? 'enforced'
          : (statusCode === 'WIRED_NOT_TESTED'
              ? 'waiting'
              : (statusCode === 'ACTION' ? '' : 'not-applied')));
    var statusBadge = '<span class="ura-badge ' + statusBadgeClass + '" data-cc-status="' + esc(statusCode) + '">' + esc(badgeText) + '</span>';
    var approvalBadge = pending
      ? '<span class="ura-badge waiting" data-cc-waiting="' + esc(st.key) + '">Waiting for owner</span>'
      : '';
    var waitingTargetBadge = (!st.enforced && !isPlatformLocked && st.waiting_on_prompt)
      ? '<span class="ura-badge" title="' + esc(st.waiting_reason || '') + '">Target: ' + esc(st.waiting_on_prompt) + '</span>'
      : '';
    var effDisplay = formatValBrief(st, st.value);
    var defDisplay = formatValBrief(st, st.default);
    var sugDisplay = st.secret ? '••••••••' : (st.suggestion !== null && st.suggestion !== undefined && st.suggestion !== '' ? String(st.suggestion) : defDisplay);
    var scopes = Array.isArray(st.allowed_scopes) ? st.allowed_scopes.join(' > ') : (st.source_scope || 'company');
    var whenStr = st.updated_at && C.timeAgo ? C.timeAgo(Number(st.updated_at) * 1000) : '';
    var prevDisplay = st.has_previous ? formatValBrief(st, st.previous_value) : '';
    var histHtml = '';
    if (cc.openHistoryKey === st.key) {
      var evts = cc.historyByKey[st.key] || [];
      histHtml = '<div class="ura-cc-history">' +
        (evts.length
          ? evts.slice(0, 6).map(function (ev) {
              return '<div><b>' + esc(ev.actor || 'user') + '</b> · ' + esc(ev.scope_type || '') + ' · ' + esc(ev.reason || ev.approval_status || '') + '</div>';
            }).join('')
          : '<div>No changes recorded in audit ledger yet.</div>') +
      '</div>';
    }

    return '<div class="ura-setting-row" data-cc-setting="' + esc(st.key) + '">' +
      '<div class="sl">' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">' +
          '<b>' + esc(st.label || st.key) + '</b>' +
          statusBadge + waitingTargetBadge + approvalBadge +
        '</div>' +
        '<div class="sh">What this does: ' + esc(st.description || st.hint || st.key) + '</div>' +
        '<div class="ura-suggest">' + icon('sparkles') + '<span><b>Suggested for new user:</b> ' + esc(sugDisplay) +
          (st.hint ? ' · ' + esc(st.hint) : '') + '</span></div>' +
        '<div class="ura-cc-meta-line">' +
          '<span>Effective: <b>' + esc(effDisplay) + '</b></span>' +
          '<span>· Source: <b>' + esc(st.source_scope || 'default') + '</b>' + (st.source_id ? ' (' + esc(st.source_id) + ')' : '') + '</span>' +
          (st.updated_by ? '<span>· Changed by: <b>' + esc(st.updated_by) + '</b>' + (whenStr ? ' (' + esc(whenStr) + ')' : '') + '</span>' : '') +
          (prevDisplay ? '<span>· Before: <b>' + esc(prevDisplay) + '</b></span>' : '') +
        '</div>' +
        '<div class="ura-cc-meta-line">' +
          '<span>Default: <b>' + esc(defDisplay) + '</b></span>' +
          '<span>· Allowed scopes: <b>' + esc(scopes) + '</b></span>' +
          '<span>· Editable by: <b>' + esc(st.editable_by || 'OWNER') + '</b></span>' +
          '<span>· Approval: <b>' + (st.requires_approval ? 'Required' : 'No') + '</b></span>' +
          '<span class="ura-cc-row-actions">' +
            (!st.secret && st.status !== 'action' && !isPlatformLocked ? '<button type="button" class="ura-btn plain small" data-cc-reset="' + esc(st.key) + '">Reset</button>' : '') +
            (st.has_previous && !st.secret && !isPlatformLocked ? '<button type="button" class="ura-btn plain small" data-cc-reset-prev="' + esc(st.key) + '">Reset to previous</button>' : '') +
            '<button type="button" class="ura-btn plain small" data-cc-history="' + esc(st.key) + '">History</button>' +
          '</span>' +
        '</div>' +
        histHtml +
      '</div>' +
      '<div class="sc">' + serverControl(st) + '</div>' +
    '</div>';
  }

  function renderAntivirusBanner() {
    var av = cc.antivirusStatus;
    if (!av) return '';
    var cls = av.truth_status === 'PARTIAL' ? 'partial' : (av.truth_status === 'LIVE_VERIFIED' ? 'enforced' : 'not-applied');
    return '<div class="ura-suggest" style="margin-bottom:12px;">' + icon('shield') +
      '<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">' +
        '<b>Upload Antivirus:</b>' +
        '<span class="ura-badge ' + cls + '" data-cc-antivirus-badge="' + esc(av.truth_status || '') + '">' + esc(av.truth_status || 'NOT_CONFIGURED') + '</span>' +
        '<span>' + esc(av.label || av.mode || 'Not configured') + '</span>' +
        (av.warning ? '<span style="color:var(--ura-fg-3);">· ' + esc(av.warning) + '</span>' : '') +
      '</div></div>';
  }

  function renderCoveragePage() {
    var er = cc.enforcementReport;
    if (!er || !er.summary) {
      return '<div class="ura-card"><h2 style="margin:0 0 8px;font-size:1rem;">Control Coverage Report</h2><p style="color:var(--ura-fg-2);">Loading enforcement metrics from /api/settings/v2/enforcement-report…</p></div>';
    }
    var sum = er.summary;
    var sectionsMeta = (cc.registry && cc.registry.sections) || [];
    var sectionNames = {};
    sectionsMeta.forEach(function (s) { sectionNames[s.id] = (s.num ? s.num + ' · ' : '') + s.name; });
    var bySec = er.by_section || {};
    var waiting = er.waiting_on_prompt_counts || {};
    return '<div class="ura-card" data-cc-coverage-page="1">' +
      '<h2 style="margin:0 0 6px;font-size:1.05rem;">Control Coverage Report</h2>' +
      '<p style="margin:0 0 12px;color:var(--ura-fg-2);font-size:12.5px;">Live breakdown matching <code>/api/settings/v2/enforcement-report</code>. Enforced means the setting has a registered behaviour test. Ratchet max not-applied baseline: <b>' + esc(String(er.not_applied_baseline_max || 0)) + '</b>.</p>' +
      '<div class="ura-cc-meta-line" style="margin-bottom:12px;font-size:12px;">' +
        '<span class="ura-badge">Total: ' + esc(String(sum.total_count || 0)) + '</span>' +
        '<span class="ura-badge enforced">Enforced (tested): ' + esc(String(sum.enforced_tested_count || 0)) + '</span>' +
        '<span class="ura-badge waiting">Wired, not yet tested: ' + esc(String(sum.wired_not_tested_count || 0)) + '</span>' +
        '<span class="ura-badge not-applied">Not applied yet: ' + esc(String(sum.not_applied_count || 0)) + '</span>' +
        '<span class="ura-badge">Action: ' + esc(String(sum.action_count || 0)) + '</span>' +
        '<span class="ura-badge">Hidden: ' + esc(String(sum.hidden_count || 0)) + '</span>' +
        '<span class="ura-badge locked">Locked by platform: ' + esc(String(sum.locked_by_platform_count || 0)) + '</span>' +
        '<span style="display:none" aria-hidden="true">Enforced: ' + esc(String(sum.enforced_count || 0)) + ' Saved but not applied yet: ' + esc(String(sum.not_applied_count || 0)) + '</span>' +
        Object.keys(waiting).sort().map(function (p) {
          return '<span class="ura-badge">' + esc(p) + ': ' + esc(String(waiting[p])) + ' queued</span>';
        }).join('') +
      '</div>' +
      '<div class="ura-cc-preset-wrap"><table class="ura-cc-preset-table"><thead><tr><th>Section</th><th>Total</th><th>Enforced (tested)</th><th>Wired, not yet tested</th><th>Not applied yet</th><th>Action</th><th>Hidden</th><th>Locked by platform</th></tr></thead><tbody>' +
        Object.keys(bySec).map(function (sid) {
          var b = bySec[sid];
          return '<tr><td><b>' + esc(sectionNames[sid] || sid) + '</b></td><td>' + esc(String(b.total)) + '</td><td>' + esc(String(b.enforced_tested || 0)) + '</td><td>' + esc(String(b.wired_not_tested || 0)) + '</td><td>' + esc(String(b.not_applied)) + '</td><td>' + esc(String(b.action)) + '</td><td>' + esc(String(b.hidden)) + '</td><td>' + esc(String(b.locked_by_platform)) + '</td></tr>';
        }).join('') +
      '</tbody></table></div>' +
    '</div>';
  }

  function renderPresetAndProviderTools() {
    var tableRows = (cc.presets && cc.presets.table) || [
      { control: 'Parallel agents', low: 2, medium: 5, high: 10 },
      { control: 'Self-check rounds', low: 0, medium: 1, high: 2 },
      { control: 'Research depth (sources)', low: 3, medium: 8, high: 15 },
      { control: 'Retries per step', low: 1, medium: 2, high: 3 },
      { control: 'Speed vs quality', low: 'speed', medium: 'balanced', high: 'quality' },
      { control: 'Creativity', low: 0.2, medium: 0.5, high: 0.8 },
      { control: 'Answer length', low: 'brief', medium: 'balanced', high: 'detailed' },
      { control: 'Tool breadth', low: 'minimal', medium: 'standard', high: 'full' }
    ];
    var activePreset = (cc.presets && cc.presets.active_preset) || (cc.byKey.agent_behavior_preset && cc.byKey.agent_behavior_preset.value) || 'medium';
    var llmHtml = cc.llmTestResult
      ? '<div class="ura-suggest ' + (cc.llmTestResult.ok ? 'ok' : '') + '" style="margin-top:8px;">' +
          icon(cc.llmTestResult.ok ? 'check-circle' : 'alert-triangle') +
          '<span><b>' + esc(cc.llmTestResult.provider || 'LLM') + ' / ' + esc(cc.llmTestResult.model || 'none') + ':</b> ' +
          (cc.llmTestResult.ok ? 'Connected' : esc(cc.llmTestResult.error || 'Not configured')) +
          ' · Latency: ' + esc(String(cc.llmTestResult.latency_ms || 0)) + ' ms' +
          ' · Remaining quota: ' + esc(cc.llmTestResult.remaining_quota ? JSON.stringify(cc.llmTestResult.remaining_quota) : 'Not reported by provider') +
          '</span></div>'
      : '';
    var catActiveCount = (cc.catalogue || []).filter(function (m) { return String(m.status || '').toUpperCase() !== 'RETIRED'; }).length;
    var catFreeCount = (cc.catalogue || []).filter(function (m) { return String(m.status || '').toUpperCase() !== 'RETIRED' && m.is_free; }).length;
    var evalScores = (cc.evals && Array.isArray(cc.evals.scores)) ? cc.evals.scores : [];
    var dataClassVal = (cc.byKey.ai_tenant_data_class && cc.byKey.ai_tenant_data_class.value) || 'CONFIDENTIAL';
    var llmErrRaw = (cc.llmTestResult && !cc.llmTestResult.ok && cc.llmTestResult.error) ? String(cc.llmTestResult.error) : '';
    var policyBannerHtml = '';
    if (llmErrRaw.indexOf('DATA_CLASS_POLICY_BLOCKED') !== -1) {
      policyBannerHtml += '<div class="ura-suggest" style="margin-top:8px;border-color:#dc2626;background:rgba(220,38,38,0.08);">' +
        icon('alert-triangle') +
        '<span><b>Blocked by Data Policy (' + esc(String(dataClassVal)) + '):</b> Free or non-confidential models cannot receive non-TEST company data. Choose a <b>Local (Ollama)</b> model, or for non-restricted data a <b>Paid Private</b> zero-retention provider below.</span></div>';
    }
    if (llmErrRaw.indexOf('FREE_ONLY_POLICY_BLOCKED') !== -1) {
      policyBannerHtml += '<div class="ura-suggest" style="margin-top:8px;border-color:#d97706;background:rgba(217,119,6,0.08);">' +
        icon('alert-triangle') +
        '<span><b>Blocked by Cost Mode (free_only):</b> Paid model calls are disabled by server policy. Use a local Ollama model or switch cost mode with owner approval.</span></div>';
    }
    if (llmErrRaw.indexOf('FREE_QUOTA_EXHAUSTED') !== -1) {
      policyBannerHtml += '<div class="ura-suggest" style="margin-top:8px;border-color:#d97706;background:rgba(217,119,6,0.08);">' +
        icon('alert-triangle') +
        '<span><b>Free-Tier Quota Exhausted:</b> Provider rate or daily limit reached. Wait for reset, switch to local Ollama, or configure a paid private key.</span></div>';
    }
    var gatewayPanelHtml = '<div style="margin-top:10px;padding:10px;border:1px solid var(--ura-line-2);border-radius:10px;background:var(--ura-bg-2);">' +
      '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;">' +
        '<div style="font-size:12.5px;"><b>LLM Gateway &amp; Live Catalogue:</b> ' +
          esc(String(catActiveCount)) + ' active models (' + esc(String(catFreeCount)) + ' free) · ' +
          'Data class: <b>' + esc(String(dataClassVal)) + '</b> · ' +
          'Eval: ' + (evalScores.length ? ('Recommended: <b>' + esc(cc.evals.recommended_model || evalScores[0].model_id) + '</b> (' + esc(String(evalScores.length)) + ' scored)') : '<span>Not evaluated yet</span>') +
        '</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
          '<button type="button" class="ura-btn small" data-cc-catalogue-sync="1">' + icon('refresh-cw') + 'Refresh model catalogue</button>' +
          '<button type="button" class="ura-btn small" data-cc-eval-models="1">' + icon('badge') + 'Evaluate free models</button>' +
        '</div>' +
      '</div>' +
      '<div style="margin-top:6px;font-size:12px;color:var(--ura-fg-2);">' +
        '<b>Model setup:</b> Default data class is <b>CONFIDENTIAL</b> (fail-closed). ' +
        '<b>Local (Private):</b> point Ollama / vLLM / llama.cpp at a loopback or private address for $0 private inference. ' +
        '<b>Paid Private:</b> configure Anthropic / OpenAI with zero-retention terms. ' +
        'Free models are for testing only — allowed <b>only</b> when the company is explicitly marked <b>TEST</b>.' +
      '</div>' +
      policyBannerHtml +
      (cc.catalogueMsg ? '<div style="margin-top:4px;font-size:12px;color:var(--ura-blue);">' + esc(cc.catalogueMsg) + '</div>' : '') +
      (cc.evalsMsg ? '<div style="margin-top:4px;font-size:12px;color:var(--ura-blue);">' + esc(cc.evalsMsg) + '</div>' : '') +
    '</div>';
    var savedHtml = '<div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--ura-line-2);">' +
      '<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:8px;">' +
        '<b style="font-size:12.5px;">Saved Presets:</b>' +
        '<input type="text" class="ura-input" placeholder="Preset name…" data-cc-saved-name="1" style="max-width:170px;">' +
        '<button type="button" class="ura-btn small" data-cc-save-preset="1">Save current preset</button>' +
      '</div>' +
      (cc.savedPresets && cc.savedPresets.length
        ? '<div style="display:flex;flex-wrap:wrap;gap:6px;">' + cc.savedPresets.map(function (sp) {
            return '<span class="ura-badge">' + esc(sp.name) + ' (' + esc(String(sp.key_count || 0)) + ') ' +
              '<button type="button" class="ura-link-btn" data-cc-apply-saved-preset="' + esc(sp.preset_id) + '">Apply</button> ' +
              '<button type="button" class="ura-link-btn" data-cc-del-saved-preset="' + esc(sp.preset_id) + '">Delete</button>' +
            '</span>';
          }).join('') + '</div>'
        : '<div style="font-size:12px;color:var(--ura-fg-3);">No saved custom presets yet.</div>') +
    '</div>';

    return '<div class="ura-card" style="margin-bottom:14px;">' +
      '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;">' +
        '<div><h2 style="margin:0;font-size:1rem;">Agent Behaviour Levels (Low / Medium / High)</h2>' +
        '<p style="margin:2px 0 0;font-size:12px;color:var(--ura-fg-2);">Active preset: <b>' + esc(activePreset) + '</b>. Apply a tier, trigger Safe mode, or save a custom snapshot.</p></div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
          ['low', 'medium', 'high'].map(function (lvl) {
            return '<button type="button" class="ura-btn small ' + (activePreset === lvl ? 'primary' : '') + '" data-cc-preset="' + lvl + '">Apply ' + lvl.charAt(0).toUpperCase() + lvl.slice(1) + '</button>';
          }).join('') +
          '<button type="button" class="ura-btn small danger" data-cc-safe-mode="1">Safe mode</button>' +
          '<button type="button" class="ura-btn small" data-cc-llm-test="1">' + icon('zap') + 'Test connection (1 token)</button>' +
        '</div>' +
      '</div>' +
      llmHtml +
      gatewayPanelHtml +
      '<div class="ura-cc-preset-wrap"><table class="ura-cc-preset-table"><thead><tr><th>Control</th><th>Low</th><th>Medium</th><th>High</th></tr></thead><tbody>' +
        tableRows.map(function (r) {
          return '<tr><td><b>' + esc(r.control) + '</b></td><td>' + esc(String(r.low)) + '</td><td>' + esc(String(r.medium)) + '</td><td>' + esc(String(r.high)) + '</td></tr>';
        }).join('') +
      '</tbody></table></div>' +
      savedHtml +
    '</div>';
  }

  function filteredServerSettings(sectionId) {
    var list = cc.values.slice();
    if (!cc.viewAll && !cc.search.trim() && cc.filter === 'all' && sectionId) {
      list = list.filter(function (st) { return st.section === sectionId; });
    }
    var q = cc.search.trim().toLowerCase();
    if (q) {
      list = list.filter(function (st) {
        return (st.key || '').toLowerCase().includes(q) ||
          (st.label || '').toLowerCase().includes(q) ||
          (st.description || '').toLowerCase().includes(q) ||
          (st.category || '').toLowerCase().includes(q);
      });
    }
    if (cc.filter === 'changed') {
      list = list.filter(function (st) { return !!st.overridden_here; });
    } else if (cc.filter === 'attention') {
      list = list.filter(function (st) {
        return !!cc.approvalsPending[st.key] || st.status === 'action' || !st.enforced || st.risk === 'CRITICAL';
      });
    }
    return list;
  }

  function renderToolbar(totalVisible, appliedCount, notAppliedCount) {
    var expBox = cc.exportPayload
      ? '<textarea class="ura-cc-export-box" readonly data-cc-export-preview="1">' + esc(cc.exportPayload) + '</textarea>'
      : '';
    var diffHtml = cc.importPreview && Array.isArray(cc.importPreview.changes)
      ? '<div class="ura-cc-preset-wrap" data-cc-import-diff="1"><table class="ura-cc-preset-table"><thead><tr><th>Key</th><th>Scope</th><th>Current</th><th>New</th><th>Approval</th></tr></thead><tbody>' +
          cc.importPreview.changes.map(function (ch) {
            return '<tr><td><b>' + esc(ch.key) + '</b></td><td>' + esc(ch.scope_type) + '</td><td>' + esc(String(ch.current_value)) + '</td><td>' + esc(String(ch.new_value)) + '</td><td>' + (ch.requires_approval ? 'Required' : 'No') + '</td></tr>';
          }).join('') +
        '</tbody></table></div>'
      : '';
    var impBox = cc.showImportBox
      ? '<div class="ura-card" style="margin-bottom:12px;">' +
          '<b>Import Settings JSON (secrets excluded · preview diff before applying)</b>' +
          '<textarea class="ura-cc-export-box" data-cc-import-text="1" placeholder=\'{"settings":{"app_theme":"dark"}}\'>' + esc(cc.importText || '') + '</textarea>' +
          diffHtml +
          '<div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;">' +
            '<button type="button" class="ura-btn small" data-cc-import-preview="1">Preview diff</button>' +
            '<button type="button" class="ura-btn small primary" data-cc-import-apply="1">Apply JSON</button>' +
            '<button type="button" class="ura-btn small" data-cc-import-cancel="1">Cancel</button>' +
          '</div>' +
        '</div>'
      : '';
    var errBanner = cc.lastError
      ? '<div class="ura-cc-error-banner" role="alert" data-cc-error-banner="1"><span><b>Action blocked:</b> ' + esc(cc.lastError) + '</span>' +
          '<button type="button" class="ura-btn plain small" data-cc-dismiss-error="1">Dismiss</button></div>'
      : '';
    var scopeIdBox = (cc.scopeType === 'department' || cc.scopeType === 'agent')
      ? '<input type="text" class="ura-input" placeholder="' + esc(cc.scopeType) + ' ID…" value="' + esc(cc.scopeId || '') + '" aria-label="Target scope ID" data-cc-scope-id="1" style="max-width:130px;">'
      : '';

    return '<div class="ura-cc-toolbar">' +
      '<input type="search" class="ura-input ura-cc-search" placeholder="Search all ' + totalVisible + ' settings…" value="' + esc(cc.search) + '" aria-label="Search settings" data-cc-search="1">' +
      '<div class="ura-cc-filters">' +
        '<button type="button" class="ura-btn small ' + (cc.filter === 'all' && !cc.viewAll && !cc.viewCoverage ? 'primary' : '') + '" data-cc-filter="all">Section</button>' +
        '<button type="button" class="ura-btn small ' + (cc.viewAll && !cc.viewCoverage ? 'primary' : '') + '" data-cc-view="all">All ' + totalVisible + '</button>' +
        '<button type="button" class="ura-btn small ' + (cc.viewCoverage ? 'primary' : '') + '" data-cc-view="coverage">Control coverage</button>' +
        '<button type="button" class="ura-btn small ' + (cc.filter === 'changed' ? 'primary' : '') + '" data-cc-filter="changed">Changed from default</button>' +
        '<button type="button" class="ura-btn small ' + (cc.filter === 'attention' ? 'primary' : '') + '" data-cc-filter="attention">Needs attention</button>' +
        '<select class="ura-select" aria-label="Setting scope" data-cc-scope="1">' +
          ['company', 'organization', 'department', 'agent', 'user'].map(function (sc) {
            return '<option value="' + sc + '"' + (cc.scopeType === sc ? ' selected' : '') + '>Scope: ' + sc + '</option>';
          }).join('') +
        '</select>' + scopeIdBox +
        '<button type="button" class="ura-btn small danger" data-cc-safe-mode="1">Safe mode</button>' +
        '<button type="button" class="ura-btn small" data-cc-export="1">Export JSON</button>' +
        '<button type="button" class="ura-btn small" data-cc-import="1">Import JSON</button>' +
        '<a class="ura-btn small plain" href="#/settings-legacy">Legacy console</a>' +
      '</div>' +
    '</div>' +
    '<div style="font-size:12px;color:var(--ura-fg-2);margin-bottom:10px;">' +
      '<b>' + totalVisible + ' settings</b> across 16 sections · ' +
      '<span>' + appliedCount + ' live-enforced</span> · ' +
      '<span>' + notAppliedCount + ' saved but not applied yet</span>' +
    '</div>' + renderAntivirusBanner() + errBanner + expBox + impBox;
  }

  function renderQuickCardsForAlias(catId) {
    var cat = CATS.filter(function (c) { return c.id === catId; })[0];
    if (!cat) return '';
    if (catId === 'menu') return renderMenuBlock();
    if (catId === 'companies') return renderCompaniesBlock();
    var current = C.readSettings();
    var sug = suggestions();
    var items = SET.filter(function (item) { return item.cat === catId; });
    if (!items.length) return '';
    var done = allApplied(catId);
    return '<div class="ura-card" style="margin-bottom:14px;">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">' +
        '<div><h2 style="margin:0;font-size:1rem;">Quick Preferences — ' + esc(cat.name) + '</h2></div>' +
        '<button class="ura-btn' + (done ? '' : ' primary') + ' small" type="button" data-use-all="' + esc(catId) + '"' + (done ? ' disabled' : '') + '>' +
          icon('sparkles') + (done ? 'All suggestions applied' : 'Use all ' + items.length + ' suggestions') + '</button>' +
      '</div>' +
      items.map(function (item) {
        var value = current[item.key];
        var itemSug = sug[item.key];
        return '<div class="ura-setting-row"><div class="sl"><b>' + esc(item.label) + '</b><div class="sh">' + esc(item.hint) + '</div>' +
          suggestionBox(item, value, itemSug) + '</div><div class="sc">' + control(item, value, itemSug) + '</div></div>';
      }).join('') +
    '</div>';
  }

  function renderCompaniesBlock() {
    var active = C.activeCompany();
    var body = active
      ? '<div class="ura-row"><div class="rt"><b>' + esc(active.name || 'Company') + '</b><small>Status: ' + esc(active.status || 'DRAFT') + ' · ' + esc(active.company_type || 'NEW') + '</small></div>' +
        '<button type="button" class="ura-btn" onclick="window.navigateTo(\'/company/' + esc(active.id || active.company_id) + '/overview\')">Open Company Details</button></div>'
      : '<div style="font-size:13px;color:var(--ura-fg-2);">No company created yet. You can create one company for this login.</div>';
    return '<div class="ura-card" style="margin-bottom:14px;">' +
      '<h2 style="margin:0 0 6px;font-size:1rem;">One login = one company</h2>' +
      '<p style="margin:0 0 12px;color:var(--ura-fg-2);font-size:13px;">One login owns one company — either created and built by ZONATA, or your existing real business connected here.</p>' +
      body + '</div>';
  }

  function renderMenuBlock() {
    var current = C.readSettings();
    var hidden = Array.isArray(current.hidden) ? current.hidden : [];
    var screens = (window.URAScreens && window.URAScreens.NAV) ? window.URAScreens.NAV : [];
    var rows = screens.filter(function (item) { return item.id !== 'overview' && item.id !== 'settings'; }).map(function (item) {
      var visible = hidden.indexOf(item.id) === -1;
      return '<div class="ura-setting-row"><div class="sl"><b>' + esc(item.label) + '</b><div class="sh">' + esc(item.group) + ' screen</div></div>' +
        '<div class="sc"><button type="button" class="ura-switch" role="switch" aria-checked="' + visible + '" aria-label="Show ' + esc(item.label) + '" data-menu="' + esc(item.id) + '"></button></div></div>';
    }).join('');
    var host = null;
    try { host = (typeof state !== 'undefined' && state.host) || null; } catch (e) { host = null; }
    return '<div class="ura-grid k2" style="align-items:start;margin-bottom:14px;">' +
      '<div class="ura-card"><h2 style="margin:0 0 6px;font-size:1rem;">Screens</h2>' +
        '<p style="margin:0 0 8px;color:var(--ura-fg-2);font-size:12.5px;">Overview and Settings always stay visible.</p>' + rows + '</div>' +
      '<div class="ura-card"><h2 style="margin:0 0 6px;font-size:1rem;">Team & Active Sessions</h2>' +
        '<div class="ura-row"><div class="ura-avatar">' + esc((host && host.name ? host.name : 'O').charAt(0).toUpperCase()) + '</div>' +
        '<div class="rt"><b>' + esc((host && host.name) || 'Owner') + '</b><small>' + esc((host && host.email) || 'owner@local') + ' · Owner</small></div>' +
        '<span class="ura-pill good">Active</span></div>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;">' +
          '<button type="button" class="ura-btn" onclick="fetch(\'/api/auth/sessions\',{credentials:\'same-origin\'}).then(r=>r.json()).then(d=>showToast(\'Active sessions: \'+(d.sessions||[]).filter(s=>s.status===\'ACTIVE\').length,\'info\'))">View Active Sessions</button>' +
          '<button type="button" class="ura-btn danger" onclick="revokeServerSession(true).then(()=>renderApp())">Sign out all devices</button>' +
        '</div></div></div>';
  }

  function render(container, sub) {
    if (!container) return;
    _lastContainer = container;
    var parts = String(sub || '').split('/').filter(Boolean);
    var routeArg = parts[0] || '';
    var aliasCat = CATS.some(function (c) { return c.id === routeArg; }) ? routeArg : '';
    var sections = (cc.registry && cc.registry.sections) || [];

    var sectionId = cc.activeSection || (ALIAS_TO_SECTION[routeArg] || '');
    if (!sectionId && sections.some(function (sec) { return sec.id === routeArg; })) {
      sectionId = routeArg;
    } else if (routeArg && ALIAS_TO_SECTION[routeArg]) {
      sectionId = ALIAS_TO_SECTION[routeArg];
    } else if (routeArg && sections.some(function (sec) { return sec.id === routeArg; })) {
      sectionId = routeArg;
    } else if (!sectionId && sections.length) {
      sectionId = sections[0].id;
    }
    cc.activeSection = sectionId;

    var erSum = (cc.enforcementReport && cc.enforcementReport.summary) || null;
    var appliedCount = erSum
      ? Number(erSum.enforced_count || 0)
      : cc.values.filter(function (v) { return !!v.enforced || !!v.locked_by_platform; }).length;
    var notAppliedCount = erSum
      ? Number(erSum.not_applied_count || 0)
      : cc.values.filter(function (v) { return !v.enforced && v.status !== 'action' && v.status !== 'hidden' && !v.locked_by_platform; }).length;
    var totalVisible = erSum ? Number(erSum.total_count || 0) : (cc.values.length || SET.length);

    var navHtml = sections.length
      ? sections.map(function (sec) {
          var isOn = !cc.viewAll && !cc.viewCoverage && sec.id === sectionId;
          return '<button type="button" class="' + (isOn ? 'is-active' : '') + '" data-cc-section="' + esc(sec.id) + '">' +
            icon(SECTION_ICONS[sec.id] || 'sliders') +
            '<span><b>' + esc(sec.num + ' · ' + sec.name) + '</b><small>' + esc(String(sec.setting_count || 0)) + ' settings</small></span>' +
          '</button>';
        }).join('')
      : CATS.map(function (cat) {
          return '<button type="button" data-settings-cat="' + cat.id + '">' + icon(cat.icon) + '<span><b>' + esc(cat.name) + '</b></span></button>';
        }).join('');

    var rowsToShow = cc.loaded ? filteredServerSettings(sectionId) : [];
    var sectionObj = sections.filter(function (sec) { return sec.id === sectionId; })[0];
    var sectionBody = '';

    if (cc.viewCoverage) {
      sectionBody += renderCoveragePage();
    } else {
      if (aliasCat) sectionBody += renderQuickCardsForAlias(aliasCat);
      if (sectionId === 'ai_agents_employees' || cc.viewAll) sectionBody += renderPresetAndProviderTools();
      if (sectionId === 'companies' && !aliasCat) sectionBody += renderCompaniesBlock();
      if (sectionId === 'team_access' && !aliasCat) sectionBody += renderMenuBlock();

      if (cc.loaded) {
        if (!cc.extrasLoaded && isSettingsRouteActive() && !cc.loading) {
          setTimeout(function () { loadServerState(true); }, 0);
        }
        var listTitle = cc.viewAll
          ? 'All Settings (' + rowsToShow.length + ')'
          : (sectionObj ? sectionObj.num + ' · ' + sectionObj.name + ' (' + rowsToShow.length + ')' : 'Settings (' + rowsToShow.length + ')');
        sectionBody += '<div class="ura-card">' +
          '<h2 style="margin:0 0 8px;font-size:1rem;">' + esc(listTitle) + '</h2>' +
          (sectionObj && !cc.viewAll ? '<p style="margin:0 0 12px;color:var(--ura-fg-2);font-size:12.5px;">' + esc(sectionObj.description) + '</p>' : '') +
          (rowsToShow.length ? rowsToShow.map(renderServerSettingRow).join('') : '<div style="padding:12px 0;color:var(--ura-fg-3);">No settings match your current search or filter.</div>') +
        '</div>';
      } else if (!aliasCat) {
        sectionBody += '<div class="ura-card"><div class="ura-host-loading">Loading Settings Control Centre…</div></div>';
        loadServerState(false);
      }
    }

    container.innerHTML =
      '<div class="ura-page-head">' +
        '<div><div class="ura-eyebrow">Workspace</div><h1 class="ura-title">Settings</h1>' +
        '<p class="ura-subtitle">Deep control across 16 sections with server enforcement status, presets, RBAC, and immutable audit history.</p></div>' +
        '<div class="ura-head-actions"><button class="ura-btn" type="button" data-use-all="all">' + icon('sparkles') + 'Use all suggestions</button></div>' +
      '</div>' +
      renderToolbar(totalVisible, appliedCount, notAppliedCount) +
      '<div class="ura-settings-layout">' +
        '<div class="ura-settings-nav" role="tablist">' + navHtml + '</div>' +
        '<div class="ura-settings-body">' + sectionBody + '</div>' +
      '</div>';
  }

  // ---------------------------------------------------------------------------
  // Delegated Control Handlers
  // ---------------------------------------------------------------------------
  async function saveServerSetting(key, val, reason) {
    if (key === 'files_antivirus_enabled' && val === false && !reason) {
      var entered = window.prompt('Provide a documented audit reason for disabling antivirus scanning:', 'Controlled test upload verification');
      if (!entered || entered.trim().length < 3) {
        C.toast('Antivirus disable requires an audit reason (min 3 characters).', 'error');
        return;
      }
      reason = entered.trim();
    }
    var cur = cc.byKey[key];
    var expected = cur && cur.overridden_here ? Number(cur.version || 1) : 0;
    cc.lastError = '';
    try {
      var saveBody = {
        key: key,
        value: val,
        scope_type: cc.scopeType || 'company',
        expected_version: expected,
        reason: reason || 'Control Centre update'
      };
      if ((cc.scopeType === 'department' || cc.scopeType === 'agent') && cc.scopeId) {
        saveBody.scope_id = cc.scopeId;
      }
      var res = await C.api('/api/settings/v2/values', {
        method: 'POST',
        body: saveBody
      });
      var r = res && res.result ? res.result : res;
      C.toast(r && r.applied === false ? 'Saved (not applied yet)' : 'Saved', 'success');
      await loadServerState(true);
    } catch (e) {
      if (String(e.message || '').toLowerCase().includes('approval')) {
        C.toast('Queued for owner approval', 'info');
        await loadServerState(true);
      } else {
        cc.lastError = e.message || 'Save failed';
        C.toast(cc.lastError, 'error');
        render(document.getElementById('view-settings'), cc.activeSection);
      }
    }
  }

  function bind(container) {
    if (!container || container.getAttribute('data-ura-settings-bound') === '1') return;
    container.setAttribute('data-ura-settings-bound', '1');

    container.addEventListener('input', function (e) {
      var srch = e.target.closest('[data-cc-search]');
      if (srch) {
        cc.search = srch.value || '';
        render(container, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
        var nextInp = container.querySelector('[data-cc-search]');
        if (nextInp) { nextInp.focus(); nextInp.setSelectionRange(cc.search.length, cc.search.length); }
        return;
      }
      var impTxt = e.target.closest('[data-cc-import-text]');
      if (impTxt) { cc.importText = impTxt.value || ''; }
    });

    container.addEventListener('change', function (e) {
      var select = e.target.closest('[data-select]');
      if (select) {
        set(select.getAttribute('data-select'), select.value);
        render(container, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
        return;
      }
      var email = e.target.closest('[data-email]');
      if (email) {
        set(email.getAttribute('data-email'), email.value.trim());
        C.toast('Saved', 'success');
        return;
      }
      var ccSel = e.target.closest('[data-cc-select]');
      if (ccSel) {
        saveServerSetting(ccSel.getAttribute('data-cc-select'), ccSel.value);
        return;
      }
      var scopeSel = e.target.closest('[data-cc-scope]');
      if (scopeSel) {
        cc.scopeType = scopeSel.value;
        loadServerState(true);
        return;
      }
      var scopeIdInp = e.target.closest('[data-cc-scope-id]');
      if (scopeIdInp) {
        cc.scopeId = String(scopeIdInp.value || '').trim();
        loadServerState(true);
      }
    });

    container.addEventListener('click', function (e) {
      var secNav = e.target.closest('[data-cc-section]');
      if (secNav) {
        cc.activeSection = secNav.getAttribute('data-cc-section');
        cc.viewAll = false;
        cc.viewCoverage = false;
        cc.filter = 'all';
        render(container, cc.activeSection);
        return;
      }
      var viewAllBtn = e.target.closest('[data-cc-view="all"]');
      if (viewAllBtn) {
        cc.viewAll = true;
        cc.viewCoverage = false;
        cc.filter = 'all';
        render(container, cc.activeSection);
        return;
      }
      var covBtn = e.target.closest('[data-cc-view="coverage"]');
      if (covBtn) {
        cc.viewCoverage = true;
        cc.viewAll = false;
        render(container, cc.activeSection);
        C.api('/api/settings/v2/enforcement-report?verify=0')
          .then(function (r) { if (r && r.summary) { cc.enforcementReport = r; render(container, cc.activeSection); } })
          .catch(function () {});
        return;
      }
      var fltBtn = e.target.closest('[data-cc-filter]');
      if (fltBtn) {
        cc.filter = fltBtn.getAttribute('data-cc-filter');
        cc.viewAll = false;
        cc.viewCoverage = false;
        render(container, cc.activeSection);
        return;
      }
      if (e.target.closest('[data-cc-dismiss-error]')) {
        cc.lastError = '';
        render(container, cc.activeSection);
        return;
      }
      var ccSetBtn = e.target.closest('[data-cc-set]');
      if (ccSetBtn) {
        saveServerSetting(ccSetBtn.getAttribute('data-cc-set'), ccSetBtn.getAttribute('data-value'));
        return;
      }
      var ccTog = e.target.closest('[data-cc-toggle]');
      if (ccTog) {
        var k = ccTog.getAttribute('data-cc-toggle');
        var curVal = !!(cc.byKey[k] && cc.byKey[k].value);
        saveServerSetting(k, !curVal);
        return;
      }
      var ccSave = e.target.closest('[data-cc-save]');
      if (ccSave) {
        var sk = ccSave.getAttribute('data-cc-save');
        var inp = container.querySelector('[data-cc-input="' + sk + '"]');
        if (inp) {
          var v = inp.value;
          if (inp.getAttribute('data-is-list') === '1') {
            v = v.split(',').map(function (x) { return x.trim(); }).filter(Boolean);
          }
          saveServerSetting(sk, v);
        }
        return;
      }
      var secSave = e.target.closest('[data-cc-secret-save]');
      if (secSave) {
        var secKey = secSave.getAttribute('data-cc-secret-save');
        var sInp = container.querySelector('[data-cc-secret-input="' + secKey + '"]');
        var sVal = sInp ? sInp.value : '';
        if (!sVal) { C.toast('Enter a secret value first.', 'error'); return; }
        C.api('/api/settings/v2/secrets', {
          method: 'POST',
          body: { name: secKey, value: sVal, scope_type: cc.scopeType || 'company', reason: 'Updated from UI' }
        }).then(function () {
          if (sInp) sInp.value = '';
          C.toast('Secret encrypted and saved (never returned plaintext)', 'success');
          loadServerState(true);
        }).catch(function (err) { C.toast(err.message || 'Secret save failed', 'error'); });
        return;
      }
      var resetBtn = e.target.closest('[data-cc-reset]');
      if (resetBtn) {
        var rk = resetBtn.getAttribute('data-cc-reset');
        var rBody = { key: rk, scope_type: cc.scopeType || 'company', reason: 'Reset to default from UI' };
        if ((cc.scopeType === 'department' || cc.scopeType === 'agent') && cc.scopeId) rBody.scope_id = cc.scopeId;
        C.api('/api/settings/v2/values/reset', { method: 'POST', body: rBody })
          .then(function () { C.toast('Reset to inherited default', 'success'); loadServerState(true); })
          .catch(function (err) { cc.lastError = err.message || 'Reset failed'; C.toast(cc.lastError, 'error'); render(container, cc.activeSection); });
        return;
      }
      var resetPrevBtn = e.target.closest('[data-cc-reset-prev]');
      if (resetPrevBtn) {
        var rpk = resetPrevBtn.getAttribute('data-cc-reset-prev');
        var rpBody = { key: rpk, scope_type: cc.scopeType || 'company', reason: 'Reset to previous from UI' };
        if ((cc.scopeType === 'department' || cc.scopeType === 'agent') && cc.scopeId) rpBody.scope_id = cc.scopeId;
        C.api('/api/settings/v2/reset-previous', { method: 'POST', body: rpBody })
          .then(function () { C.toast('Restored previous value', 'success'); loadServerState(true); })
          .catch(function (err) { cc.lastError = err.message || 'Restore failed'; C.toast(cc.lastError, 'error'); render(container, cc.activeSection); });
        return;
      }
      var safeBtn = e.target.closest('[data-cc-safe-mode]');
      if (safeBtn) {
        C.api('/api/settings/v2/safe-mode', { method: 'POST', body: { reason: 'Safe mode enabled from UI' } })
          .then(function () { C.toast('Safe mode enabled (strictest Low preset applied)', 'success'); loadServerState(true); })
          .catch(function (err) { cc.lastError = err.message || 'Safe mode failed'; C.toast(cc.lastError, 'error'); render(container, cc.activeSection); });
        return;
      }
      var savePresetBtn = e.target.closest('[data-cc-save-preset]');
      if (savePresetBtn) {
        var pnInp = container.querySelector('[data-cc-saved-name]');
        var pName = pnInp ? String(pnInp.value || '').trim() : '';
        if (!pName) { C.toast('Enter a preset name first.', 'error'); return; }
        C.api('/api/settings/v2/saved-presets', { method: 'POST', body: { name: pName } })
          .then(function () { C.toast('Preset saved', 'success'); loadServerState(true); })
          .catch(function (err) { C.toast(err.message || 'Save preset failed', 'error'); });
        return;
      }
      var applySavedBtn = e.target.closest('[data-cc-apply-saved-preset]');
      if (applySavedBtn) {
        C.api('/api/settings/v2/saved-presets/apply', {
          method: 'POST', body: { preset_id: applySavedBtn.getAttribute('data-cc-apply-saved-preset') }
        }).then(function () { C.toast('Saved preset applied', 'success'); loadServerState(true); })
          .catch(function (err) { C.toast(err.message || 'Apply preset failed', 'error'); });
        return;
      }
      var delSavedBtn = e.target.closest('[data-cc-del-saved-preset]');
      if (delSavedBtn) {
        C.api('/api/settings/v2/saved-presets/delete', {
          method: 'POST', body: { preset_id: delSavedBtn.getAttribute('data-cc-del-saved-preset') }
        }).then(function () { C.toast('Preset removed', 'success'); loadServerState(true); })
          .catch(function (err) { C.toast(err.message || 'Delete preset failed', 'error'); });
        return;
      }
      var histBtn = e.target.closest('[data-cc-history]');
      if (histBtn) {
        var hk = histBtn.getAttribute('data-cc-history');
        if (cc.openHistoryKey === hk) {
          cc.openHistoryKey = '';
          render(container, cc.activeSection);
          return;
        }
        cc.openHistoryKey = hk;
        C.api('/api/settings/v2/audit?key=' + encodeURIComponent(hk) + '&limit=10')
          .then(function (d) { cc.historyByKey[hk] = d.events || []; render(container, cc.activeSection); })
          .catch(function () { cc.historyByKey[hk] = []; render(container, cc.activeSection); });
        return;
      }
      var preBtn = e.target.closest('[data-cc-preset]');
      if (preBtn) {
        var pname = preBtn.getAttribute('data-cc-preset');
        C.api('/api/settings/v2/presets/apply', {
          method: 'POST',
          body: { preset: pname, scope_type: cc.scopeType || 'company', reason: 'Applied behavior preset ' + pname }
        }).then(function () { C.toast('Applied preset: ' + pname, 'success'); loadServerState(true); })
          .catch(function (err) { C.toast(err.message || 'Preset failed', 'error'); });
        return;
      }
      var testBtn = e.target.closest('[data-cc-llm-test]');
      if (testBtn) {
        C.api('/api/llm/test', { method: 'POST', body: { one_token: true } })
          .then(function (res) { cc.llmTestResult = res; render(container, cc.activeSection); })
          .catch(function (err) { cc.llmTestResult = { ok: false, error: err.message }; render(container, cc.activeSection); });
        return;
      }
      if (e.target.closest('[data-cc-catalogue-sync]')) {
        cc.catalogueMsg = 'Syncing provider model catalogue…';
        render(container, cc.activeSection);
        C.api('/api/llm/catalogue/sync', { method: 'POST', body: {} })
          .then(function (res) {
            var retCount = Array.isArray(res.retired_models) ? res.retired_models.length : (res.retired_count || 0);
            cc.catalogueMsg = 'Synced ' + String(res.synced_count || 0) + ' models (' + String(retCount) + ' retired).';
            C.toast(cc.catalogueMsg, 'success');
            loadServerState(true);
          })
          .catch(function (err) {
            cc.catalogueMsg = 'Sync failed: ' + (err.message || 'Provider unavailable');
            C.toast(cc.catalogueMsg, 'error');
            render(container, cc.activeSection);
          });
        return;
      }
      if (e.target.closest('[data-cc-eval-models]')) {
        cc.evalsMsg = 'Running golden-set evaluation on free models…';
        render(container, cc.activeSection);
        C.api('/api/llm/evaluate', { method: 'POST', body: { task_class: 'chat' } })
          .then(function (res) {
            cc.evals = res;
            cc.evalsMsg = res.recommended_model ? ('Evaluated. Recommended: ' + res.recommended_model) : 'Evaluation complete.';
            C.toast(cc.evalsMsg, 'success');
            loadServerState(true);
          })
          .catch(function (err) {
            cc.evalsMsg = 'Evaluation failed: ' + (err.message || 'Model unavailable');
            C.toast(cc.evalsMsg, 'error');
            render(container, cc.activeSection);
          });
        return;
      }
      var expBtn = e.target.closest('[data-cc-export]');
      if (expBtn) {
        C.api('/api/settings/v2/export')
          .then(function (res) { cc.exportPayload = JSON.stringify(res, null, 2); render(container, cc.activeSection); })
          .catch(function (err) { C.toast(err.message || 'Export failed', 'error'); });
        return;
      }
      if (e.target.closest('[data-cc-import]')) {
        cc.showImportBox = !cc.showImportBox;
        cc.importPreview = null;
        render(container, cc.activeSection);
        return;
      }
      if (e.target.closest('[data-cc-import-cancel]')) {
        cc.showImportBox = false;
        cc.importPreview = null;
        render(container, cc.activeSection);
        return;
      }
      if (e.target.closest('[data-cc-import-preview]')) {
        var pBox = container.querySelector('[data-cc-import-text]');
        cc.importText = (pBox && pBox.value) || cc.importText || '';
        try {
          var pJson = JSON.parse(cc.importText || '{}');
          C.api('/api/settings/v2/import/preview', { method: 'POST', body: pJson })
            .then(function (d) { cc.importPreview = d; render(container, cc.activeSection); })
            .catch(function (err) { cc.lastError = err.message || 'Preview failed'; C.toast(cc.lastError, 'error'); render(container, cc.activeSection); });
        } catch (pe) {
          C.toast('Invalid JSON payload', 'error');
        }
        return;
      }
      if (e.target.closest('[data-cc-import-apply]')) {
        var box = container.querySelector('[data-cc-import-text]');
        cc.importText = (box && box.value) || cc.importText || '';
        try {
          var parsed = JSON.parse(cc.importText || '{}');
          C.api('/api/settings/v2/import', { method: 'POST', body: parsed })
            .then(function () { cc.showImportBox = false; cc.importPreview = null; cc.importText = ''; C.toast('Settings imported (secrets excluded)', 'success'); loadServerState(true); })
            .catch(function (err) { cc.lastError = err.message || 'Import failed'; C.toast(cc.lastError, 'error'); render(container, cc.activeSection); });
        } catch (parseErr) {
          C.toast('Invalid JSON payload', 'error');
        }
        return;
      }

      // Legacy alias controls (preserved for smooth UX & shell smoke tests)
      var nav = e.target.closest('[data-settings-cat]');
      if (nav) {
        var cat = nav.getAttribute('data-settings-cat');
        window.navigateTo(cat ? '/settings/' + cat : '/settings');
        return;
      }
      var useAll = e.target.closest('[data-use-all]');
      if (useAll) {
        var scope = useAll.getAttribute('data-use-all');
        useSuggestions(scope === 'all' ? '' : scope);
        render(container, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
        return;
      }
      var seg = e.target.closest('[data-set]');
      if (seg && !seg.classList.contains('ura-swatch')) {
        set(seg.getAttribute('data-set'), seg.getAttribute('data-value'));
        render(container, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
        return;
      }
      var swatch = e.target.closest('.ura-swatch[data-set]');
      if (swatch) {
        set(swatch.getAttribute('data-set'), swatch.getAttribute('data-value'));
        render(container, 'appearance');
        return;
      }
      var toggle = e.target.closest('[data-toggle]');
      if (toggle) {
        var key = toggle.getAttribute('data-toggle');
        set(key, !C.readSettings()[key]);
        render(container, (window.URAScreens && window.URAScreens.settingsCategory()) || '');
        return;
      }
      var menu = e.target.closest('[data-menu]');
      if (menu) {
        var id = menu.getAttribute('data-menu');
        var cur = C.readSettings();
        var hidden = Array.isArray(cur.hidden) ? cur.hidden.slice() : [];
        var at = hidden.indexOf(id);
        if (at === -1) hidden.push(id); else hidden.splice(at, 1);
        set('hidden', hidden);
        if (window.URAShell && window.URAShell.renderNav) window.URAShell.renderNav();
        render(container, 'menu');
        return;
      }
    });
  }

  function patchThemeManager() {
    if (!window.ThemeManager) return;
    window.ThemeManager.apply = apply;
    window.ThemeManager.init = function () { apply(); };
    window.ThemeManager.cycle = cycleTheme;
    window.ThemeManager.getPreference = function () {
      var t = C.readSettings().theme;
      return t === 'system' ? 'auto' : t;
    };
  }

  if (window.matchMedia) {
    try {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () {
        if (C.readSettings().theme === 'system') apply();
      });
    } catch (e) {}
  }

  patchThemeManager();
  apply();

  window.URASettings = {
    CATS: CATS,
    SET: SET,
    suggestions: suggestions,
    get: get,
    set: set,
    apply: apply,
    cycleTheme: cycleTheme,
    useSuggestions: useSuggestions,
    allApplied: allApplied,
    loadServerState: loadServerState,
    render: render,
    bind: bind
  };
})();
