"""Final Phase 1 — one login owns exactly one company (D1)."""

from __future__ import annotations

import pathlib
import sys
import time
import uuid

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.db import db  # noqa: E402
from core.company_tenancy import company_state, ensure_primary_company, rollback_primary  # noqa: E402
from core.company_setup.permissions import Principal  # noqa: E402
from core.company_setup.service import CompanySetupError, CompanySetupService  # noqa: E402


def _tenant() -> str:
    tid = f"tnt_p1_{uuid.uuid4().hex[:10]}"
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, ?, ?)",
            (tid, "Phase 1 Test", time.time()),
        )
        conn.commit()
    return tid


def _company(tenant_id: str, name: str, created_at: float) -> str:
    cid = f"comp_p1_{uuid.uuid4().hex[:10]}"
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO companies (company_id, tenant_id, name, country, industry, "
            "company_type, status, currency, timezone, created_at) "
            "VALUES (?, ?, ?, 'IN', 'Testing', 'NEW', 'DRAFT', 'INR', 'UTC', ?)",
            (cid, tenant_id, name, created_at),
        )
        conn.commit()
    return cid


def test_second_company_is_refused_with_409():
    tid = _tenant()
    service = CompanySetupService(tid)
    principal = Principal(user_id=f"usr_{uuid.uuid4().hex[:8]}", tenant_id=tid, role="OWNER")
    first = service.create_company(principal, {"name": "First Co", "type": "NEW"})
    assert first

    try:
        service.create_company(principal, {"name": "Second Co", "type": "NEW"})
        raise AssertionError("second company must be refused")
    except CompanySetupError as exc:
        assert exc.status == 409
        assert exc.code == "ONE_COMPANY_PER_LOGIN"


def test_legacy_multi_company_marks_oldest_and_rolls_back():
    tid = _tenant()
    older = _company(tid, "Older Co", 100.0)
    _company(tid, "Newer Co", 200.0)

    with db.get_connection() as conn:
        state = company_state(conn, tid)
        conn.commit()
    assert state["count"] == 2
    assert state["primary_company_id"] == older
    assert state["can_create_company"] is False
    assert [c["is_primary"] for c in state["companies"]] == [True, False]

    with db.get_connection() as conn:
        rollback_primary(conn, tid)
        conn.commit()
        assert ensure_primary_company(conn, tid) == older
        conn.commit()


def test_other_tenant_company_is_not_visible():
    a = _tenant()
    b = _tenant()
    _company(a, "Alpha Co", 1.0)
    with db.get_connection() as conn:
        state_b = company_state(conn, b)
        conn.commit()
    assert state_b["count"] == 0
    assert state_b["can_create_company"] is True
