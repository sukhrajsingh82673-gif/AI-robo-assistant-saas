"""Final Phase 1 — company three-dot menu (details, export, delete)."""

from __future__ import annotations

import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_overview_menu_offers_details_export_delete():
    text = (REPO_ROOT / "web" / "company_setup_overview.js").read_text(encoding="utf-8")
    assert 'data-overview-action="details"' in text
    assert 'data-overview-action="export"' in text
    assert 'data-overview-action="delete"' in text
    assert "action === 'export'" in text


def test_menu_labels_are_translated():
    text = (REPO_ROOT / "web" / "i18n.js").read_text(encoding="utf-8")
    assert "'company.overview.details'" in text
    assert "'company.overview.export'" in text
