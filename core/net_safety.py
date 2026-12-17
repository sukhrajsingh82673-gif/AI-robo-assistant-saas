"""Shared SSRF-safe HTTP/HTTPS client with single DNS resolution and IP pinning.

Used by:
- ``core/llm/catalogue_sync.py`` (LLM provider model catalogue sync)
- ``core/company_setup/profile.py`` (company website reachability check)

All outbound URL fetches resolve DNS once, validate every returned IP address
against loopback/private/link-local/metadata/reserved ranges, connect the TCP
socket strictly to the validated IP (preventing DNS rebinding), re-validate every
HTTP redirect target, and enforce bounded timeout + response size caps.
"""

from __future__ import annotations

import http.client
import ipaddress
import os
import socket
import ssl
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

_LOOPBACK_TEST_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class SSRFError(ValueError):
    """Raised when a URL or redirect hop violates outbound SSRF policy."""

    code = "SSRF_BLOCKED"


class ResponseTooLargeError(ValueError):
    """Raised when an HTTP response body exceeds ``max_bytes``."""

    code = "CATALOGUE_RESPONSE_TOO_LARGE"


def _is_test_mock_origin_allowed(url_str: str) -> bool:
    """Allow an exact pinned loopback mock origin ONLY when explicit test-mode opt-in is set."""
    if os.environ.get("ZONATA_TEST_MODE", "").strip() != "1":
        return False
    allowed = os.environ.get("ZONATA_TEST_ALLOW_MOCK_ORIGIN", "").strip()
    if not allowed:
        return False
    try:
        target = urllib.parse.urlparse(str(url_str or "").strip())
        ref = urllib.parse.urlparse(allowed)
        t_scheme = target.scheme.lower()
        r_scheme = ref.scheme.lower()
        if t_scheme not in ("http", "https") or t_scheme != r_scheme:
            return False
        t_host = (target.hostname or "").strip().lower()
        r_host = (ref.hostname or "").strip().lower()
        if not t_host or t_host != r_host or t_host not in _LOOPBACK_TEST_HOSTS:
            return False
        t_port = target.port or (443 if t_scheme == "https" else 80)
        r_port = ref.port or (443 if r_scheme == "https" else 80)
        return t_port == r_port
    except Exception:
        return False


def _is_blocked_ip(addr: ipaddress._BaseAddress, *, allow_loopback: bool = False) -> bool:
    """Return True if an IP belongs to loopback/private/link-local/metadata/non-global space."""
    if addr.is_loopback:
        return not allow_loopback
    if (
        addr.is_private
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or str(addr) == "169.254.169.254"
        or not addr.is_global
    ):
        return True
    return False


def resolve_and_validate_target(
    url_str: str,
    *,
    allow_loopback: bool = False,
    allow_non_staging_test_loopback: bool = False,
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Validate scheme/host, resolve DNS once, block unsafe IPs, and return pinned metadata."""
    parsed = urllib.parse.urlparse(str(url_str or "").strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        return "INVALID_URL", None
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return "INVALID_URL", None
    if host in ("metadata.google.internal", "169.254.169.254"):
        return "BLOCKED_PRIVATE_HOST", None
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return "INVALID_URL", None

    app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
    is_staging_or_prod = app_env in ("staging", "production", "prod")
    loopback_ok = bool(allow_loopback) or _is_test_mock_origin_allowed(url_str) or (
        allow_non_staging_test_loopback
        and os.environ.get("ZONATA_TEST_MODE") == "1"
        and not is_staging_or_prod
        and host in _LOOPBACK_TEST_HOSTS
    )

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except Exception:
        return "DNS_RESOLUTION_FAILED", None
    if not infos:
        return "DNS_RESOLUTION_FAILED", None

    validated_ips: List[str] = []
    for _, _, _, _, sockaddr in infos:
        ip_raw = sockaddr[0].split("%", 1)[0]
        try:
            addr = ipaddress.ip_address(ip_raw)
        except ValueError:
            return "BLOCKED_PRIVATE_HOST", None
        if _is_blocked_ip(addr, allow_loopback=loopback_ok):
            return "BLOCKED_PRIVATE_HOST", None
        validated_ips.append(str(addr))

    if not validated_ips:
        return "DNS_RESOLUTION_FAILED", None

    path_query = parsed.path or "/"
    if parsed.query:
        path_query = f"{path_query}?{parsed.query}"
    return None, {
        "scheme": scheme,
        "host": host,
        "netloc": parsed.netloc,
        "port": port,
        "path_query": path_query,
        "pinned_ip": validated_ips[0],
        "validated_ips": validated_ips,
    }


class PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection whose TCP socket connects strictly to a pre-validated IP."""

    def __init__(self, pinned_ip: str, host_header: str, port: int, timeout: float = 5.0):
        super().__init__(host_header, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self._tunnel()


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection whose TCP socket connects strictly to a pre-validated IP while verifying TLS SNI."""

    def __init__(self, pinned_ip: str, sni_host: str, port: int, timeout: float = 5.0):
        ctx = ssl.create_default_context()
        super().__init__(sni_host, port=port, timeout=timeout, context=ctx)
        self._pinned_ip = pinned_ip
        self._sni_host = sni_host

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self.sock = raw_sock
            self._tunnel()
            server_hostname = self._tunnel_host
        else:
            server_hostname = self._sni_host
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=server_hostname)


def open_pinned_request(
    target: Dict[str, Any],
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """Open an HTTP/HTTPS request strictly to the target's pinned IP."""
    eff_timeout = max(0.5, min(float(timeout or 15.0), 30.0))
    conn: http.client.HTTPConnection
    if target["scheme"] == "https":
        conn = PinnedHTTPSConnection(target["pinned_ip"], target["host"], target["port"], timeout=eff_timeout)
    else:
        conn = PinnedHTTPConnection(target["pinned_ip"], target["host"], target["port"], timeout=eff_timeout)
    req_headers = {
        "Host": target["netloc"],
        "User-Agent": "ZONATA-SafeFetch/1.0",
        "Connection": "close",
    }
    if headers:
        for k, v in headers.items():
            if str(k).lower() != "host":
                req_headers[str(k)] = str(v)
    try:
        conn.request(method, target["path_query"], headers=req_headers)
        resp = conn.getresponse()
        return conn, resp
    except Exception:
        conn.close()
        raise


def pinned_http_request(
    url_str: str,
    *,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
    max_redirects: int = 3,
    max_bytes: int = 8 * 1024 * 1024,
    allow_loopback: bool = False,
) -> Tuple[int, Dict[str, str], bytes]:
    """Execute a bounded, IP-pinned HTTP(S) GET request, validating all redirect hops."""
    current_url = str(url_str or "").strip()
    current_headers = dict(headers or {})
    redirects_followed = 0
    while True:
        err_code, target = resolve_and_validate_target(current_url, allow_loopback=allow_loopback)
        if err_code or not target:
            raise SSRFError(f"SSRF_BLOCKED: Refused unsafe URL ({err_code or 'BLOCKED_PRIVATE_HOST'})")

        conn, resp = open_pinned_request(target, method=method, headers=current_headers, timeout=timeout)
        try:
            status = int(resp.status)
            resp_headers = {str(k).lower(): str(v) for k, v in resp.getheaders()}
            if status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc:
                    raise SSRFError("SSRF_BLOCKED: Redirect response missing Location header")
                if redirects_followed >= max_redirects:
                    raise SSRFError(f"SSRF_BLOCKED: Redirect limit exceeded ({max_redirects})")
                next_url = urllib.parse.urljoin(current_url, str(loc))
                old_parts = urllib.parse.urlparse(current_url)
                new_parts = urllib.parse.urlparse(next_url)
                old_scheme = old_parts.scheme.lower()
                new_scheme = new_parts.scheme.lower()
                old_origin = (
                    old_scheme,
                    (old_parts.hostname or "").lower(),
                    old_parts.port or (443 if old_scheme == "https" else 80),
                )
                new_origin = (
                    new_scheme,
                    (new_parts.hostname or "").lower(),
                    new_parts.port or (443 if new_scheme == "https" else 80),
                )
                if old_origin != new_origin:
                    current_headers = {
                        k: v
                        for k, v in current_headers.items()
                        if str(k).lower()
                        not in ("authorization", "cookie", "proxy-authorization", "x-api-key", "x-goog-api-key")
                    }
                current_url = next_url
                redirects_followed += 1
                continue

            raw = resp.read(int(max_bytes) + 1)
            if len(raw) > int(max_bytes):
                raise ResponseTooLargeError(
                    f"CATALOGUE_RESPONSE_TOO_LARGE: Response exceeded {max_bytes} byte limit"
                )
            return status, resp_headers, raw
        finally:
            conn.close()
