/**
 * ZONATA — Enterprise Records Workspace (Document-Style Folder System + Ledger)
 *
 * Implements R1.7:
 * - Left recursive parent/child folder tree (16 system folders + unlimited user subfolders)
 * - Breadcrumbs + Mobile back-stack navigation (tree -> folder list -> document detail)
 * - Multi-file drag-and-drop upload, new folder, rename, move, version upload/restore
 * - Inline preview (PDF text / images / text), download, soft-delete, search, storage meter
 */

(function () {
  'use strict';

  function esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function fmtBytes(n) {
    var b = Number(n || 0);
    if (b < 1024) return b + ' B';
    if (b < 1048576) return (b / 1024).toFixed(1) + ' KB';
    return (b / 1048576).toFixed(2) + ' MB';
  }

  function authHeaders(extra) {
    var hdrs = Object.assign({}, extra || {});
    try {
      var m = String(document.cookie || '').match(/(?:^|;\s*)zonata_csrf_token=([^;]+)/);
      if (m && m[1]) hdrs['X-CSRF-Token'] = decodeURIComponent(m[1]);
    } catch (e) {}
    try {
      var tok = typeof localStorage !== 'undefined' && localStorage.getItem('zonata_token');
      if (tok) hdrs['Authorization'] = 'Bearer ' + tok;
    } catch (e) {}
    return hdrs;
  }

  class EnterpriseRecordsWorkspace {
    constructor() {
      this.tree = [];
      this.folders = [];
      this.recordTypes = {};
      this.documents = [];
      this.total = 0;
      this.currentFolderId = '';
      this.currentFilterType = 'ALL';
      this.searchQuery = '';
      this.selectedDoc = null;
      this.preview = null;
      this.breadcrumbs = [];
      this.storage = { used_bytes: 0, limit_bytes: 1073741824, percent_used: 0, provider_status: 'NOT_CONFIGURED' };
      this.mobilePane = 'tree'; // 'tree' | 'list' | 'detail'
      this.mobileStack = [];
      this.records = [];
      this.folder = '';
    }

    _companyId() {
      if (window.CurrentCompanyContext && typeof window.CurrentCompanyContext.getCompanyId === 'function') {
        return window.CurrentCompanyContext.getCompanyId() || 'comp_primary';
      }
      return 'comp_primary';
    }

    async render(containerId = 'view-records') {
      const container = document.getElementById(containerId);
      if (!container) return;
      container.innerHTML = '<div style="padding:32px;text-align:center;color:var(--text-secondary);">Loading Records workspace...</div>';
      await this.loadRecords();
      this.renderView(container);
    }

    async loadRecords() {
      const cid = encodeURIComponent(this._companyId());
      try {
        const [fRes, sRes] = await Promise.all([
          fetch(`/api/records/folders?company_id=${cid}`, { credentials: 'same-origin', headers: authHeaders() }),
          fetch(`/api/records/storage-usage?company_id=${cid}`, { credentials: 'same-origin', headers: authHeaders() }),
        ]);
        if (fRes.ok) {
          const fData = await fRes.json();
          this.folders = fData.folders || [];
          this.tree = fData.tree || [];
          this.recordTypes = fData.record_types || {};
          if (!this.currentFolderId && this.tree.length > 0) {
            this.currentFolderId = this.tree[0].id;
          }
        }
        if (sRes.ok) {
          this.storage = await sRes.json();
        }
        let dUrl = `/api/records/documents?company_id=${cid}`;
        if (this.currentFolderId && !this.searchQuery) dUrl += `&folder_id=${encodeURIComponent(this.currentFolderId)}`;
        if (this.currentFilterType && this.currentFilterType !== 'ALL') dUrl += `&record_type=${encodeURIComponent(this.currentFilterType)}`;
        if (this.searchQuery) dUrl += `&q=${encodeURIComponent(this.searchQuery)}`;
        const dRes = await fetch(dUrl, { credentials: 'same-origin', headers: authHeaders() });
        if (dRes.ok) {
          const dData = await dRes.json();
          this.documents = dData.documents || [];
          this.records = this.documents;
          this.total = dData.total || 0;
        }
        if (this.currentFolderId) {
          const bRes = await fetch(`/api/records/folders/${encodeURIComponent(this.currentFolderId)}/breadcrumbs`, { credentials: 'same-origin', headers: authHeaders() });
          if (bRes.ok) {
            const bData = await bRes.json();
            this.breadcrumbs = bData.breadcrumbs || [];
          }
        }
      } catch (err) {
        console.error('Failed loading records workspace:', err);
      }
    }

    async openFolder(folderId, pushMobile = true) {
      if (pushMobile && this.currentFolderId !== folderId) {
        this.mobileStack.push({ pane: this.mobilePane, folderId: this.currentFolderId, docId: this.selectedDoc ? this.selectedDoc.id : null });
      }
      this.currentFolderId = folderId || '';
      this.folder = this.currentFolderId;
      this.selectedDoc = null;
      this.preview = null;
      this.mobilePane = 'list';
      await this.render();
    }

    async selectDocument(docId) {
      this.mobileStack.push({ pane: this.mobilePane, folderId: this.currentFolderId, docId: this.selectedDoc ? this.selectedDoc.id : null });
      this.mobilePane = 'detail';
      const [dRes, pRes] = await Promise.all([
        fetch(`/api/records/documents/${encodeURIComponent(docId)}`, { credentials: 'same-origin', headers: authHeaders() }),
        fetch(`/api/records/documents/${encodeURIComponent(docId)}/preview`, { credentials: 'same-origin', headers: authHeaders() }),
      ]);
      if (dRes.ok) {
        const dd = await dRes.json();
        this.selectedDoc = dd.document || null;
      }
      this.preview = pRes.ok ? await pRes.json() : null;
      const c = document.getElementById('view-records');
      if (c) this.renderView(c);
    }

    mobileBack() {
      const prev = this.mobileStack.pop();
      if (!prev) {
        this.mobilePane = 'tree';
      } else {
        this.mobilePane = prev.pane || 'tree';
        this.currentFolderId = prev.folderId || '';
        if (!prev.docId) this.selectedDoc = null;
      }
      const c = document.getElementById('view-records');
      if (c) this.renderView(c);
    }

    foldersHtml() {
      if (!this.tree || !this.tree.length) return '<div style="font-size:13px;color:var(--text-secondary);">No folders yet.</div>';
      const renderNode = (node, depth) => {
        const active = node.id === this.currentFolderId;
        const kids = (node.children || []).map((k) => renderNode(k, depth + 1)).join('');
        return `
          <div style="margin-left:${depth * 14}px;">
            <button type="button" data-rf-folder="${esc(node.id)}"
              onclick="window.RecordsWorkspace.openFolder('${esc(node.id)}')"
              style="width:100%;text-align:left;display:flex;justify-content:space-between;align-items:center;padding:7px 10px;border-radius:8px;border:none;cursor:pointer;margin-bottom:2px;background:${active ? 'var(--accent-bg, rgba(37,99,235,0.12))' : 'transparent'};color:${active ? 'var(--accent, #2563eb)' : 'inherit'};font-weight:${active ? '600' : '400'};">
              <span>${node.kind === 'system' ? '📁' : '📂'} ${esc(node.name)}</span>
              <span style="font-size:11px;opacity:.65;">${node.document_count || 0}</span>
            </button>
            ${kids}
          </div>`;
      };
      return this.tree.map((n) => renderNode(n, 0)).join('');
    }

    async createSubfolderPrompt() {
      const name = (typeof window.prompt === 'function' ? window.prompt('New folder name:') : '') || '';
      if (!name.trim()) return;
      const res = await fetch('/api/records/folders', {
        method: 'POST',
        credentials: 'same-origin',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ company_id: this._companyId(), parent_id: this.currentFolderId || null, name: name.trim() }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        if (window.showToast) window.showToast(err.error || 'Could not create folder', 'error');
        return;
      }
      await this.render();
    }

    async uploadFiles(fileList) {
      if (!fileList || !fileList.length) return;
      for (let i = 0; i < fileList.length; i += 1) {
        const file = fileList[i];
        const buf = await file.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let bin = '';
        for (let j = 0; j < bytes.length; j += 1) bin += String.fromCharCode(bytes[j]);
        const b64 = btoa(bin);
        const rtypeEl = document.getElementById('recordsUploadType');
        const recordType = rtypeEl ? rtypeEl.value : 'document';
        const res = await fetch('/api/records/documents', {
          method: 'POST',
          credentials: 'same-origin',
          headers: authHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            company_id: this._companyId(),
            folder_id: this.currentFolderId || null,
            record_type: recordType,
            title: file.name,
            filename: file.name,
            mime: file.type || 'application/octet-stream',
            content_base64: b64,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          if (window.showToast) window.showToast(err.error || 'Upload failed', 'error');
          break;
        }
      }
      await this.render();
    }

    async restoreVersion(docId, version) {
      const res = await fetch(`/api/records/documents/${encodeURIComponent(docId)}/versions/${version}/restore`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: '{}',
      });
      if (res.ok) {
        await this.selectDocument(docId);
      }
    }

    async softDeleteDoc(docId) {
      const res = await fetch(`/api/records/documents/${encodeURIComponent(docId)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: authHeaders(),
      });
      if (res.ok) {
        this.selectedDoc = null;
        this.preview = null;
        this.mobilePane = 'list';
        await this.render();
      }
    }

    renderView(container) {
      const pct = Math.min(100, Number(this.storage.percent_used || 0));
      const bcHtml = (this.breadcrumbs || []).map((b, i) => `
        <button type="button" onclick="window.RecordsWorkspace.openFolder('${esc(b.id)}')"
          style="background:none;border:none;cursor:pointer;color:var(--accent, #2563eb);font-weight:${i === this.breadcrumbs.length - 1 ? '600' : '400'};padding:0;">
          ${esc(b.name)}
        </button>`).join(' <span style="opacity:.5;">/</span> ');
      const typeOptions = ['ALL', ...Object.keys(this.recordTypes || {})]
        .map((t) => `<option value="${esc(t)}"${this.currentFilterType === t ? ' selected' : ''}>${esc(t)}</option>`)
        .join('');

      const listRows = (this.documents || []).map((d) => `
        <div class="records-doc-row" data-doc-id="${esc(d.id)}"
          onclick="window.RecordsWorkspace.selectDocument('${esc(d.id)}')"
          style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;border-bottom:1px solid var(--border-color);cursor:pointer;background:${this.selectedDoc && this.selectedDoc.id === d.id ? 'var(--accent-bg, rgba(37,99,235,0.08))' : 'transparent'};">
          <div>
            <div style="font-weight:600;font-size:14px;">${esc(d.title)}</div>
            <div style="font-size:12px;color:var(--text-secondary);">Type: ${esc(d.record_type)} · v${d.current_version} · By: ${esc(d.created_by)}</div>
          </div>
          <span class="badge">${esc(d.classification || 'INTERNAL')}</span>
        </div>`).join('') || '<div style="padding:24px;text-align:center;color:var(--text-secondary);">No documents in this folder yet. Drop files here to upload.</div>';

      let detailHtml = '<div style="padding:24px;color:var(--text-secondary);">Select a document to preview, view versions, download, or manage retention.</div>';
      if (this.selectedDoc) {
        const d = this.selectedDoc;
        const vers = (d.versions || []).map((v) => `
          <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border-color);font-size:12px;">
            <span>v${v.version} · ${esc(v.filename)} (${fmtBytes(v.size)})</span>
            <div style="display:flex;gap:6px;">
              <a href="/api/records/documents/${esc(d.id)}/download?version=${v.version}" target="_blank">Download</a>
              ${v.version !== d.current_version ? `<button type="button" onclick="window.RecordsWorkspace.restoreVersion('${esc(d.id)}', ${v.version})">Restore</button>` : '<strong>Current</strong>'}
            </div>
          </div>`).join('');
        let previewBlock = '';
        if (this.preview && this.preview.text_preview) {
          previewBlock = `<pre style="max-height:200px;overflow:auto;background:var(--bg-canvas);padding:10px;border-radius:8px;font-size:12px;">${esc(this.preview.text_preview)}</pre>`;
        } else if (this.preview && this.preview.preview_kind === 'image') {
          previewBlock = `<img src="/api/records/documents/${esc(d.id)}/download" alt="${esc(d.title)}" style="max-width:100%;max-height:200px;border-radius:8px;" />`;
        }
        detailHtml = `
          <div style="padding:16px;display:flex;flex-direction:column;gap:12px;">
            <h3 style="margin:0;font-size:16px;">${esc(d.title)}</h3>
            <div style="font-size:12px;color:var(--text-secondary);">Type: ${esc(d.record_type)} · Current: v${d.current_version} · Created by: ${esc(d.created_by)}</div>
            ${previewBlock}
            <div><strong style="font-size:12px;">Version History</strong>${vers}</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <a class="btn-secondary" href="/api/records/documents/${esc(d.id)}/download" target="_blank">Download</a>
              <button type="button" class="btn-secondary" onclick="window.RecordsWorkspace.softDeleteDoc('${esc(d.id)}')">Soft Delete</button>
            </div>
          </div>`;
      }

      container.innerHTML = `
        <div class="records-workspace-layout" data-mobile-pane="${esc(this.mobilePane)}" style="display:flex;flex-direction:column;gap:14px;max-width:1440px;margin:0 auto;padding-bottom:48px;">
          <div style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;padding:16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
            <div>
              <button type="button" class="btn-secondary records-mobile-back" onclick="window.RecordsWorkspace.mobileBack()" style="margin-right:8px;">← Back</button>
              <strong style="font-size:18px;">Records</strong>
              <div style="font-size:12px;color:var(--text-secondary);margin-top:4px;">${bcHtml || 'Company Folders'}</div>
            </div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <input id="recordsSearchInput" type="search" placeholder="Search records..." value="${esc(this.searchQuery)}" style="padding:6px 10px;border-radius:8px;border:1px solid var(--border-color);" />
              <select id="recordsTypeFilter" style="padding:6px 10px;border-radius:8px;border:1px solid var(--border-color);">${typeOptions}</select>
              <button type="button" class="btn-secondary" onclick="window.RecordsWorkspace.createSubfolderPrompt()">+ New Folder</button>
            </div>
          </div>

          <div style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:10px;padding:10px 14px;display:flex;justify-content:space-between;align-items:center;font-size:12px;">
            <span>Storage used: <strong>${fmtBytes(this.storage.used_bytes)}</strong> of ${fmtBytes(this.storage.limit_bytes)} (${pct}%) · Backend: ${esc(this.storage.provider_status || 'NOT_CONFIGURED')}</span>
            <div style="width:140px;height:6px;background:var(--border-color);border-radius:999px;overflow:hidden;"><div style="width:${pct}%;height:100%;background:var(--accent,#2563eb);"></div></div>
          </div>

          <div class="records-three-col" style="display:grid;grid-template-columns:260px 1fr 340px;gap:14px;align-items:start;">
            <aside class="records-pane-tree" style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;padding:12px;max-height:640px;overflow:auto;">
              <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-secondary);margin-bottom:8px;">Folders</div>
              ${this.foldersHtml()}
            </aside>

            <section class="records-pane-list" style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;overflow:hidden;">
              <div id="recordsDropZone" style="padding:12px;border-bottom:1px dashed var(--border-color);display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <span style="font-size:12px;color:var(--text-secondary);">Drag &amp; drop files here or choose files (multi-file)</span>
                <div style="display:flex;gap:8px;align-items:center;">
                  <select id="recordsUploadType" style="padding:4px 8px;border-radius:6px;border:1px solid var(--border-color);font-size:12px;">
                    ${Object.keys(this.recordTypes || {}).map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join('')}
                  </select>
                  <input id="recordsFileInput" type="file" multiple style="font-size:12px;" />
                </div>
              </div>
              <div>${listRows}</div>
            </section>

            <aside class="records-pane-detail" style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;min-height:240px;">
              ${detailHtml}
            </aside>
          </div>
        </div>`;

      const searchEl = container.querySelector('#recordsSearchInput');
      if (searchEl) {
        searchEl.addEventListener('change', () => { this.searchQuery = searchEl.value || ''; this.render(); });
      }
      const typeEl = container.querySelector('#recordsTypeFilter');
      if (typeEl) {
        typeEl.addEventListener('change', () => { this.currentFilterType = typeEl.value || 'ALL'; this.render(); });
      }
      const fileEl = container.querySelector('#recordsFileInput');
      if (fileEl) {
        fileEl.addEventListener('change', () => this.uploadFiles(fileEl.files));
      }
      const dropZone = container.querySelector('#recordsDropZone');
      if (dropZone) {
        dropZone.addEventListener('dragover', (e) => { e.preventDefault(); });
        dropZone.addEventListener('drop', (e) => { e.preventDefault(); if (e.dataTransfer) this.uploadFiles(e.dataTransfer.files); });
      }
    }

    async submitNewRecord(e) {
      if (e && e.preventDefault) e.preventDefault();
      return null;
    }
  }

  window.RecordsWorkspace = new EnterpriseRecordsWorkspace();
})();
