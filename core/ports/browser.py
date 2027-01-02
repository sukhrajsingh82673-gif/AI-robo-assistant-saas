"""
ZONATA Sovereign Browser Port (OpenCode Step 3E / ADR 0002)
Adopts Playwright as lead engine behind BrowserPort with Sandbox fallback for CI/ARM64.
Enforces Rule 24 (Vault placeholders), Rule 25 (Zero challenge evasion),
Rule 26 (Untrusted content delimiters), and Rule 32 (Download scanning & executable block).
"""

from __future__ import annotations

import base64
import os
import re
import time
import uuid
import json
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple, Any

from abc import ABC, abstractmethod
from core.ports.base import (
    Port,
    PortStatus,
    ProviderResult,
    NotConfiguredProvider,
    SandboxProvider,
)
from core.evidence_service import evidence_service
from core.vault.origin import OriginValidator
from core.vault.types import OriginMismatchError

logger = logging.getLogger("zonata.ports.browser")


class BrowserActionType(str, Enum):
    GOTO = "GOTO"
    CLICK = "CLICK"
    FILL = "FILL"
    SELECT_OPTION = "SELECT_OPTION"
    PRESS = "PRESS"
    SUBMIT = "SUBMIT"
    UPLOAD = "UPLOAD"
    EVALUATE = "EVALUATE"
    SCREENSHOT = "SCREENSHOT"
    CONTENT = "CONTENT"
    DOWNLOAD = "DOWNLOAD"
    OPEN_TAB = "OPEN_TAB"
    SWITCH_TAB = "SWITCH_TAB"
    CLOSE_TAB = "CLOSE_TAB"


@dataclass
class BrowserPageSnapshot:
    url: str
    title: str
    status_code: int
    content_delimited: str
    raw_content: str
    has_challenge: bool = False
    challenge_type: str = "NONE"
    accessibility_tree: Optional[Dict[str, Any]] = None
    screenshot_base64: Optional[str] = None
    captured_at: float = field(default_factory=time.time)


@dataclass
class BrowserExecutionResult(ProviderResult):
    page_snapshot: Optional[BrowserPageSnapshot] = None
    download_info: Optional[Dict[str, Any]] = None
    challenge_detected: bool = False
    blocked_reason: Optional[str] = None


class BaseBrowserProvider(ABC):
    @property
    def name(self) -> str:
        return "base_browser"

    def current_url(self, tenant_id: str = "default", company_id: str = "default") -> str:
        return "about:blank"

    def navigate(self, url: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        raise NotImplementedError

    def click(self, selector: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def fill(self, selector: str, value: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def select_option(self, selector: str, value: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def submit(self, selector: str = "form", tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def upload(self, selector: str, file_path: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def download(
        self,
        url_or_filename: str,
        payload: Optional[bytes] = None,
        tenant_id: str = "default",
        company_id: str = "default",
    ) -> BrowserExecutionResult:
        raise NotImplementedError

    def screenshot(self, full_page: bool = False, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def open_tab(self, url: str = "about:blank", tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def switch_tab(self, tab_id: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def close_tab(self, tab_id: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        raise NotImplementedError

    def content(self, tenant_id: str = "default", company_id: str = "default") -> str:
        raise NotImplementedError

    def evaluate_readonly(self, expression: str, tenant_id: str = "default", company_id: str = "default") -> Any:
        raise NotImplementedError


_READONLY_EVAL_RE = re.compile(
    r"^(document\.title|location\.href|window\.location\.href|document\.URL|"
    r"document\.body\.innerText|document\.documentElement\.lang)$"
)


def _assert_safe_readonly_expression(expression: str) -> None:
    expr = str(expression or "").strip()
    if not _READONLY_EVAL_RE.match(expr):
        raise PermissionError(
            f"Read-only evaluate only allows whitelisted DOM inspection expressions; rejected '{expr}'."
        )


class SandboxBrowserProvider(BaseBrowserProvider):
    """
    Deterministic in-memory browser for test environments, Termux, and ARM64 runners.
    Isolates per-(tenant_id, company_id) state cleanly so tenants never leak tabs, URLs, or forms.
    """

    def __init__(self):
        self._fixtures: Dict[str, Tuple[str, str, int]] = {}
        self._states: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._last_scope: Tuple[str, str] = ("default", "default")
        self._state_lock = __import__("threading").RLock()

    def _scope_state(self, tenant_id: str = "default", company_id: str = "default") -> Dict[str, Any]:
        scope = (tenant_id or "default", company_id or "default")
        with self._state_lock:
            self._last_scope = scope
            st = self._states.get(scope)
            if st is None:
                st = {
                    "url": "about:blank",
                    "title": "Blank",
                    "html": "<html><body></body></html>",
                    "form_values": {},
                    "status_code": 200,
                    "tabs": {"tab_0": {"url": "about:blank", "title": "Blank", "html": "<html><body></body></html>"}},
                    "active_tab": "tab_0",
                    "submissions": [],
                    "uploads": [],
                    "downloads": [],
                }
                self._states[scope] = st
            return st

    @property
    def _form_values(self) -> Dict[str, str]:
        return self._scope_state(*self._last_scope)["form_values"]

    @property
    def name(self) -> str:
        return "sandbox_browser_provider"

    def is_configured(self) -> bool:
        return True

    def current_url(self, tenant_id: str = "default", company_id: str = "default") -> str:
        return self._scope_state(tenant_id, company_id)["url"]

    def set_fixture_page(
        self,
        url: str,
        html: str,
        title: str = "Fixture Page",
        status_code: int = 200,
        tenant_id: Optional[str] = None,
        company_id: Optional[str] = None,
    ):
        self._fixtures[url] = (html, title, status_code)
        if tenant_id is not None and company_id is not None:
            st = self._scope_state(tenant_id, company_id)
            st["url"] = url
            st["html"] = html
            st["title"] = title
            st["status_code"] = status_code
            st["form_values"].clear()

    def navigate(self, url: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        start_time = time.time()
        st = self._scope_state(tenant_id, company_id)
        st["url"] = url
        st["form_values"].clear()
        if url in self._fixtures:
            st["html"], st["title"], st["status_code"] = self._fixtures[url]
        else:
            st["title"] = f"Document at {url}"
            st["html"] = f"<html><head><title>{st['title']}</title></head><body><h1>Content</h1></body></html>"
            st["status_code"] = 200

        lower_html = st["html"].lower()
        has_challenge = False
        challenge_type = "NONE"
        if "cf-turnstile" in lower_html or "challenges.cloudflare.com" in lower_html:
            has_challenge = True
            challenge_type = "CLOUDFLARE_TURNSTILE"
        elif "g-recaptcha" in lower_html or "google.com/recaptcha" in lower_html:
            has_challenge = True
            challenge_type = "RECAPTCHA"
        elif "hcaptcha" in lower_html or "hcaptcha.com" in lower_html:
            has_challenge = True
            challenge_type = "HCAPTCHA"

        content_delimited = f"<<<PAGE_CONTENT>>>\n{st['html']}\n<<<END_PAGE_CONTENT>>>"
        snapshot = BrowserPageSnapshot(
            url=st["url"],
            title=st["title"],
            status_code=st["status_code"],
            content_delimited=content_delimited,
            raw_content=st["html"],
            has_challenge=has_challenge,
            challenge_type=challenge_type,
            screenshot_base64="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        )
        return BrowserExecutionResult(
            status=PortStatus.FAILED if has_challenge else PortStatus.OK,
            provider=self.name,
            provider_ref=f"page_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            latency_ms=(time.time() - start_time) * 1000,
            page_snapshot=snapshot,
            challenge_detected=has_challenge,
            blocked_reason="VERIFICATION_CHALLENGE" if has_challenge else None,
        )

    def click(self, selector: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        self._scope_state(tenant_id, company_id)
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"click_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            metadata={"action": "click", "selector": selector, "executed": True},
        )

    def fill(self, selector: str, value: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        st["form_values"][selector] = value
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"fill_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            metadata={"action": "fill", "selector": selector, "filled": True},
        )

    def select_option(self, selector: str, value: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        st["form_values"][selector] = value
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"select_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            metadata={"action": "select_option", "selector": selector, "selected": value},
        )

    def submit(self, selector: str = "form", tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        record = {"selector": selector, "url": st["url"], "fields": dict(st["form_values"]), "submitted_at": time.time()}
        st["submissions"].append(record)
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"submit_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            metadata={"action": "submit", "selector": selector, "submitted": True, "url": st["url"]},
        )

    def upload(self, selector: str, file_path: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        if not file_path or not os.path.isfile(file_path):
            return BrowserExecutionResult(
                status=PortStatus.FAILED,
                provider=self.name,
                sandbox=True,
                error=f"Upload file not found: {file_path}",
            )
        st = self._scope_state(tenant_id, company_id)
        size = os.path.getsize(file_path)
        st["uploads"].append({"selector": selector, "filename": os.path.basename(file_path), "size": size})
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"upload_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            metadata={"action": "upload", "selector": selector, "filename": os.path.basename(file_path), "bytes": size, "uploaded": True},
        )

    def download(
        self,
        url_or_filename: str,
        payload: Optional[bytes] = None,
        tenant_id: str = "default",
        company_id: str = "default",
    ) -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        data = payload if payload is not None else b"sandbox_download_payload"
        info = {"filename": os.path.basename(url_or_filename), "bytes": len(data)}
        st["downloads"].append(info)
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"dl_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            download_info=info,
            metadata={"action": "download", **info},
        )

    def screenshot(self, full_page: bool = False, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        self._scope_state(tenant_id, company_id)
        b64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=f"shot_{uuid.uuid4().hex[:8]}",
            sandbox=True,
            metadata={"action": "screenshot", "full_page": full_page, "screenshot_base64": b64},
        )

    def open_tab(self, url: str = "about:blank", tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        tab_id = f"tab_{uuid.uuid4().hex[:8]}"
        html, title, status_code = self._fixtures.get(url, (f"<html><body>{url}</body></html>", f"Tab {url}", 200))
        st["tabs"][tab_id] = {"url": url, "title": title, "html": html, "status_code": status_code}
        st["active_tab"] = tab_id
        st["url"] = url
        st["title"] = title
        st["html"] = html
        from core.browser.challenge_detector import ChallengeDetector
        challenge = ChallengeDetector.detect(html, current_url=url)
        return BrowserExecutionResult(
            status=PortStatus.FAILED if challenge.has_challenge else PortStatus.OK,
            provider=self.name,
            provider_ref=tab_id,
            sandbox=True,
            challenge_detected=challenge.has_challenge,
            blocked_reason="VERIFICATION_CHALLENGE" if challenge.has_challenge else None,
            metadata={"action": "open_tab", "tab_id": tab_id, "url": url},
        )

    def switch_tab(self, tab_id: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        if tab_id not in st["tabs"]:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, sandbox=True, error=f"Tab {tab_id} not found for scope")
        st["active_tab"] = tab_id
        tab = st["tabs"][tab_id]
        st["url"] = tab["url"]
        st["title"] = tab.get("title", "Tab")
        st["html"] = tab.get("html", "")
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=tab_id,
            sandbox=True,
            metadata={"action": "switch_tab", "tab_id": tab_id, "url": st["url"]},
        )

    def close_tab(self, tab_id: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        st = self._scope_state(tenant_id, company_id)
        if tab_id not in st["tabs"]:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, sandbox=True, error=f"Tab {tab_id} not found for scope")
        del st["tabs"][tab_id]
        if st["active_tab"] == tab_id and st["tabs"]:
            next_id = next(iter(st["tabs"]))
            st["active_tab"] = next_id
            st["url"] = st["tabs"][next_id]["url"]
            st["title"] = st["tabs"][next_id].get("title", "Tab")
            st["html"] = st["tabs"][next_id].get("html", "")
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=tab_id,
            sandbox=True,
            metadata={"action": "close_tab", "tab_id": tab_id, "closed": True},
        )

    def content(self, tenant_id: str = "default", company_id: str = "default") -> str:
        st = self._scope_state(tenant_id, company_id)
        return f"<<<PAGE_CONTENT>>>\n{st['html']}\n<<<END_PAGE_CONTENT>>>"

    def evaluate_readonly(self, expression: str, tenant_id: str = "default", company_id: str = "default") -> Any:
        _assert_safe_readonly_expression(expression)
        st = self._scope_state(tenant_id, company_id)
        if "document.title" in expression:
            return st["title"]
        if "href" in expression or "URL" in expression:
            return st["url"]
        return st["html"]


class PlaywrightBrowserProvider(BaseBrowserProvider):
    """
    Real Playwright browser automation provider isolating BrowserContext per (tenant_id, company_id)
    and serializing Playwright sync API calls onto a dedicated worker thread.
    """

    def __init__(self):
        self._playwright = None
        self._browser = None
        self._contexts: Dict[Tuple[str, str], Any] = {}
        self._pages: Dict[Tuple[str, str], Any] = {}
        self._tabs: Dict[str, Tuple[Any, Tuple[str, str]]] = {}
        self._egress_allowlist: Dict[Tuple[str, str], set] = {}
        self._executor = None
        try:
            import playwright  # noqa: F401
            self._playwright_available = True
        except ImportError:
            self._playwright_available = False

    def set_egress_allowlist(self, tenant_id: str, company_id: str, hosts: List[str]) -> None:
        """Restricts Playwright egress for (tenant_id, company_id) to explicit hosts (default: deny all external)."""
        tid = str(tenant_id or "").strip()
        cid = str(company_id or "").strip()
        if not tid or not cid:
            raise ValueError("tenant_id and company_id are mandatory for set_egress_allowlist.")
        scope = (tid, cid)
        self._egress_allowlist[scope] = {str(h).strip().lower() for h in (hosts or []) if str(h).strip()}

    def _validate_target_url(self, url: str, tenant_id: str, company_id: str) -> Optional[str]:
        """Returns error string if URL violates scheme, SSRF, or default-deny tenant egress policy."""
        import urllib.parse
        from core.runtime_env import is_dev_environment
        parsed = urllib.parse.urlparse(str(url or ""))
        if parsed.scheme not in ("http", "https"):
            return f"BLOCKED_SCHEME: '{parsed.scheme}' is forbidden; only http/https allowed."
        host = (parsed.hostname or "").strip().lower()
        if not host:
            return "BLOCKED_EMPTY_HOST"
        tid = str(tenant_id or "").strip()
        cid = str(company_id or "").strip()
        if not tid or not cid:
            return "MISSING_TENANT_SCOPE"
        scope = (tid, cid)
        allowed = self._egress_allowlist.get(scope, set())
        if host not in allowed:
            return f"EGRESS_DENIED: host '{host}' is not in tenant/mission egress allowlist."
        is_loopback = is_dev_environment() and host in ("localhost", "127.0.0.1", "::1")
        try:
            from core.net_safety import resolve_and_validate_target
            err_code, _meta = resolve_and_validate_target(url, allow_loopback=is_loopback)
            if err_code is not None:
                return f"SSRF_BLOCKED: {err_code}"
        except Exception as exc:
            return f"SSRF_BLOCKED: {exc}"
        return None

    def _run_on_pw_thread(self, fn):
        import concurrent.futures
        if self._executor is None:
            self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="pw-worker")
        return self._executor.submit(fn).result()

    @property
    def name(self) -> str:
        return "playwright_browser_provider"

    def is_configured(self) -> bool:
        return self._playwright_available

    def _ensure_page_sync(self, tenant_id: str = "default", company_id: str = "default"):
        if not self._playwright_available:
            raise RuntimeError("Playwright is not installed.")
        scope = (tenant_id or "default", company_id or "default")
        if scope in self._pages and self._pages[scope] is not None:
            return self._pages[scope]
        from playwright.sync_api import sync_playwright

        if self._playwright is None:
            self._playwright = sync_playwright().start()
        if self._browser is None:
            self._browser = self._playwright.chromium.launch(headless=True)
        ctx = self._browser.new_context(accept_downloads=True)

        def _egress_guard(route):
            req_url = route.request.url
            err = self._validate_target_url(req_url, tenant_id, company_id)
            if err is not None:
                logger.warning("Playwright egress aborted (%s): %s", scope, err)
                route.abort("blockedbyclient")
                return
            route.continue_()

        # Context-level route intercepts ALL tabs, iframes, and popups (not just the initial page).
        ctx.route("**/*", _egress_guard)
        page = ctx.new_page()
        self._contexts[scope] = ctx
        self._pages[scope] = page
        return page

    def current_url(self, tenant_id: str = "default", company_id: str = "default") -> str:
        if not self._playwright_available:
            return "about:blank"
        def _op():
            page = self._pages.get((tenant_id or "default", company_id or "default"))
            return page.url if page is not None else "about:blank"
        return self._run_on_pw_thread(_op)

    def navigate(self, url: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        start_time = time.time()
        guard_err = self._validate_target_url(url, tenant_id, company_id)
        if guard_err is not None:
            return BrowserExecutionResult(
                status=PortStatus.FAILED,
                provider=self.name,
                latency_ms=(time.time() - start_time) * 1000.0,
                blocked_reason=guard_err.split(":", 1)[0],
                error=guard_err,
            )
        try:
            def _op():
                page = self._ensure_page_sync(tenant_id, company_id)
                response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                status_code = response.status if response is not None else 0
                html = page.content()
                title = page.title()
                screenshot = page.screenshot(full_page=False)
                return page.url, status_code, html, title, screenshot

            final_url, status_code, html, title, screenshot = self._run_on_pw_thread(_op)
            from core.browser.challenge_detector import ChallengeDetector
            challenge = ChallengeDetector.detect(html, current_url=final_url)
            snapshot = BrowserPageSnapshot(
                url=final_url,
                title=title,
                status_code=status_code,
                content_delimited=f"<<<PAGE_CONTENT>>>\n{html}\n<<<END_PAGE_CONTENT>>>",
                raw_content=html,
                has_challenge=challenge.has_challenge,
                challenge_type=challenge.challenge_type.value,
                screenshot_base64="data:image/png;base64," + base64.b64encode(screenshot).decode("ascii"),
            )
            return BrowserExecutionResult(
                status=PortStatus.FAILED if challenge.has_challenge else PortStatus.OK,
                provider=self.name,
                provider_ref=f"page_{uuid.uuid4().hex[:8]}",
                latency_ms=(time.time() - start_time) * 1000.0,
                page_snapshot=snapshot,
                challenge_detected=challenge.has_challenge,
                blocked_reason="VERIFICATION_CHALLENGE" if challenge.has_challenge else None,
            )
        except Exception as exc:
            return BrowserExecutionResult(
                status=PortStatus.FAILED,
                provider=self.name,
                latency_ms=(time.time() - start_time) * 1000.0,
                error=f"Playwright navigation failed: {exc}",
            )

    def click(self, selector: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        try:
            self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).click(selector, timeout=10_000))
            return BrowserExecutionResult(
                status=PortStatus.OK,
                provider=self.name,
                provider_ref=f"click_{uuid.uuid4().hex[:8]}",
                metadata={"action": "click", "selector": selector, "executed": True},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright click failed: {exc}")

    def fill(self, selector: str, value: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        try:
            self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).fill(selector, value, timeout=10_000))
            return BrowserExecutionResult(
                status=PortStatus.OK,
                provider=self.name,
                provider_ref=f"fill_{uuid.uuid4().hex[:8]}",
                metadata={"action": "fill", "selector": selector, "filled": True},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright fill failed: {exc}")

    def select_option(self, selector: str, value: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        try:
            self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).select_option(selector, value, timeout=10_000))
            return BrowserExecutionResult(
                status=PortStatus.OK,
                provider=self.name,
                provider_ref=f"select_{uuid.uuid4().hex[:8]}",
                metadata={"action": "select_option", "selector": selector, "selected": value},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright select failed: {exc}")

    def submit(self, selector: str = "form", tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        try:
            def _op():
                page = self._ensure_page_sync(tenant_id, company_id)
                btn = page.query_selector(f"{selector} [type='submit']") or page.query_selector("button[type='submit'], input[type='submit']")
                if btn:
                    btn.click(timeout=10_000)
                else:
                    page.press(selector, "Enter", timeout=10_000)
                return page.url
            final_url = self._run_on_pw_thread(_op)
            return BrowserExecutionResult(
                status=PortStatus.OK,
                provider=self.name,
                provider_ref=f"submit_{uuid.uuid4().hex[:8]}",
                metadata={"action": "submit", "selector": selector, "submitted": True, "url": final_url},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright submit failed: {exc}")

    def upload(self, selector: str, file_path: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        try:
            if not file_path or not os.path.isfile(file_path):
                return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Upload file not found: {file_path}")
            self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).set_input_files(selector, file_path, timeout=10_000))
            return BrowserExecutionResult(
                status=PortStatus.OK,
                provider=self.name,
                provider_ref=f"upload_{uuid.uuid4().hex[:8]}",
                metadata={"action": "upload", "selector": selector, "filename": os.path.basename(file_path), "uploaded": True},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright upload failed: {exc}")

    def download(
        self,
        url_or_filename: str,
        payload: Optional[bytes] = None,
        tenant_id: str = "default",
        company_id: str = "default",
    ) -> BrowserExecutionResult:
        guard_err = self._validate_target_url(url_or_filename, tenant_id, company_id)
        if guard_err is not None:
            return BrowserExecutionResult(
                status=PortStatus.FAILED,
                provider=self.name,
                blocked_reason=guard_err.split(":", 1)[0],
                error=guard_err,
            )
        try:
            def _op():
                page = self._ensure_page_sync(tenant_id, company_id)
                with page.expect_download(timeout=15_000) as dl_info:
                    page.goto(url_or_filename)
                dl = dl_info.value
                dl_path = str(dl.path())
                with open(dl_path, "rb") as f:
                    data = f.read()
                return dl.suggested_filename, data
            fname, raw_bytes = self._run_on_pw_thread(_op)
            from core.browser.downloads import BrowserDownloadPipeline
            dl_res = BrowserDownloadPipeline().process_download(
                filename=fname,
                payload=raw_bytes,
                tenant_id=tenant_id,
                company_id=company_id,
            )
            return BrowserExecutionResult(
                status=PortStatus.FAILED if (dl_res.is_infected or not dl_res.execution_permitted) else PortStatus.OK,
                provider=self.name,
                provider_ref=dl_res.download_id,
                download_info=dl_res.to_dict(),
                blocked_reason=dl_res.rejection_reason,
                metadata={"action": "download", **dl_res.to_dict()},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright download failed: {exc}")

    def screenshot(self, full_page: bool = False, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        try:
            shot = self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).screenshot(full_page=full_page))
            return BrowserExecutionResult(
                status=PortStatus.OK,
                provider=self.name,
                provider_ref=f"shot_{uuid.uuid4().hex[:8]}",
                metadata={"action": "screenshot", "full_page": full_page, "screenshot_base64": "data:image/png;base64," + base64.b64encode(shot).decode("ascii")},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright screenshot failed: {exc}")

    def open_tab(self, url: str = "about:blank", tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        if url and url != "about:blank":
            guard_err = self._validate_target_url(url, tenant_id, company_id)
            if guard_err is not None:
                return BrowserExecutionResult(
                    status=PortStatus.FAILED,
                    provider=self.name,
                    blocked_reason=guard_err.split(":", 1)[0],
                    error=guard_err,
                )
        try:
            scope = (tenant_id or "default", company_id or "default")
            def _op():
                self._ensure_page_sync(*scope)
                ctx = self._contexts[scope]
                tab_page = ctx.new_page()
                if url and url != "about:blank":
                    tab_page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                html = tab_page.content()
                return tab_page, tab_page.url, html
            tab_page, final_url, html = self._run_on_pw_thread(_op)
            from core.browser.challenge_detector import ChallengeDetector
            challenge = ChallengeDetector.detect(html, current_url=final_url)
            tab_id = f"tab_{uuid.uuid4().hex[:8]}"
            self._tabs[tab_id] = (tab_page, scope)
            self._pages[scope] = tab_page
            return BrowserExecutionResult(
                status=PortStatus.FAILED if challenge.has_challenge else PortStatus.OK,
                provider=self.name,
                provider_ref=tab_id,
                challenge_detected=challenge.has_challenge,
                blocked_reason="VERIFICATION_CHALLENGE" if challenge.has_challenge else None,
                metadata={"action": "open_tab", "tab_id": tab_id, "url": final_url},
            )
        except Exception as exc:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Playwright open_tab failed: {exc}")

    def switch_tab(self, tab_id: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        entry = self._tabs.get(tab_id)
        scope_req = (tenant_id or "default", company_id or "default")
        if not entry or entry[1] != scope_req:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Tab {tab_id} not found for scope")
        tab_page, scope = entry
        self._pages[scope] = tab_page
        tab_url = self._run_on_pw_thread(lambda: tab_page.url)
        return BrowserExecutionResult(
            status=PortStatus.OK,
            provider=self.name,
            provider_ref=tab_id,
            metadata={"action": "switch_tab", "tab_id": tab_id, "url": tab_url},
        )

    def close_tab(self, tab_id: str, tenant_id: str = "default", company_id: str = "default") -> BrowserExecutionResult:
        entry = self._tabs.get(tab_id)
        scope_req = (tenant_id or "default", company_id or "default")
        if not entry or entry[1] != scope_req:
            return BrowserExecutionResult(status=PortStatus.FAILED, provider=self.name, error=f"Tab {tab_id} not found for scope")
        tab_page, scope = self._tabs.pop(tab_id)
        if self._pages.get(scope) is tab_page:
            remaining = next((tp for tp, sc in self._tabs.values() if sc == scope), None)
            if remaining is not None:
                self._pages[scope] = remaining
            else:
                self._pages.pop(scope, None)
        try:
            self._run_on_pw_thread(tab_page.close)
        except Exception as exc:
            logger.warning("Playwright close_tab(%s) error: %s", tab_id, exc)
        return BrowserExecutionResult(status=PortStatus.OK, provider=self.name, provider_ref=tab_id, metadata={"action": "close_tab", "tab_id": tab_id, "closed": True})

    def content(self, tenant_id: str = "default", company_id: str = "default") -> str:
        html = self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).content())
        return f"<<<PAGE_CONTENT>>>\n{html}\n<<<END_PAGE_CONTENT>>>"

    def evaluate_readonly(self, expression: str, tenant_id: str = "default", company_id: str = "default") -> Any:
        _assert_safe_readonly_expression(expression)
        return self._run_on_pw_thread(lambda: self._ensure_page_sync(tenant_id, company_id).evaluate(expression))


class NotConfiguredBrowserProvider(BaseBrowserProvider):
    @property
    def name(self) -> str:
        return "not_configured_browser_provider"

    def is_configured(self) -> bool:
        return False

    def navigate(self, url: str, tenant_id: str, company_id: str) -> BrowserExecutionResult:
        return BrowserExecutionResult(
            status=PortStatus.NOT_CONFIGURED,
            provider=self.name,
            error="Browser automation is NOT_CONFIGURED. Playwright browser binaries are not installed on this host.",
        )


class BrowserPort(Port):
    """
    Port governing browser automation operations across ZONATA.
    """
    name = "browser"
    capability = "browser"

    def __init__(self):
        super().__init__(provider_name="browser_default", sandbox=False)
        self.sandbox_provider = SandboxBrowserProvider()
        self.playwright_provider = PlaywrightBrowserProvider()
        self.not_configured = NotConfiguredBrowserProvider()

    def probe(self) -> ProviderResult:
        is_test = os.environ.get("ZONATA_TEST_MODE") == "1"
        if is_test:
            return ProviderResult(
                status=PortStatus.SANDBOX,
                provider=self.sandbox_provider.name,
                provider_ref=f"sandbox_browser_{int(time.time())}",
                sandbox=True,
            )
        if self.playwright_provider.is_configured():
            return ProviderResult(
                status=PortStatus.OK,
                provider=self.playwright_provider.name,
                provider_ref=f"playwright_{self.playwright_provider.name}_{int(time.time())}",
                sandbox=False,
            )
        return ProviderResult(
            status=PortStatus.NOT_CONFIGURED,
            provider=self.not_configured.name,
            provider_ref=None,
            sandbox=False,
            error="Browser automation not configured: Playwright browser binaries missing.",
        )

    def resolve_provider(self) -> BaseBrowserProvider:
        # In test mode or environments without playwright binaries, use sandbox
        is_test = os.environ.get("ZONATA_TEST_MODE") == "1"
        if is_test:
            return self.sandbox_provider

        if self.playwright_provider.is_configured():
            return self.playwright_provider

        return self.not_configured


browser_port = BrowserPort()


def run_browser_worker_server(host: str = "0.0.0.0", port: int = 8092) -> None:
    """Isolated browser worker HTTP service entrypoint matching docker/Dockerfile.browser-worker."""
    import http.server

    class _BrowserWorkerHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/health":
                probe = browser_port.probe()
                body = json.dumps({"status": probe.status.value, "provider": probe.provider}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = http.server.ThreadingHTTPServer((host, port), _BrowserWorkerHandler)
    logger.info("Browser worker listening on %s:%s", host, port)
    server.serve_forever()


if __name__ == "__main__":
    run_browser_worker_server(port=int(os.environ.get("ZONATA_BROWSER_WORKER_PORT", "8092")))
