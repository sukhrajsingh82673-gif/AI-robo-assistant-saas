"""
ZONATA Governed Browser Automation Engine (OpenCode Step 3E)
Coordinates:
- BrowserPort (Playwright lead + Sandbox fallback)
- Origin-Bound Credential Vault (Rule 24 late-binding injection)
- Challenge Detection & Human Handoff (Rule 25 zero solver invariant)
- Untrusted Page Content Delimiters (Rule 26)
- Download Scanning & Malware Defense (Rule 32)
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Dict, List, Optional, Tuple, Any

from core.db import db
from core.ports.base import PortStatus
from core.ports.browser import browser_port, BrowserExecutionResult, BrowserPageSnapshot
from core.vault import OriginBoundSecretVault, CredentialInjector, OriginValidator, OriginMismatchError
from core.evidence_service import evidence_service
from .types import ChallengeType, ChallengeDetectionResult, BrowserDownloadResult
from .challenge_detector import ChallengeDetector
from .downloads import BrowserDownloadPipeline

logger = logging.getLogger("zonata.browser.engine")


class GovernedBrowserEngine:
    """
    Autonomous browser hand governed by strict safety, anti-evasion, and zero-leakage rules.
    """

    def __init__(
        self,
        vault: Optional[OriginBoundSecretVault] = None,
        injector: Optional[CredentialInjector] = None,
        download_pipeline: Optional[BrowserDownloadPipeline] = None,
        port: Optional[Any] = None,
    ):
        self.vault = vault or OriginBoundSecretVault()
        self.injector = injector or CredentialInjector(vault=self.vault)
        self.download_pipeline = download_pipeline or BrowserDownloadPipeline()
        self.port = port or browser_port
        self._urls_by_scope: Dict[Tuple[str, str], str] = {}
        self._snapshots_by_scope: Dict[Tuple[str, str], BrowserPageSnapshot] = {}

    def get_current_url(self, tenant_id: str, company_id: str) -> str:
        return self._urls_by_scope.get((tenant_id or "", company_id or ""), "about:blank")

    @property
    def current_url(self) -> str:
        # Never expose a tenant's URL via unscoped property.
        return "about:blank"

    def _check_killswitch(self, tenant_id: str, company_id: str) -> Optional[BrowserExecutionResult]:
        try:
            from core.killswitch_matrix import KillSwitchMatrix
            ks = KillSwitchMatrix(tenant_id=tenant_id)
            if (
                ks.is_activated("GLOBAL", "*")
                or ks.is_activated("TENANT", tenant_id)
                or ks.is_activated("COMPANY", company_id)
            ):
                return BrowserExecutionResult(
                    status=PortStatus.FAILED,
                    provider=self.port.resolve_provider().name,
                    blocked_reason="KILL_SWITCH_ACTIVE",
                    error="Execution halted by active KillSwitchMatrix",
                )
        except Exception as exc:
            logger.error("KillSwitchMatrix check failed (failing closed): %s", exc)
            return BrowserExecutionResult(
                status=PortStatus.FAILED,
                provider="killswitch_guard",
                blocked_reason="KILL_SWITCH_CHECK_FAILED",
                error=f"KillSwitch check error: {exc}",
            )
        return None

    def navigate(
        self,
        url: str,
        tenant_id: str,
        company_id: str,
        task_id: Optional[str] = None,
    ) -> BrowserExecutionResult:
        """
        Navigates to URL and enforces:
        1. KillSwitchMatrix enforcement.
        2. Challenge detection (Cloudflare, reCAPTCHA, etc.) -> BLOCKED + human handoff.
        3. Untrusted content delimiting (Rule 26).
        4. Audit recording in Merkle evidence ledger.
        """
        if not str(tenant_id or "").strip() or not str(company_id or "").strip():
            return BrowserExecutionResult(
                status=PortStatus.FAILED,
                provider="scope_guard",
                blocked_reason="MISSING_TENANT_SCOPE",
                error="tenant_id and company_id are mandatory for browser navigation",
            )
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            return halted

        provider = self.port.resolve_provider()
        exec_res: BrowserExecutionResult = provider.navigate(url, tenant_id, company_id)

        scope = (tenant_id, company_id)
        if exec_res.status == PortStatus.OK and exec_res.page_snapshot:
            self._urls_by_scope[scope] = exec_res.page_snapshot.url or url
            self._snapshots_by_scope[scope] = exec_res.page_snapshot

        if not exec_res.page_snapshot:
            return exec_res

        # 1. Challenge Check (Rule 25)
        raw_html = exec_res.page_snapshot.raw_content
        challenge: ChallengeDetectionResult = ChallengeDetector.detect(raw_html, current_url=url)

        if challenge.has_challenge:
            exec_res.challenge_detected = True
            exec_res.blocked_reason = "VERIFICATION_CHALLENGE"

            # Create item in human inbox for human handoff (Rule 25)
            self._create_challenge_handoff_item(
                tenant_id=tenant_id,
                company_id=company_id,
                url=url,
                challenge_type=challenge.challenge_type.value,
                task_id=task_id,
            )

            # Record event in evidence ledger with masked widget pointer
            evidence_service.record_event(
                tenant_id=tenant_id,
                company_id=company_id,
                event_type="BROWSER_CHALLENGE_BLOCKED_HUMAN_HANDOFF",
                payload={
                    "url": url,
                    "challenge_type": challenge.challenge_type.value,
                    "signatures": challenge.signatures_detected,
                    "status": "BLOCKED",
                    "reason": "VERIFICATION_CHALLENGE",
                    "solver_invoked": False,  # Strict Rule 25 invariant
                    "masked_widget_bounds": challenge.masked_widget_bounds,
                },
            )

        return exec_res

    def fill_credential(
        self,
        selector: str,
        placeholder_or_value: str,
        tenant_id: str,
        company_id: str,
        actor_id: str = "agent_browser",
        is_human_approved: bool = False,
        actor_role: str = "WORKER",
        redact_return: bool = False,
    ) -> Tuple[BrowserExecutionResult, str]:
        """
        Injects a credential placeholder into the active page form.
        Refuses if the live provider page URL for (tenant_id, company_id) does not match the bound origin.
        When redact_return=True (or called via fill_credential_for_model), returns symbolic placeholder instead of plaintext.
        """
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            return halted, "[HALTED]"
        provider = self.port.resolve_provider()
        if hasattr(provider, "current_url"):
            live_url = provider.current_url(tenant_id, company_id)
        else:
            live_url = self.get_current_url(tenant_id, company_id)
        if not live_url or live_url == "about:blank":
            raise ValueError("Browser has no active page loaded.")

        # Substitute placeholder with origin-bound secret using live active page URL
        injected_value, secrets_to_mask = self.injector.substitute_placeholders(
            command_or_script=placeholder_or_value,
            target_url=live_url,
            tenant_id=tenant_id,
            company_id=company_id,
            actor_id=actor_id,
            actor_role=actor_role,
            is_human_approved=is_human_approved,
        )

        res = provider.fill(selector, injected_value, tenant_id=tenant_id, company_id=company_id)

        # Audit injection (never plaintext)
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="BROWSER_CREDENTIAL_INJECTED",
            payload={
                "selector": selector,
                "url": live_url,
                "placeholder": placeholder_or_value,
                "actor_id": actor_id,
            },
        )

        return res, (placeholder_or_value if redact_return else injected_value)

    def fill_credential_for_model(
        self,
        selector: str,
        placeholder_or_value: str,
        tenant_id: str,
        company_id: str,
        actor_id: str = "agent_browser",
        actor_role: str = "WORKER",
        is_human_approved: bool = False,
    ) -> Tuple[BrowserExecutionResult, str]:
        """Model-facing wrapper ensuring plaintext secrets never leave the browser boundary."""
        return self.fill_credential(
            selector=selector,
            placeholder_or_value=placeholder_or_value,
            tenant_id=tenant_id,
            company_id=company_id,
            actor_id=actor_id,
            actor_role=actor_role,
            is_human_approved=is_human_approved,
            redact_return=True,
        )

    def download(
        self,
        filename: str,
        payload: bytes,
        tenant_id: str,
        company_id: str,
    ) -> BrowserDownloadResult:
        """Downloads a file after KillSwitchMatrix check and enforces ClamAV & Rule 32 executable refusal."""
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            raise PermissionError("Browser download halted: active KillSwitchMatrix.")
        return self.download_pipeline.process_download(
            filename=filename,
            payload=payload,
            tenant_id=tenant_id,
            company_id=company_id,
        )

    def extract_page_content_delimited(self, tenant_id: Optional[str] = None, company_id: Optional[str] = None) -> str:
        """Rule 26: Returns page content safely wrapped in data delimiters with breakout neutralization."""
        snap = None
        if tenant_id is not None and company_id is not None:
            snap = self._snapshots_by_scope.get((tenant_id, company_id))
        elif len(self._snapshots_by_scope) == 1 and tenant_id is None and company_id is None:
            # Legacy no-arg caller compatibility when only a single isolated scope exists.
            snap = next(iter(self._snapshots_by_scope.values()))
        if snap:
            safe_body = (
                str(snap.raw_content or "")
                .replace("<<<END_PAGE_CONTENT>>>", "[END_PAGE_CONTENT_ESCAPED]")
                .replace("<<<PAGE_CONTENT>>>", "[PAGE_CONTENT_ESCAPED]")
            )
            return f"<<<PAGE_CONTENT>>>\n{safe_body}\n<<<END_PAGE_CONTENT>>>"
        return "<<<PAGE_CONTENT>>>\nabout:blank\n<<<END_PAGE_CONTENT>>>"

    @staticmethod
    def _require_scope(tenant_id: str, company_id: str) -> None:
        if not tenant_id or not company_id:
            raise ValueError("Explicit tenant_id and company_id are required for browser actions.")

    def click(self, selector: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        self._require_scope(tenant_id, company_id)
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            return halted
        return self.port.resolve_provider().click(selector, tenant_id=tenant_id, company_id=company_id)

    def select_option(self, selector: str, value: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        self._require_scope(tenant_id, company_id)
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            return halted
        return self.port.resolve_provider().select_option(selector, value, tenant_id=tenant_id, company_id=company_id)

    def submit(self, selector: str = "form", tenant_id: str = "", company_id: str = "") -> BrowserExecutionResult:
        self._require_scope(tenant_id, company_id)
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            return halted
        provider = self.port.resolve_provider()
        res = provider.submit(selector, tenant_id=tenant_id, company_id=company_id)
        url_now = provider.current_url(tenant_id, company_id) if hasattr(provider, "current_url") else self.get_current_url(tenant_id, company_id)
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="BROWSER_FORM_SUBMITTED",
            payload={"selector": selector, "url": url_now},
        )
        return res

    def upload(self, selector: str, file_path: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        self._require_scope(tenant_id, company_id)
        halted = self._check_killswitch(tenant_id, company_id)
        if halted is not None:
            return halted
        real_path = os.path.realpath(file_path or "")
        forbidden_prefixes = ("/etc/", "/root/", "/proc/", "/sys/")
        forbidden_parts = ("/.ssh/", "/.aws/", "/.gnupg/", "/storage/vault/")
        if any(real_path.startswith(p) for p in forbidden_prefixes) or any(m in real_path for m in forbidden_parts) or os.path.basename(real_path).startswith(".env"):
            raise PermissionError(f"Rule 24: Uploading sensitive host/vault file '{os.path.basename(real_path)}' is forbidden.")
        provider = self.port.resolve_provider()
        res = provider.upload(selector, real_path, tenant_id=tenant_id, company_id=company_id)
        url_now = provider.current_url(tenant_id, company_id) if hasattr(provider, "current_url") else self.get_current_url(tenant_id, company_id)
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="BROWSER_FILE_UPLOADED",
            payload={"selector": selector, "filename": os.path.basename(real_path), "url": url_now},
        )
        return res

    def _create_challenge_handoff_item(
        self,
        tenant_id: str,
        company_id: str,
        url: str,
        challenge_type: str,
        task_id: Optional[str] = None,
    ) -> str:
        from core.db import tenant_scope
        inbox_id = f"inb_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with tenant_scope(tenant_id, company_id):
            with db.get_connection() as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO tenants (tenant_id, name, created_at) VALUES (?, ?, ?)",
                    (tenant_id, f"Tenant {tenant_id}", now),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, ?, 'technology', 'NEW', ?)",
                    (company_id, tenant_id, f"Company {company_id}", now),
                )
                verified_task_id = None
                if task_id:
                    t_row = conn.execute("SELECT id FROM work_tasks WHERE id = ?", (task_id,)).fetchone()
                    if t_row:
                        verified_task_id = task_id
                conn.execute(
                    """
                    INSERT INTO human_inbox (
                        id, tenant_id, company_id, task_id, item_type, title,
                        context_data, target_principal_type, target_principal_id,
                        decision_needed, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'VERIFICATION_CHALLENGE', ?, ?, 'HUMAN', 'owner', 'COMPLETE_VERIFICATION_MANUALLY', 'PENDING', ?, ?)
                    """,
                    (
                        inbox_id, tenant_id, company_id, verified_task_id,
                        f"Verification Challenge Encountered: {challenge_type}",
                        json.dumps({
                            "url": url,
                            "challenge_type": challenge_type,
                            "task_id": task_id,
                            "solver_invoked": False,
                            "message": f"Page at '{url}' presented a {challenge_type} verification challenge. Automated solving is prohibited (Rule 25).",
                        }),
                        now, now,
                    ),
                )
                if hasattr(conn, "commit"):
                    conn.commit()
        return inbox_id
