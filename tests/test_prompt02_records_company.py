"""Prompt 02 Acceptance Suite (B1-B11 + Safe-Join Traversal/Symlink Tests).

Calls the real running HTTP server (ThreadingHTTPServer + RoboAssistantRequestHandler)
against an isolated temporary SQLite database. Tests B1-B11 are written first
(fail-first before implementation).
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import os
import pathlib
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.db import configure_isolated_test_db, db, tenant_scope as db_tenant_scope


EXPECTED_SYSTEM_FOLDERS = [
    "Company profile",
    "Legal and licences",
    "Finance",
    "HR and people",
    "Operations",
    "Sales and marketing",
    "Technology",
    "Compliance and risk",
    "Strategy and board",
    "SOP library",
    "KRA and KPI",
    "Training",
    "Reports",
    "Agents and employees",
    "Evidence",
    "Exports",
]

EICAR_BYTES = (
    b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http(base: str, method: str, path: str, payload=None, headers=None):
    import json

    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            body = json.loads(raw.decode("utf-8")) if "application/json" in ctype else raw
            return resp.status, dict(resp.headers), body
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = raw
        return exc.code, dict(exc.headers), body


class SafeJoinUnitTests(unittest.TestCase):
    """Mandatory unit tests for single safe_tenant_join helper."""

    def test_safe_join_accepts_nested_tenant_path_and_rejects_traversal_abs_symlink(self):
        from core.path_safety import PathSafetyError, safe_tenant_join

        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp) / "storage_root"
            base.mkdir(parents=True, exist_ok=True)

            good = safe_tenant_join(base, "tnt_alpha", "comp_1", "records", "file_v1.txt")
            expected_root = (base.resolve() / "tnt_alpha").resolve()
            self.assertTrue(good.is_relative_to(expected_root))

            # Reject '..' segments (both Unix and Windows style) and escape attempts
            for bad in (
                ("../tnt_beta/secret.txt",),
                ("comp_1", "..", "..", "etc", "passwd"),
                ("foo\\..\\bar",),
                ("/etc/passwd",),
                ("comp_1", "/abs/path.txt"),
                ("bad\x00name.txt",),
                ("bad\r\nname.txt",),
                ("bad\x1fname.txt",),
            ):
                with self.assertRaises(PathSafetyError, msg=f"Must reject {bad!r}"):
                    safe_tenant_join(base, "tnt_alpha", *bad)

            # Reject symlinks along tenant dir or inside tenant subtree
            outside = pathlib.Path(tmp) / "outside_secret.txt"
            outside.write_text("SECRET", encoding="utf-8")
            tenant_dir = base / "tnt_alpha"
            tenant_dir.mkdir(parents=True, exist_ok=True)
            link_path = tenant_dir / "escape_link"
            try:
                os.symlink(str(outside), str(link_path))
            except (OSError, NotImplementedError):
                return
            with self.assertRaises(PathSafetyError):
                safe_tenant_join(base, "tnt_alpha", "escape_link")
            with self.assertRaises(PathSafetyError):
                safe_tenant_join(base, "tnt_alpha", "escape_link", "child.txt")

            # Also verify assert_safe_existing_file rejects internal symlinks before .resolve()
            from core.path_safety import assert_safe_existing_file
            real_inner = tenant_dir / "real_sub"
            real_inner.mkdir(parents=True, exist_ok=True)
            (real_inner / "doc.txt").write_text("hi", encoding="utf-8")
            internal_sym = tenant_dir / "sym_sub"
            os.symlink(str(real_inner), str(internal_sym))
            with self.assertRaises(PathSafetyError):
                assert_safe_existing_file(base, internal_sym / "doc.txt", tenant_id="tnt_alpha")


class NormalizedEmailBackfillTests(unittest.TestCase):
    """Migration 0045 must backfill legacy identities without merging accounts."""

    def _apply_common_migration(self, conn):
        migration = REPO_ROOT / "migrations" / "common" / "0045_step12_p2_records_company.sql"
        conn.executescript(migration.read_text(encoding="utf-8"))

    def test_backfill_keeps_oldest_and_reports_collision_without_deleting(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(os.path.join(tmp, "backfill.db"))
            try:
                conn.execute(
                    "CREATE TABLE users (user_id TEXT PRIMARY KEY, tenant_id TEXT, email TEXT, "
                    "name TEXT, role TEXT, status TEXT, created_at REAL)"
                )
                conn.execute(
                    "INSERT INTO users VALUES ('u_old', 't1', 'A.B+tag@gmail.com', 'Old', 'OWNER', 'ACTIVE', 10.0)"
                )
                conn.execute(
                    "INSERT INTO users VALUES ('u_new', 't1', 'AB@gmail.com', 'New', 'OWNER', 'ACTIVE', 20.0)"
                )
                conn.execute(
                    "INSERT INTO users VALUES ('u_plain', 't2', 'c@example.com', 'Plain', 'OWNER', 'ACTIVE', 5.0)"
                )
                conn.commit()

                self._apply_common_migration(conn)
                self._apply_common_migration(conn)

                normalized = conn.execute(
                    "SELECT normalized_email, user_id, tenant_id FROM user_normalized_emails "
                    "ORDER BY normalized_email"
                ).fetchall()
                self.assertIn(("ab@gmail.com", "u_old", "t1"), normalized)
                self.assertIn(("c@example.com", "u_plain", "t2"), normalized)
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 3
                )

                conflicts = conn.execute(
                    "SELECT normalized_email, canonical_user_id, colliding_user_id, raw_email "
                    "FROM user_normalized_email_conflicts"
                ).fetchall()
                self.assertEqual(
                    conflicts,
                    [("ab@gmail.com", "u_old", "u_new", "AB@gmail.com")],
                )
            finally:
                conn.close()


class Prompt02RecordsCompanyHTTPTests(unittest.TestCase):
    """B1-B11 real HTTP acceptance tests against ThreadingHTTPServer."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory(prefix="zonata_p02_")
        cls.db_path = os.path.join(cls.tmp_dir.name, "p02.db")
        cls.storage_dir = os.path.join(cls.tmp_dir.name, "obj_store")
        os.makedirs(cls.storage_dir, exist_ok=True)

        cls.prev_env = {k: os.environ.get(k) for k in (
            "ZONATA_TEST_MODE", "ZONATA_PUBLIC_GA_MODE", "ZONATA_STORAGE_BACKEND",
            "ZONATA_LOCAL_STORAGE_DIR", "ZONATA_ALLOW_LOCAL_STORAGE_DEV",
            "APP_ENV", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "S3_ENDPOINT",
            "ZONATA_SETTINGS_MASTER_KEY", "ZONATA_SETTINGS_KEY_FILE",
            "ZONATA_AUTH_SECRET",
        )}
        os.environ["ZONATA_TEST_MODE"] = "1"
        os.environ["ZONATA_PUBLIC_GA_MODE"] = "1"
        os.environ["ZONATA_STORAGE_BACKEND"] = "local"
        os.environ["ZONATA_LOCAL_STORAGE_DIR"] = cls.storage_dir
        os.environ["ZONATA_ALLOW_LOCAL_STORAGE_DEV"] = "1"
        os.environ["APP_ENV"] = "test"
        os.environ["ZONATA_SETTINGS_MASTER_KEY"] = hashlib.sha256(b"p02_master_secret_for_tests").hexdigest()
        os.environ["ZONATA_SETTINGS_KEY_FILE"] = os.path.join(cls.tmp_dir.name, ".settings_master_key")
        os.environ["ZONATA_AUTH_SECRET"] = hashlib.sha256(b"p02_auth_secret_for_tests").hexdigest()
        os.environ.pop("GOOGLE_CLIENT_ID", None)
        os.environ.pop("GOOGLE_CLIENT_SECRET", None)
        os.environ.pop("S3_ENDPOINT", None)

        if not os.environ.get("DATABASE_URL", "").startswith(("postgresql://", "postgres://")):
            configure_isolated_test_db(cls.db_path)

        from http.server import ThreadingHTTPServer
        from api_server import RoboAssistantRequestHandler

        cls.port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), RoboAssistantRequestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for k, v in cls.prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.tmp_dir.cleanup()

    def _register(self, prefix: str, email: str | None = None):
        em = email or f"{prefix}_{uuid.uuid4().hex[:6]}@example.com"
        status, _, body = _http(
            self.base_url,
            "POST",
            "/api/auth/register",
            {"email": em, "password": "Password123!", "name": prefix.title()},
        )
        self.assertIn(status, (200, 201), f"register failed ({status}): {body}")
        token = body.get("access_token") or (body.get("session") or {}).get("access_token")
        headers = {"Authorization": f"Bearer {token}"}
        # If register auto-created a company, inspect companies first; else let caller create
        return {
            "email": em,
            "token": token,
            "headers": headers,
            "tenant_id": body.get("tenant_id"),
            "user_id": body.get("user_id"),
            "company_id": body.get("company_id"),
        }

    def _clean_tenant_create_company(self, prefix: str, name: str):
        """Create a fresh tenant+owner WITHOUT a pre-existing company so /api/v1/companies creates the 1st."""
        from core.auth import TenantManager, UserManager, UserRole, SessionManager

        tenant = TenantManager.create_tenant(name=f"{prefix} Tenant", plan="ENTERPRISE")
        tid = tenant["tenant_id"]
        em = f"{prefix}_{uuid.uuid4().hex[:6]}@example.com"
        user = UserManager.create_user_with_credentials(
            tenant_id=tid,
            email=em,
            name=prefix.title(),
            password="Password123!",
            role=UserRole.OWNER,
            company_id=f"comp_{tid}",
            email_verified=1,
        )
        sess = SessionManager.create_session(
            {
                "user_id": user["user_id"],
                "tenant_id": tid,
                "company_id": f"comp_{tid}",
                "email": em,
                "name": prefix.title(),
                "role": UserRole.OWNER,
                "principal_type": "HUMAN",
                "permissions": ["*"],
            },
            auth_method="password",
        )
        headers = {"Authorization": f"Bearer {sess['access_token']}"}
        st, _, created = _http(
            self.base_url,
            "POST",
            "/api/v1/companies",
            {"name": name, "type": "NEW", "country": "IN", "industry": "Hospitality"},
            headers=headers,
        )
        self.assertEqual(st, 201, f"create company failed ({st}): {created}")
        cid = created["company"]["id"] if "company" in created else created["id"]
        return {"tenant_id": tid, "user_id": user["user_id"], "company_id": cid, "headers": headers, "email": em}

    # ------------------------------------------------------------------ B1-B6
    def test_B1_folders_versions_restore_move_search_soft_delete(self):
        ctx = self._clean_tenant_create_company("b1", "Alpha Records Co")
        cid, hdrs = ctx["company_id"], ctx["headers"]

        # 16 system folders auto-created
        st, _, tree = _http(self.base_url, "GET", f"/api/records/folders?company_id={cid}", headers=hdrs)
        self.assertEqual(st, 200, tree)
        flat_names = [f["name"] for f in tree.get("folders", [])]
        for expected in EXPECTED_SYSTEM_FOLDERS:
            self.assertIn(expected, flat_names, f"Missing system folder {expected}: {flat_names}")

        # System folder cannot be renamed or deleted
        ops_folder = next(f for f in tree["folders"] if f["name"] == "Operations")
        st_ren, _, body_ren = _http(
            self.base_url, "PATCH", f"/api/records/folders/{ops_folder['id']}",
            {"name": "RenamedOps"}, headers=hdrs,
        )
        self.assertEqual(st_ren, 403, body_ren)
        self.assertEqual(body_ren.get("code"), "SYSTEM_FOLDER_IMMUTABLE")

        st_del, _, body_del = _http(
            self.base_url, "DELETE", f"/api/records/folders/{ops_folder['id']}", headers=hdrs,
        )
        self.assertEqual(st_del, 403, body_del)

        # Nested folders: Operations -> Daily Logs -> Shift A
        st, _, f1 = _http(
            self.base_url, "POST", "/api/records/folders",
            {"company_id": cid, "parent_id": ops_folder["id"], "name": "Daily Logs"}, headers=hdrs,
        )
        self.assertEqual(st, 201, f1)
        st, _, f2 = _http(
            self.base_url, "POST", "/api/records/folders",
            {"company_id": cid, "parent_id": f1["folder"]["id"], "name": "Shift A"}, headers=hdrs,
        )
        self.assertEqual(st, 201, f2)
        shift_id = f2["folder"]["id"]

        # Breadcrumbs verify deep nesting
        st, _, bc = _http(self.base_url, "GET", f"/api/records/folders/{shift_id}/breadcrumbs", headers=hdrs)
        self.assertEqual(st, 200, bc)
        self.assertEqual([b["name"] for b in bc["breadcrumbs"]], ["Operations", "Daily Logs", "Shift A"])

        # Upload file -> v1
        v1_bytes = b"Shift A initial log contents\nLine 2 searchable keyword ZONATA_V1"
        st, _, up1 = _http(
            self.base_url,
            "POST",
            "/api/records/documents",
            {
                "company_id": cid,
                "folder_id": shift_id,
                "record_type": "operation_record",
                "title": "Shift A Log",
                "filename": "shift_a.txt",
                "mime": "text/plain",
                "content_base64": base64.b64encode(v1_bytes).decode("ascii"),
            },
            headers=hdrs,
        )
        self.assertEqual(st, 201, up1)
        doc_id = up1["document"]["id"]
        self.assertEqual(up1["document"]["current_version"], 1)

        # Upload v2
        v2_bytes = b"Shift A updated v2 contents\nNew line ZONATA_V2"
        st, _, up2 = _http(
            self.base_url,
            "POST",
            f"/api/records/documents/{doc_id}/versions",
            {
                "filename": "shift_a_v2.txt",
                "mime": "text/plain",
                "content_base64": base64.b64encode(v2_bytes).decode("ascii"),
            },
            headers=hdrs,
        )
        self.assertEqual(st, 201, up2)
        self.assertEqual(up2["document"]["current_version"], 2)

        # Restore v1 -> current download returns v1 bytes
        st, _, rst = _http(
            self.base_url,
            "POST",
            f"/api/records/documents/{doc_id}/versions/1/restore",
            {},
            headers=hdrs,
        )
        self.assertEqual(st, 200, rst)
        st, _, dl = _http(self.base_url, "GET", f"/api/records/documents/{doc_id}/download", headers=hdrs)
        self.assertEqual(st, 200)
        self.assertEqual(dl, v1_bytes)

        # Rename & move to Reports folder
        reports_folder = next(f for f in tree["folders"] if f["name"] == "Reports")
        st, _, mv = _http(
            self.base_url,
            "PATCH",
            f"/api/records/documents/{doc_id}",
            {"title": "Shift A Audited Log", "folder_id": reports_folder["id"]},
            headers=hdrs,
        )
        self.assertEqual(st, 200, mv)
        self.assertEqual(mv["document"]["title"], "Shift A Audited Log")
        self.assertEqual(mv["document"]["folder_id"], reports_folder["id"])

        # Search by keyword in extracted text
        st, _, srch = _http(
            self.base_url,
            "GET",
            f"/api/records/documents?company_id={cid}&q=ZONATA_V1",
            headers=hdrs,
        )
        self.assertEqual(st, 200, srch)
        self.assertTrue(any(d["id"] == doc_id for d in srch["documents"]))

        # Storage usage tracks uploaded bytes
        st, _, quota = _http(self.base_url, "GET", f"/api/records/storage-usage?company_id={cid}", headers=hdrs)
        self.assertEqual(st, 200, quota)
        self.assertGreaterEqual(quota["used_bytes"], len(v1_bytes) + len(v2_bytes))

        # Soft-delete -> hidden & has retention_until
        st, _, sdel = _http(self.base_url, "DELETE", f"/api/records/documents/{doc_id}", headers=hdrs)
        self.assertEqual(st, 200, sdel)
        self.assertIsNotNone(sdel["document"]["deleted_at"])
        self.assertGreater(sdel["document"]["retention_until"], 0)
        st, _, list_after = _http(
            self.base_url, "GET", f"/api/records/documents?company_id={cid}", headers=hdrs
        )
        self.assertFalse(any(d["id"] == doc_id for d in list_after["documents"]))

    def test_B2_path_traversal_and_abs_paths_refused_over_http(self):
        ctx = self._clean_tenant_create_company("b2", "Traversal Test Co")
        cid, hdrs = ctx["company_id"], ctx["headers"]
        st, _, tree = _http(self.base_url, "GET", f"/api/records/folders?company_id={cid}", headers=hdrs)
        ops = next(f for f in tree["folders"] if f["name"] == "Operations")

        for bad_name in ("../escape", "..", "/etc/passwd", "sub\\..\\escape"):
            st, _, body = _http(
                self.base_url,
                "POST",
                "/api/records/folders",
                {"company_id": cid, "parent_id": ops["id"], "name": bad_name},
                headers=hdrs,
            )
            self.assertEqual(st, 400, f"Must reject folder name {bad_name!r}: {body}")

        for bad_fname in ("../../evil.txt", "/etc/shadow", "a\\..\\b.txt"):
            st, _, body = _http(
                self.base_url,
                "POST",
                "/api/records/documents",
                {
                    "company_id": cid,
                    "folder_id": ops["id"],
                    "record_type": "document",
                    "title": "Bad Path Doc",
                    "filename": bad_fname,
                    "mime": "text/plain",
                    "content_base64": base64.b64encode(b"hello").decode("ascii"),
                },
                headers=hdrs,
            )
            self.assertEqual(st, 400, f"Must reject filename {bad_fname!r}: {body}")

    def test_B3_cross_tenant_isolation(self):
        a = self._clean_tenant_create_company("b3a", "Tenant A Co")
        b = self._clean_tenant_create_company("b3b", "Tenant B Co")
        st, _, tree_a = _http(self.base_url, "GET", f"/api/records/folders?company_id={a['company_id']}", headers=a["headers"])
        ops_a = next(f for f in tree_a["folders"] if f["name"] == "Operations")

        st, _, doc_a = _http(
            self.base_url,
            "POST",
            "/api/records/documents",
            {
                "company_id": a["company_id"],
                "folder_id": ops_a["id"],
                "record_type": "document",
                "title": "Confidential A",
                "filename": "secret_a.txt",
                "content_base64": base64.b64encode(b"top secret A").decode("ascii"),
            },
            headers=a["headers"],
        )
        self.assertEqual(st, 201, doc_a)
        doc_a_id = doc_a["document"]["id"]

        for method, path, body in (
            ("GET", f"/api/records/documents/{doc_a_id}", None),
            ("GET", f"/api/records/documents/{doc_a_id}/download", None),
            ("PATCH", f"/api/records/documents/{doc_a_id}", {"title": "Hijacked"}),
            ("DELETE", f"/api/records/documents/{doc_a_id}", None),
            ("POST", "/api/records/folders", {"company_id": a["company_id"], "parent_id": ops_a["id"], "name": "Intruder"}),
        ):
            st_x, _, _ = _http(self.base_url, method, path, body, headers=b["headers"])
            self.assertIn(st_x, (403, 404), f"Cross-tenant {method} {path} returned {st_x}")

    def test_B4_staging_without_storage_returns_not_configured(self):
        ctx = self._clean_tenant_create_company("b4", "Staging Storage Check")
        st, _, tree = _http(self.base_url, "GET", f"/api/records/folders?company_id={ctx['company_id']}", headers=ctx["headers"])
        ops = next(f for f in tree["folders"] if f["name"] == "Operations")

        with mock.patch.dict(os.environ, {"APP_ENV": "staging", "ZONATA_ALLOW_LOCAL_STORAGE_DEV": "0"}, clear=False):
            os.environ.pop("S3_ENDPOINT", None)
            os.environ.pop("R2_ENDPOINT", None)
            os.environ.pop("ZONATA_STORAGE_BACKEND", None)
            st_login, _, lbody = _http(
                self.base_url,
                "POST",
                "/api/auth/login",
                {"email": ctx["email"], "password": "Password123!"},
            )
            self.assertEqual(st_login, 200, lbody)
            tok = lbody.get("token") or lbody.get("access_token")
            self.assertTrue(tok, lbody)
            staging_hdrs = {"Authorization": f"Bearer {tok}"}
            st_up, _, body = _http(
                self.base_url,
                "POST",
                "/api/records/documents",
                {
                    "company_id": ctx["company_id"],
                    "folder_id": ops["id"],
                    "record_type": "document",
                    "title": "Unconfigured Test",
                    "filename": "test.txt",
                    "content_base64": base64.b64encode(b"data").decode("ascii"),
                },
                headers=staging_hdrs,
            )
        self.assertEqual(st_up, 503, body)
        self.assertEqual(body.get("status"), "NOT_CONFIGURED")

    def test_B5_eicar_antivirus_refuses_and_stores_no_bytes(self):
        ctx = self._clean_tenant_create_company("b5", "AV Check Co")
        st, _, tree = _http(self.base_url, "GET", f"/api/records/folders?company_id={ctx['company_id']}", headers=ctx["headers"])
        ops = next(f for f in tree["folders"] if f["name"] == "Operations")

        st_up, _, body = _http(
            self.base_url,
            "POST",
            "/api/records/documents",
            {
                "company_id": ctx["company_id"],
                "folder_id": ops["id"],
                "record_type": "document",
                "title": "Infected Upload",
                "filename": "eicar.txt",
                "content_base64": base64.b64encode(EICAR_BYTES).decode("ascii"),
            },
            headers=ctx["headers"],
        )
        self.assertEqual(st_up, 422, body)
        self.assertEqual(body.get("code"), "ANTIVIRUS_INFECTED")
        eicar_sha = hashlib.sha256(EICAR_BYTES).hexdigest()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM record_versions WHERE tenant_id = ? AND sha256 = ?",
                (ctx["tenant_id"], eicar_sha),
            ).fetchone()
        self.assertIsNone(row, "Infected bytes must not appear in record_versions")

    def test_B6_oversized_upload_refused(self):
        ctx = self._clean_tenant_create_company("b6", "Size Limit Co")
        st, _, tree = _http(self.base_url, "GET", f"/api/records/folders?company_id={ctx['company_id']}", headers=ctx["headers"])
        ops = next(f for f in tree["folders"] if f["name"] == "Operations")

        # Temporarily lower max upload limit to 1 KB via Settings / env helper for deterministic fast HTTP test,
        # AND test large payload enforcement (> cap -> 413 FILE_TOO_LARGE)
        oversized = b"X" * (2 * 1024)
        with mock.patch.dict(os.environ, {"ZONATA_MAX_UPLOAD_BYTES": "1024"}):
            st_up, _, body = _http(
                self.base_url,
                "POST",
                "/api/records/documents",
                {
                    "company_id": ctx["company_id"],
                    "folder_id": ops["id"],
                    "record_type": "file",
                    "title": "Too Big File",
                    "filename": "big.bin",
                    "content_base64": base64.b64encode(oversized).decode("ascii"),
                },
                headers=ctx["headers"],
            )
        self.assertEqual(st_up, 413, body)
        self.assertEqual(body.get("code"), "FILE_TOO_LARGE")

    # ------------------------------------------------------------------ B7-B8
    def test_B7_concurrent_double_create_company_enforced_in_db(self):
        from core.auth import TenantManager, UserManager, UserRole, SessionManager

        tenant = TenantManager.create_tenant(name="Concurrent Test Tenant", plan="ENTERPRISE")
        tid = tenant["tenant_id"]
        user = UserManager.create_user_with_credentials(
            tenant_id=tid,
            email=f"race_{uuid.uuid4().hex[:6]}@example.com",
            name="Racer",
            password="Password123!",
            role=UserRole.OWNER,
            company_id=f"comp_{tid}",
            email_verified=1,
        )
        sess = SessionManager.create_session(
            {
                "user_id": user["user_id"],
                "tenant_id": tid,
                "company_id": f"comp_{tid}",
                "email": user["email"],
                "name": "Racer",
                "role": UserRole.OWNER,
                "principal_type": "HUMAN",
                "permissions": ["*"],
            },
            auth_method="password",
        )
        hdrs = {"Authorization": f"Bearer {sess['access_token']}"}
        barrier = threading.Barrier(2)

        def _create(idx: int):
            barrier.wait(timeout=5)
            return _http(
                self.base_url,
                "POST",
                "/api/v1/companies",
                {"name": f"Race Co {idx}", "type": "NEW", "country": "IN"},
                headers=hdrs,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            r1, r2 = list(pool.map(_create, [1, 2]))

        statuses = sorted([r1[0], r2[0]])
        self.assertEqual(statuses, [201, 409], f"Expected [201, 409], got {r1}, {r2}")
        conflict_body = r1[2] if r1[0] == 409 else r2[2]
        self.assertEqual(conflict_body.get("code"), "ONE_COMPANY_PER_LOGIN")

        with db.get_connection() as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM companies WHERE tenant_id = ? AND status <> 'DELETED'",
                (tid,),
            ).fetchone()[0]
        self.assertEqual(cnt, 1)

    def test_B8_gmail_normalization_and_google_oauth_status(self):
        tag = uuid.uuid4().hex[:6]
        primary_email = f"a.b{tag}+x@gmail.com"
        alias_email = f"ab{tag}+y@googlemail.com"
        dot_only = f"ab{tag}@gmail.com"

        st1, _, b1 = _http(
            self.base_url,
            "POST",
            "/api/auth/register",
            {"email": primary_email, "password": "Password123!", "name": "Gmail Owner"},
        )
        self.assertIn(st1, (200, 201), b1)

        # Duplicate via alias (stripping dots + '+' and googlemail->gmail) blocked with 409
        st2, _, b2 = _http(
            self.base_url,
            "POST",
            "/api/auth/register",
            {"email": alias_email, "password": "Password123!", "name": "Dup Gmail"},
        )
        self.assertEqual(st2, 409, b2)

        # Login with dotless googlemail alias resolves to same user & tenant
        st_login, _, b_login = _http(
            self.base_url,
            "POST",
            "/api/auth/login",
            {"email": f"ab{tag}+other@gmail.com", "password": "Password123!"},
        )
        self.assertEqual(st_login, 200, b_login)
        t1 = (b1.get("user") or {}).get("tenant_id")
        t_login = (b_login.get("user") or {}).get("tenant_id")
        self.assertTrue(t1, b1)
        self.assertEqual(t_login, t1, b_login)

        # Google OAuth unset -> honest NOT_CONFIGURED
        st_cfg, _, cfg = _http(self.base_url, "GET", "/api/auth/oauth/google/config")
        self.assertEqual(st_cfg, 200, cfg)
        self.assertFalse(cfg.get("configured"))
        self.assertEqual(cfg.get("status"), "NOT_CONFIGURED")

    def test_B14_registration_duplicate_is_generic_timed_and_rate_limited(self):
        import time

        headers = {"X-Forwarded-For": "198.51.100.77"}
        email = f"enumeration_{uuid.uuid4().hex[:6]}@example.com"
        payload = {"email": email, "password": "Password123!", "name": "Enum Owner"}

        started = time.monotonic()
        st_new, _, body_new = _http(self.base_url, "POST", "/api/auth/register", payload, headers=headers)
        elapsed_new = time.monotonic() - started
        self.assertIn(st_new, (200, 201), body_new)

        started = time.monotonic()
        st_dup, _, body_dup = _http(self.base_url, "POST", "/api/auth/register", payload, headers=headers)
        elapsed_dup = time.monotonic() - started
        self.assertEqual(st_dup, 409, body_dup)
        self.assertNotIn("EMAIL_ALREADY_REGISTERED", str(body_dup))
        self.assertNotIn("already exists", str(body_dup).lower())
        self.assertGreaterEqual(elapsed_new, 0.9, f"new signup returned in {elapsed_new:.3f}s")
        self.assertGreaterEqual(elapsed_dup, 0.9, f"duplicate signup returned in {elapsed_dup:.3f}s")

        from core.auth import normalize_email
        rate_key = f"account:reg:{normalize_email(email)}"
        now = time.time()
        with db.get_connection() as conn:
            for _ in range(3):
                conn.execute(
                    "INSERT INTO auth_rate_limits (rate_key, attempt_timestamp) VALUES (?, ?)",
                    (rate_key, now),
                )
            conn.commit()
        st_limited, _, body_limited = _http(self.base_url, "POST", "/api/auth/register", payload, headers=headers)
        self.assertEqual(st_limited, 429, body_limited)

    def test_B15_legacy_gmail_user_blocks_dotted_variant_registration(self):
        from core.auth import TenantManager, UserManager, UserRole

        tag = uuid.uuid4().hex[:6]
        tenant = TenantManager.create_tenant(name=f"Legacy Gmail {tag}", plan="ENTERPRISE")
        legacy_email = f"legacy.user.{tag}@gmail.com"
        user = UserManager.create_user(
            tenant_id=tenant["tenant_id"],
            email=legacy_email,
            name="Legacy Gmail",
            role=UserRole.OWNER,
        )
        with db.get_connection() as conn:
            conn.execute("DELETE FROM user_normalized_emails WHERE user_id = ?", (user["user_id"],))
            conn.commit()

        dotted_variant = f"legacyuser{tag}@googlemail.com"
        headers = {"X-Forwarded-For": "198.51.100.78"}
        st, _, body = _http(
            self.base_url,
            "POST",
            "/api/auth/register",
            {"email": dotted_variant, "password": "Password123!", "name": "Dotted Variant"},
            headers=headers,
        )
        self.assertEqual(st, 409, body)
        self.assertNotIn("EMAIL_ALREADY_REGISTERED", str(body))
        self.assertNotIn("already exists", str(body).lower())
        with db.get_connection() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM users WHERE tenant_id = ? AND status = 'ACTIVE'",
                    (tenant["tenant_id"],),
                ).fetchone()[0],
                1,
            )

    def test_B16_auto_file_failure_is_logged_and_queued_for_retry(self):
        from core.enterprise_records import EnterpriseRecordsEngine
        from core.evidence_ledger import EvidenceLedger
        import core.records_workspace as rw

        tag = uuid.uuid4().hex[:6]
        tenant_id = f"tnt_auto_{tag}"
        company_id = f"comp_auto_{tag}"
        title = f"Auto-file failure canary {tag}"
        ledger = EvidenceLedger()
        before = ledger.verify_full_chain_integrity()
        self.assertTrue(before.get("valid"), before)

        with mock.patch.object(
            rw.RecordFolderService,
            "auto_file_system_record",
            side_effect=RuntimeError("forced auto-file failure"),
        ):
            with self.assertLogs("zonata.records.workspace", level="ERROR") as captured:
                engine = EnterpriseRecordsEngine(tenant_id)
                record = engine.create_record({
                    "company_id": company_id,
                    "department": "Executive",
                    "record_type": "DECISION",
                    "title": title,
                    "actor_type": "AI_AGENT",
                })

        self.assertTrue(record)
        self.assertTrue(engine.get_record(record["record_id"]))
        self.assertIn("forced auto-file failure", "\n".join(captured.output))
        after = ledger.verify_full_chain_integrity()
        self.assertTrue(after.get("valid"), after)

        with db_tenant_scope(tenant_id, company_id):
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT status, title, last_error, payload_json FROM auto_file_retry_queue "
                    "WHERE tenant_id = ? AND title = ?",
                    (tenant_id, title),
                ).fetchone()
        self.assertIsNotNone(row, "auto-file failure was not queued for retry")
        row = dict(row)
        self.assertEqual(row["status"], "PENDING")
        self.assertEqual(row["title"], title)
        self.assertIn("forced auto-file failure", row["last_error"])
        self.assertIn("record_id", row["payload_json"])

    def test_B17_database_url_selects_postgresql(self):
        configured = os.environ.get("DATABASE_URL", "").startswith(("postgresql://", "postgres://"))
        self.assertEqual(db.is_postgresql(), configured)

    # ------------------------------------------------------------------ B9-B11
    def test_B9_B10_B11_editable_company_cockpit_autonomy_secrets_history_ceo_event(self):
        ctx = self._clean_tenant_create_company("b9", "Hospitality Prime")
        cid, tid, hdrs = ctx["company_id"], ctx["tenant_id"], ctx["headers"]

        expiring_date = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()
        raw_secret = "ig_super_secret_token_987654321"
        raw_tax = "27AABCU9603R1ZM"

        # First: co_worker_posts refused at default low autonomy (A0) -> B10
        st_bad_social, _, bad_social = _http(
            self.base_url,
            "PATCH",
            f"/api/v1/companies/{cid}",
            {
                "social_accounts": [
                    {
                        "platform": "instagram",
                        "handle": "@primehotel",
                        "url": "https://instagram.com/primehotel",
                        "access_mode": "co_worker_posts",
                        "credential_token": raw_secret,
                    }
                ]
            },
            headers=hdrs,
        )
        self.assertEqual(st_bad_social, 403, bad_social)
        self.assertEqual(bad_social.get("code"), "AUTONOMY_REQUIRED")

        # Update with valid read_only social, legal (masked tax id), licence expiring in 10d, locations, websites, brand assets, tools
        st_ok, _, updated = _http(
            self.base_url,
            "PATCH",
            f"/api/v1/companies/{cid}",
            {
                "legal": {
                    "legal_name": "Hospitality Prime Pvt Ltd",
                    "registration_number": "U55101MH2024PTC123456",
                    "tax_ids": [{"label": "GSTIN", "value": raw_tax}],
                    "incorporation_date": "2024-01-15",
                    "incorporation_country": "IN",
                },
                "licences": [
                    {
                        "licence_type": "FSSAI Food Licence",
                        "number": "11524001000123",
                        "issuer": "FSSAI India",
                        "issue_date": "2025-01-01",
                        "expiry_date": expiring_date,
                        "file": {
                            "filename": "fssai_cert.pdf",
                            "mime": "application/pdf",
                            "content_base64": base64.b64encode(b"%PDF-1.4 fssai licence").decode("ascii"),
                        },
                    }
                ],
                "locations": [
                    {"label": "HQ", "address": "12 Marine Drive, Mumbai", "location_type": "HEAD_OFFICE", "contact": "+91-22-0000"}
                ],
                "websites": [
                    {"url": f"{self.base_url}/api/health", "purpose": "main_site"}
                ],
                "social_accounts": [
                    {
                        "platform": "instagram",
                        "handle": "@primehotel",
                        "url": "https://instagram.com/primehotel",
                        "access_mode": "read_only",
                        "credential_token": raw_secret,
                    }
                ],
                "brand_assets": [
                    {
                        "asset_kind": "colour",
                        "label": "Primary Gold",
                        "value_text": "#C89D54",
                    },
                    {
                        "asset_kind": "logo",
                        "label": "Primary Logo",
                        "file": {
                            "filename": "logo.png",
                            "mime": "image/png",
                            "content_base64": base64.b64encode(b"\x89PNG\r\n\x1a\nfakelogo").decode("ascii"),
                        },
                    },
                ],
                "tools": [
                    {"name": "CloudBeds PMS", "purpose": "Property Management", "owner": "Ops Lead", "link": "https://cloudbeds.example.com"}
                ],
            },
            headers=hdrs,
        )
        self.assertEqual(st_ok, 200, updated)
        comp = updated.get("company") or updated

        # Tax ID masked & secret never stored in company payload -> B10
        serialized_text = str(comp)
        self.assertNotIn(raw_tax, serialized_text)
        self.assertNotIn(raw_secret, serialized_text)
        self.assertTrue(comp["legal"]["tax_ids"][0]["masked"].endswith("R1ZM"))
        self.assertTrue(comp["social_accounts"][0]["secret_ref"])

        # Licence doc saved into Records -> Legal and licences -> B9
        lic = comp["licences"][0]
        self.assertTrue(lic["record_document_id"])
        self.assertEqual(sorted(lic["reminders_days"]), [7, 14, 30])
        st_doc, _, rec_doc = _http(
            self.base_url, "GET", f"/api/records/documents/{lic['record_document_id']}", headers=hdrs
        )
        self.assertEqual(st_doc, 200, rec_doc)

        # Website reachability check ran cleanly
        self.assertEqual(comp["websites"][0]["reachability_status"], "REACHABLE")

        # Owner cockpit surfaces expiring licence -> B9
        from core.cockpit.service import OwnerCockpit
        with db_tenant_scope(tid, cid):
            snap = OwnerCockpit(tid, cid).build_snapshot()
        self.assertTrue(
            any(r.get("type") == "EXPIRING_LICENCE" for r in snap.get("risks", [])),
            f"Expected EXPIRING_LICENCE risk in cockpit snapshot: {snap}",
        )

        # Audit history + AI CEO event emitted -> B11
        st_hist, _, hist = _http(self.base_url, "GET", f"/api/v1/companies/{cid}/history", headers=hdrs)
        self.assertEqual(st_hist, 200, hist)
        self.assertGreaterEqual(len(hist.get("history", [])), 1)
        self.assertNotIn(raw_secret, str(hist))
        self.assertNotIn(raw_tax, str(hist))

        st_ev, _, evs = _http(self.base_url, "GET", f"/api/v1/companies/{cid}/ceo-events", headers=hdrs)
        self.assertEqual(st_ev, 200, evs)
        self.assertGreaterEqual(len(evs.get("events", [])), 1)

        # Raise autonomy -> co_worker_posts now allowed -> B10
        from core.autonomy_ladder import AutonomyLadder
        AutonomyLadder()._persist_state(tid, "company_coworker", "A3", {"reason": "owner elevated"})
        st_posts, _, posts_res = _http(
            self.base_url,
            "PATCH",
            f"/api/v1/companies/{cid}",
            {
                "social_accounts": [
                    {
                        "platform": "instagram",
                        "handle": "@primehotel",
                        "url": "https://instagram.com/primehotel",
                        "access_mode": "co_worker_posts",
                    }
                ]
            },
            headers=hdrs,
        )
        self.assertEqual(st_posts, 200, posts_res)
        p_comp = posts_res.get("company") or posts_res
        self.assertEqual(p_comp["social_accounts"][0]["access_mode"], "co_worker_posts")

        # Verify agent auto-filing works for Operations, Reports, SOP library, Strategy and board, Evidence, Exports
        from core.enterprise_records import EnterpriseRecordsEngine
        EnterpriseRecordsEngine(tid).create_record({
            "company_id": cid,
            "department": "Executive",
            "record_type": "DECISION",
            "title": "Board Q1 Strategy Decision",
            "actor_type": "AI_AGENT",
        })
        from core.enterprise_reports import EnterpriseReportsEngine
        EnterpriseReportsEngine(tid).generate_report({
            "company_id": cid,
            "title": "Weekly Occupancy BI Report",
        })
        st_search, _, docs_all = _http(
            self.base_url, "GET", f"/api/records/documents?company_id={cid}", headers=hdrs
        )
        self.assertEqual(st_search, 200, docs_all)
        titles = {d["title"] for d in docs_all["documents"]}
        self.assertIn("Board Q1 Strategy Decision", titles)
        self.assertIn("Weekly Occupancy BI Report", titles)

    def test_filename_control_chars_do_not_inject_response_headers(self):
        ctx = self._clean_tenant_create_company("hdr", "Header Test Co")
        cid, hdrs = ctx["company_id"], ctx["headers"]
        st, _, tree = _http(
            self.base_url, "GET", f"/api/records/folders?company_id={cid}", headers=hdrs
        )
        ops = next(f for f in tree["folders"] if f["name"] == "Operations")
        evil_filename = 'evil"\r\nX-Injected: yes.txt'
        st_up, _, body = _http(
            self.base_url,
            "POST",
            "/api/records/documents",
            {
                "company_id": cid,
                "folder_id": ops["id"],
                "record_type": "document",
                "title": "Header injection check",
                "filename": evil_filename,
                "mime": "text/plain",
                "content_base64": base64.b64encode(b"hello").decode("ascii"),
            },
            headers=hdrs,
        )
        self.assertIn(st_up, (201, 400), body)
        if st_up == 201:
            doc_id = body["document"]["id"]
            st_dl, headers, _ = _http(
                self.base_url,
                "GET",
                f"/api/records/documents/{doc_id}/download",
                headers=hdrs,
            )
            self.assertEqual(st_dl, 200)
            self.assertNotIn("X-Injected", headers)
            disposition = headers.get("Content-Disposition", "")
            self.assertNotIn("\r", disposition)
            self.assertNotIn("\n", disposition)

    def test_ssrf_blocks_non_global_metadata_addresses(self):
        from core.company_setup.profile import _validate_public_target

        with mock.patch.dict(os.environ, {"APP_ENV": "production"}, clear=False):
            self.assertEqual(
                _validate_public_target("http://100.100.100.200/latest/meta-data/"),
                "BLOCKED_PRIVATE_HOST",
            )
            self.assertEqual(
                _validate_public_target("http://127.0.0.1/latest/meta-data/"),
                "BLOCKED_PRIVATE_HOST",
            )

    def test_prompt02_endpoints_bind_rls_tenant_context(self):
        from core import db as db_module
        from core.company_setup.api import company_setup_api
        from core.records_workspace import handle_records_workspace_http

        captured = {}

        class FakeCompanyService:
            def __init__(self, *args, **kwargs):
                pass

            def list_companies(self, *args, **kwargs):
                captured["company_tenant"] = db_module._current_tenant_id.get()
                return {"companies": []}

        with mock.patch("core.company_setup.api.CompanySetupService", FakeCompanyService):
            st, _ = company_setup_api.handle(
                "GET",
                "/api/v1/companies",
                {},
                {},
                {"tenant_id": "tnt_rls", "company_id": "comp_rls", "user_id": "usr_rls", "role": "OWNER"},
            )
        self.assertEqual(st, 200)
        self.assertEqual(captured.get("company_tenant"), "tnt_rls")

        class FakeRecordsService:
            def __init__(self, *args, **kwargs):
                pass

            def list_folders(self, company_id):
                captured["records_tenant"] = db_module._current_tenant_id.get()
                return {"folders": []}

        with mock.patch("core.records_workspace.RecordFolderService", FakeRecordsService):
            st, _, _ = handle_records_workspace_http(
                "GET",
                "/api/records/folders",
                {},
                {},
                {"tenant_id": "tnt_rls", "company_id": "comp_rls", "user_id": "usr_rls", "role": "OWNER"},
                "tnt_rls",
                "comp_rls",
            )
        self.assertEqual(st, 200)
        self.assertEqual(captured.get("records_tenant"), "tnt_rls")

    def test_security_hardening_invariants(self):
        from core.company_setup.profile import mask_sensitive
        from core.ports.antivirus import resolve_antivirus_provider

        self.assertEqual(mask_sensitive("12345"), "****")
        self.assertEqual(mask_sensitive("12345678").endswith("5678"), True)

        with mock.patch.dict(os.environ, {"APP_ENV": "staging", "ZONATA_TEST_MODE": "1"}, clear=False):
            os.environ.pop("CLAMAV_HOST", None)
            self.assertEqual(resolve_antivirus_provider().provider_name, "not_configured")

        with mock.patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "cid-only"}, clear=False):
            os.environ.pop("GOOGLE_CLIENT_SECRET", None)
            st, _, cfg = _http(self.base_url, "GET", "/api/auth/oauth/google/config")
            self.assertEqual(st, 200, cfg)
            self.assertEqual(cfg.get("status"), "NOT_CONFIGURED")

        # Observer role cannot mutate records
        from core.auth import TenantManager, UserManager, UserRole, SessionManager
        t = TenantManager.create_tenant(name="Obs Tenant", plan="ENTERPRISE")
        obs = UserManager.create_user_with_credentials(
            tenant_id=t["tenant_id"],
            email=f"obs_{uuid.uuid4().hex[:6]}@example.com",
            name="Observer",
            password="Password123!",
            role="OBSERVER",
            company_id="comp_obs",
            email_verified=1,
        )
        sess = SessionManager.create_session(
            {"user_id": obs["user_id"], "tenant_id": t["tenant_id"], "company_id": "comp_obs", "email": obs["email"], "role": "OBSERVER", "principal_type": "HUMAN", "permissions": ["read"]},
            auth_method="password",
        )
        st_obs, _, body_obs = _http(
            self.base_url, "POST", "/api/records/folders",
            {"company_id": "comp_obs", "name": "NoPerm"},
            headers={"Authorization": f"Bearer {sess['access_token']}"},
        )
        self.assertEqual(st_obs, 403, body_obs)


class PostgresWrapperErrorPropagationTests(unittest.TestCase):
    def test_execute_and_executemany_do_not_mask_sql_errors_with_fallback_retry(self):
        import types
        from core.db import PostgresConnectionWrapper

        fake_extras = types.ModuleType("psycopg2.extras")
        fake_extras.DictCursor = object()
        fake_psycopg2 = types.ModuleType("psycopg2")
        fake_psycopg2.extras = fake_extras

        class UniqueViolationError(Exception):
            pass

        class InFailedTransactionError(Exception):
            pass

        class FakeRawConn:
            def __init__(self):
                self.aborted = False
                self.exec_calls = 0

            def cursor(self, cursor_factory=None):
                conn = self

                class FakeCursor:
                    def execute(self, sql, params=None):
                        if "set_config" in sql:
                            return
                        conn.exec_calls += 1
                        if conn.aborted:
                            raise InFailedTransactionError(
                                "current transaction is aborted, commands ignored until end of transaction block"
                            )
                        conn.aborted = True
                        raise UniqueViolationError(
                            'duplicate key value violates unique constraint "tenant_company_locks_pkey"'
                        )

                    def executemany(self, sql, params_seq):
                        return self.execute(sql, params_seq)

                    def close(self):
                        pass

                return FakeCursor()

        with mock.patch.dict(sys.modules, {"psycopg2": fake_psycopg2, "psycopg2.extras": fake_extras}):
            raw_exec = FakeRawConn()
            wrapper_exec = PostgresConnectionWrapper(raw_exec)
            with self.assertRaises(UniqueViolationError):
                wrapper_exec.execute(
                    "INSERT INTO tenant_company_locks (tenant_id, company_id, created_at) VALUES (?, ?, ?)",
                    ("t1", "c1", 1.0),
                )
            self.assertEqual(raw_exec.exec_calls, 1)

            raw_many = FakeRawConn()
            wrapper_many = PostgresConnectionWrapper(raw_many)
            with self.assertRaises(UniqueViolationError):
                wrapper_many.executemany(
                    "INSERT INTO tenant_company_locks (tenant_id, company_id, created_at) VALUES (?, ?, ?)",
                    [("t1", "c1", 1.0)],
                )
            self.assertEqual(raw_many.exec_calls, 1)


class LegacyCreateUserNormalizedEmailTests(unittest.TestCase):
    def test_legacy_create_user_rejects_gmail_alias_and_creates_no_second_row(self):
        from core.auth import DuplicateNormalizedEmailError, TenantManager, UserManager, UserRole
        from core.db import tenant_scope as db_tenant_scope

        t1 = TenantManager.create_tenant(name=f"Alias One {uuid.uuid4().hex[:6]}", plan="ENTERPRISE")
        t2 = TenantManager.create_tenant(name=f"Alias Two {uuid.uuid4().hex[:6]}", plan="ENTERPRISE")
        try:
            u1 = UserManager.create_user(
                t1["tenant_id"], "Ab.Cd+x@gmail.com", "First Alias", UserRole.OWNER
            )
            self.assertEqual(u1["normalized_email"], "abcd@gmail.com")

            with self.assertRaises(DuplicateNormalizedEmailError):
                UserManager.create_user(
                    t2["tenant_id"], "abcd@gmail.com", "Second Alias", UserRole.OWNER
                )

            with db_tenant_scope(t2["tenant_id"]):
                with db.get_connection() as conn:
                    row_count = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE tenant_id = ?",
                        (t2["tenant_id"],),
                    ).fetchone()[0]
                    self.assertEqual(int(row_count), 0)
        finally:
            for tid in (t1["tenant_id"], t2["tenant_id"]):
                with db_tenant_scope(tid):
                    with db.get_connection() as conn:
                        conn.execute("DELETE FROM user_normalized_emails WHERE tenant_id = ?", (tid,))
                        conn.execute("DELETE FROM users WHERE tenant_id = ?", (tid,))
                        conn.commit()


class EmployeesAndOnboardRoutesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from api_server import RoboAssistantRequestHandler, ThreadedHTTPServer

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.server = ThreadedHTTPServer(("127.0.0.1", cls.port), RoboAssistantRequestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _clean_owner(self, prefix: str):
        from core.auth import SessionManager, TenantManager, UserManager, UserRole

        tenant = TenantManager.create_tenant(name=f"{prefix} Tenant {uuid.uuid4().hex[:6]}", plan="ENTERPRISE")
        tid = tenant["tenant_id"]
        email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
        user = UserManager.create_user_with_credentials(
            tenant_id=tid,
            email=email,
            name=prefix.title(),
            password="Password123!",
            role=UserRole.OWNER,
            company_id=f"comp_{tid}",
            email_verified=1,
        )
        sess = SessionManager.create_session(
            {
                "user_id": user["user_id"],
                "tenant_id": tid,
                "company_id": f"comp_{tid}",
                "email": email,
                "name": prefix.title(),
                "role": UserRole.OWNER,
                "principal_type": "HUMAN",
                "permissions": ["*"],
            },
            auth_method="password",
        )
        return {"tenant_id": tid, "user_id": user["user_id"], "headers": {"Authorization": f"Bearer {sess['access_token']}"}}

    def test_fix065_employees_existing_company_creates_system_folders(self):
        from core.db import tenant_scope as db_tenant_scope

        acct = self._clean_owner("fix065")
        tid, hdrs = acct["tenant_id"], acct["headers"]
        st_c, _, c_body = _http(
            self.base_url, "POST", "/api/v1/companies",
            {"name": "Fix065 Co", "type": "NEW", "country": "IN"}, headers=hdrs,
        )
        self.assertEqual(st_c, 201, c_body)
        cid = (c_body.get("company") or c_body)["id"]

        # Remove folders to simulate a company without initialized system folders
        with db_tenant_scope(tid):
            with db.get_connection() as conn:
                conn.execute("DELETE FROM record_folders WHERE tenant_id = ? AND company_id = ?", (tid, cid))
                conn.commit()

        st_emp, _, emp_body = _http(
            self.base_url, "POST", "/api/employees",
            {"role": "Ops Analyst", "department": "Operations"}, headers=hdrs,
        )
        self.assertEqual(st_emp, 200, emp_body)
        self.assertTrue(emp_body.get("success"), emp_body)

        st_f, _, folders_body = _http(
            self.base_url, "GET", f"/api/records/folders?company_id={cid}", headers=hdrs,
        )
        self.assertEqual(st_f, 200, folders_body)
        names = [f["name"] for f in folders_body.get("folders", [])]
        for expected in EXPECTED_SYSTEM_FOLDERS:
            self.assertIn(expected, names, f"System folder missing after POST /api/employees: {names}")

    def test_fix066_onboard_rejects_second_company_and_enforces_concurrent_lock(self):
        # 1. Login with no company can onboard, then 2nd /api/onboard returns 409 ONE_COMPANY_PER_LOGIN
        acct = self._clean_owner("onb1")
        st1, _, b1 = _http(
            self.base_url, "POST", "/api/onboard",
            {"name": "First Onboarded Co", "industry": "Hospitality"}, headers=acct["headers"],
        )
        self.assertEqual(st1, 200, b1)
        self.assertTrue(b1.get("company_id"), b1)

        st2, _, b2 = _http(
            self.base_url, "POST", "/api/onboard",
            {"name": "Second Onboarded Co", "industry": "Retail"}, headers=acct["headers"],
        )
        self.assertEqual(st2, 409, b2)
        self.assertEqual(b2.get("code"), "ONE_COMPANY_PER_LOGIN", b2)

        # 2. Login created via /api/auth/register (already owns primary company) cannot /api/onboard a 2nd
        em = f"reg_onb_{uuid.uuid4().hex[:8]}@example.com"
        st_r, _, r_body = _http(
            self.base_url, "POST", "/api/auth/register",
            {"email": em, "password": "Password123!", "name": "Reg Onb", "tenant_name": "Reg Co"},
            headers={"X-Forwarded-For": "198.51.100.88"},
        )
        self.assertEqual(st_r, 201, r_body)
        reg_hdrs = {"Authorization": f"Bearer {r_body['token']}"}
        st_dup, _, b_dup = _http(
            self.base_url, "POST", "/api/onboard",
            {"name": "Duplicate Via Onboard", "industry": "Tech"}, headers=reg_hdrs,
        )
        self.assertEqual(st_dup, 409, b_dup)
        self.assertEqual(b_dup.get("code"), "ONE_COMPANY_PER_LOGIN", b_dup)

        # 3. Race of two parallel /api/onboard calls for a company-less login -> exactly one 200, one 409
        racer = self._clean_owner("onbrace")
        barrier = threading.Barrier(2)

        def _call(idx: int):
            barrier.wait(timeout=5)
            return _http(
                self.base_url, "POST", "/api/onboard",
                {"name": f"Race Onboard {idx}", "industry": "Logistics"}, headers=racer["headers"],
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            res1, res2 = list(pool.map(_call, [1, 2]))
        statuses = sorted([res1[0], res2[0]])
        self.assertEqual(statuses, [200, 409], f"Expected [200, 409], got {res1}, {res2}")
        conflict = res1[2] if res1[0] == 409 else res2[2]
        self.assertEqual(conflict.get("code"), "ONE_COMPANY_PER_LOGIN", conflict)
        with db.get_connection() as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM companies WHERE tenant_id = ? AND status <> 'DELETED'",
                (racer["tenant_id"],),
            ).fetchone()[0]
        self.assertEqual(int(cnt), 1)

    def test_fix066_employees_requires_company_and_succeeds_after_onboard(self):
        acct = self._clean_owner("emp_req")
        st_no, _, b_no = _http(
            self.base_url, "POST", "/api/employees",
            {"role": "Ops Agent", "department": "Operations"}, headers=acct["headers"],
        )
        self.assertEqual(st_no, 409, b_no)
        self.assertEqual(b_no.get("code"), "COMPANY_REQUIRED", b_no)
        self.assertIn("onboard", str(b_no.get("error", "")).lower())

        with db.get_connection() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM companies WHERE tenant_id = ?", (acct["tenant_id"],)).fetchone()[0]
        self.assertEqual(int(cnt), 0)

        st_onb, _, b_onb = _http(
            self.base_url, "POST", "/api/onboard",
            {"name": "Proper Onboarded Co", "industry": "Hospitality"}, headers=acct["headers"],
        )
        self.assertEqual(st_onb, 200, b_onb)

        st_ok, _, b_ok = _http(
            self.base_url, "POST", "/api/employees",
            {"role": "Ops Agent", "department": "Operations"}, headers=acct["headers"],
        )
        self.assertEqual(st_ok, 200, b_ok)
        self.assertTrue(b_ok.get("success"), b_ok)

    def test_fix067_wizard_continues_existing_and_people_shows_409_error(self):
        import shutil
        import subprocess
        from core.readiness.gap_register import collect_gap_rows

        if not shutil.which("node"):
            self.fail("Node.js required to verify web/company_workspace.js and web/people_workspace.js")

        # 1) Registered owner (already owns 1 primary company via /api/auth/register)
        reg_email = f"fix02c_reg_{uuid.uuid4().hex[:8]}@example.com"
        st_reg, _, b_reg = _http(
            self.base_url,
            "POST",
            "/api/auth/register",
            {
                "name": "Fix02c Owner",
                "email": reg_email,
                "password": "Password123!",
                "tenant_name": "Fix02c Org",
            },
        )
        self.assertEqual(st_reg, 201, b_reg)
        reg_token = b_reg["token"]
        reg_cid = b_reg["user"]["company_id"]

        # 2) Company-less owner for testing People POST /api/employees 409 COMPANY_REQUIRED
        noco = self._clean_owner("fix02c_noco")
        noco_token = noco["headers"]["Authorization"].split(" ", 1)[1]

        js_code = r"""
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

(async () => {
  const baseUrl = process.env.FIX02C_BASE_URL;
  const regToken = process.env.FIX02C_REG_TOKEN;
  const regCid = process.env.FIX02C_REG_CID;
  const nocoToken = process.env.FIX02C_NOCO_TOKEN;

  const dom = new JSDOM(
    '<!doctype html><html><body>' +
    '<div id="toastContainer"></div>' +
    '<div id="view-company"></div>' +
    '<div id="view-people"></div>' +
    '<div id="modalRoot"></div>' +
    '</body></html>',
    { url: baseUrl + '/', runScripts: 'outside-only' }
  );
  const w = dom.window;
  let activeToken = regToken;
  const toasts = [];
  const navs = [];
  let modalClosed = false;

  w.showToast = (msg, type) => { toasts.push({ msg: String(msg), type }); };
  w.navigateTo = (route) => { navs.push(route); };
  w.scrollTo = () => {};
  w.openModal = (title, body) => {
    modalClosed = false;
    w.document.getElementById('modalRoot').innerHTML = '<h3>' + title + '</h3>' + body;
  };
  w.closeModal = () => {
    modalClosed = true;
    w.document.getElementById('modalRoot').innerHTML = '';
  };

  let forceEmptyCompaniesOnce = false;
  let forceNonOkStatus = null;
  w.fetch = async (url, init = {}) => {
    const u = String(url);
    if (forceEmptyCompaniesOnce && u === '/api/v1/companies') {
      forceEmptyCompaniesOnce = false;
      return new global.Response(JSON.stringify({ companies: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (forceNonOkStatus !== null && u === '/api/employees') {
      const s = forceNonOkStatus;
      forceNonOkStatus = null;
      return new global.Response(JSON.stringify({ error: 'Database offline for maintenance' }), {
        status: s,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    const target = u.startsWith('http') ? u : baseUrl + u;
    const headers = Object.assign({}, init.headers || {}, {
      Authorization: 'Bearer ' + activeToken,
    });
    return global.fetch(target, Object.assign({}, init, { headers }));
  };

  // Load real scripts into JSDOM context
  w.state = { companies: [{ id: regCid, name: 'Fix02c Org', industry: 'General Business', status: 'ACTIVE' }] };
  w.getCanonicalCompanies = () => w.state.companies;
  w.syncWithBackend = async () => {
    const r = await w.fetch('/api/v1/companies');
    if (r.ok) {
      const j = await r.json();
      w.state.companies = j.companies || [];
    }
  };

  w.eval(fs.readFileSync(path.join(process.cwd(), 'web', 'company_workspace.js'), 'utf8'));
  w.eval(fs.readFileSync(path.join(process.cwd(), 'web', 'people_workspace.js'), 'utf8'));

  // --- Test A0: Missing legalName shows visible banner even after jumping back to stage 1 ---
  w.CompanyWorkspace.startNewOnboarding('existing');
  w.CompanyWorkspace.render('/company/new');
  w.CompanyWorkspace.chooseMode('existing');
  w.CompanyWorkspace.updateField('legalName', '');
  await w.CompanyWorkspace.activateCompany();
  const emptyErrEl = w.document.getElementById('onboardingErrorBanner');
  assert(
    emptyErrEl && emptyErrEl.style.display !== 'none' && /Legal company name is required/i.test(emptyErrEl.textContent),
    'Expected visible error banner for empty legalName; got=' + (emptyErrEl ? emptyErrEl.textContent : 'null')
  );

  // --- Test A1: Onboarding wizard continues/updates registered company via PATCH /api/v1/companies/{id} even if local cache empty ---
  navs.length = 0;
  toasts.length = 0;
  w.state.companies = [];
  w.CompanyWorkspace.startNewOnboarding('existing');
  w.CompanyWorkspace.render('/company/new');
  w.CompanyWorkspace.chooseMode('existing');
  w.CompanyWorkspace.updateField('legalName', 'Fix02c Updated Corp');
  await w.CompanyWorkspace.activateCompany();

  assert(
    navs.some(r => r === '/company/' + regCid + '/overview'),
    'Expected onboarding wizard to continue/update registered company; navs=' + JSON.stringify(navs) + ' toasts=' + JSON.stringify(toasts)
  );

  // --- Test A2: When POST /api/onboard returns real 409, wizard must show explicit 409 error and Continue button (never silent) ---
  navs.length = 0;
  toasts.length = 0;
  w.state.companies = [];
  forceEmptyCompaniesOnce = true;
  w.CompanyWorkspace.startNewOnboarding('new');
  w.CompanyWorkspace.render('/company/new');
  w.CompanyWorkspace.chooseMode('new');
  w.CompanyWorkspace.updateField('legalName', 'Second Company Should Conflict');
  await w.CompanyWorkspace.activateCompany();

  const errEl = w.document.getElementById('onboardingErrorBanner');
  const errText = errEl ? errEl.textContent.trim() : '';
  const has409Toast = toasts.some(t => t.type === 'error' && /409|already owns a company|one login/i.test(t.msg));
  assert(
    errEl && errEl.style.display !== 'none' && /409|already owns a company|one login/i.test(errText) && has409Toast,
    'Expected visible 409 message in wizard banner and toast; banner="' + errText + '" toasts=' + JSON.stringify(toasts)
  );
  const contBtn = errEl.querySelector('button');
  assert(contBtn, 'Expected Continue / Edit Existing Company button in 409 banner');
  contBtn.click();
  assert(
    navs.some(r => r === '/company/' + regCid + '/overview'),
    'Clicking Continue button on 409 banner must navigate to existing company overview; navs=' + JSON.stringify(navs)
  );

  // --- Test B1: people_workspace.js Add Employee shows error when real HTTP returns 409 COMPANY_REQUIRED ---
  activeToken = nocoToken;
  toasts.length = 0;
  w.PeopleWorkspace.openAddEmployeeModal();
  w.document.getElementById('newEmpRole').value = 'Ops Analyst';
  w.document.getElementById('newEmpDept').value = 'Operations';
  w.document.getElementById('newEmpBudget').value = '100';
  await w.PeopleWorkspace.submitAddEmployee({ preventDefault() {} });

  const empErr = w.document.getElementById('addEmployeeError');
  const empErrTxt = empErr ? empErr.textContent.trim() : '';
  const hasEmpToast = toasts.some(t => t.type === 'error' && /company|onboard|409/i.test(t.msg));
  assert.strictEqual(modalClosed, false, 'Modal must stay open on 409 error');
  assert(
    empErr && empErr.style.display !== 'none' && /company|onboard/i.test(empErrTxt),
    'Expected inline error banner in Add Employee modal on 409; got="' + empErrTxt + '"'
  );
  assert(hasEmpToast, 'Expected error toast on 409 Add Employee failure; got=' + JSON.stringify(toasts));

  // --- Test B2: people_workspace.js Add Employee shows error on non-OK HTTP 500 ---
  toasts.length = 0;
  forceNonOkStatus = 500;
  await w.PeopleWorkspace.submitAddEmployee({ preventDefault() {} });
  const empErr500 = w.document.getElementById('addEmployeeError');
  const empErr500Txt = empErr500 ? empErr500.textContent.trim() : '';
  assert(
    empErr500 && empErr500.style.display !== 'none' && /Database offline for maintenance/i.test(empErr500Txt),
    'Expected inline error banner on HTTP 500; got="' + empErr500Txt + '"'
  );
  assert(toasts.some(t => t.type === 'error' && /Database offline for maintenance/i.test(t.msg)));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        env = dict(
            os.environ,
            FIX02C_BASE_URL=self.base_url,
            FIX02C_REG_TOKEN=reg_token,
            FIX02C_REG_CID=reg_cid,
            FIX02C_NOCO_TOKEN=noco_token,
        )
        proc = subprocess.run(
            ["node", "-e", js_code],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, f"JSDOM check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")

        # 3) Verify real backend company name was updated by the onboarding wizard
        st_comp, _, b_comp = _http(self.base_url, "GET", "/api/v1/companies", headers={"Authorization": f"Bearer {reg_token}"})
        self.assertEqual(st_comp, 200, b_comp)
        names = [c.get("name") for c in (b_comp.get("companies") or [])]
        self.assertIn("Fix02c Updated Corp", names, b_comp)

        # 4) Verify Gap Register row 203 reflects fix-065/fix-066 accurately (no false claim about /api/onboard or /api/employees)
        gap_rows = {r.item: r for r in collect_gap_rows(str(REPO_ROOT))}
        row203 = gap_rows.get("security_posture:register_company_route_scope_and_one_company_lock")
        self.assertIsNotNone(row203)
        self.assertNotIn("Route /api/onboard and /api/employees", row203.clearing_action)
        self.assertIn("fix-066", row203.blocking_reason)


if __name__ == "__main__":
    unittest.main()
