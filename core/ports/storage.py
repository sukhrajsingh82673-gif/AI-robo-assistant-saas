"""ZONATA Sovereign Core — Object Storage Port & SeaweedFS (S3-Compatible) Adapter.

Implements OpenCode Step 1D.1:
- Port interface: StoragePort
- RealProvider: SeaweedFSS3Provider (put, get, head, delete, list)
- Reality Ladder: STORED only after read-back and SHA-256 digest match.
- NotConfiguredProvider: When S3_ENDPOINT missing.
- SandboxProvider: Test-only simulation when ZONATA_TEST_MODE=1.
"""

from __future__ import annotations
import datetime
import hashlib
import hmac
import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from core.path_safety import (
    PathSafetyError,
    safe_tenant_join,
    validate_relative_key,
    validate_single_segment,
)
from core.ports.base import (
    Port,
    PortStatus,
    ProviderResult,
    NotConfiguredProvider,
    SandboxProvider,
)


class StoragePort(Port):
    name = "storage"
    capability = "storage"

    def put(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream"
    ) -> ProviderResult:
        raise NotImplementedError

    def get(self, bucket: str, key: str) -> Tuple[ProviderResult, Optional[bytes]]:
        raise NotImplementedError

    def head(self, bucket: str, key: str) -> ProviderResult:
        raise NotImplementedError

    def delete(self, bucket: str, key: str) -> ProviderResult:
        raise NotImplementedError

    def list(self, bucket: str, prefix: str = "") -> Tuple[ProviderResult, List[Dict[str, Any]]]:
        raise NotImplementedError


class SeaweedFSS3Provider(StoragePort):
    """Real S3/R2-compatible object store adapter (supports unsigned SeaweedFS & AWS SigV4)."""

    def __init__(self, endpoint_url: Optional[str] = None):
        endpoint = (
            endpoint_url
            or os.environ.get("S3_ENDPOINT")
            or os.environ.get("R2_ENDPOINT")
            or "http://localhost:8333"
        )
        self.endpoint = endpoint.rstrip("/")
        self.access_key = (
            os.environ.get("S3_ACCESS_KEY_ID")
            or os.environ.get("R2_ACCESS_KEY_ID")
            or ""
        ).strip()
        self.secret_key = (
            os.environ.get("S3_SECRET_ACCESS_KEY")
            or os.environ.get("R2_SECRET_ACCESS_KEY")
            or ""
        ).strip()
        self.region = (os.environ.get("S3_REGION") or os.environ.get("R2_REGION") or "auto").strip()
        super().__init__(provider_name="seaweedfs_s3", sandbox=False)

    def _url(self, bucket: str, key: str = "") -> str:
        clean_bucket = validate_single_segment(bucket, label="bucket")
        if key:
            clean_key = validate_relative_key(key)
            return f"{self.endpoint}/{clean_bucket}/{clean_key}"
        return f"{self.endpoint}/{clean_bucket}"

    def _signed_headers(
        self,
        method: str,
        target_url: str,
        payload_hash: str,
        extra: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        headers: Dict[str, str] = dict(extra or {})
        if not (self.access_key and self.secret_key):
            return headers
        parsed = urllib.parse.urlparse(target_url)
        now = datetime.datetime.now(datetime.timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        headers["x-amz-date"] = amz_date
        headers["x-amz-content-sha256"] = payload_hash
        headers["host"] = parsed.netloc
        canon_map = {k.lower(): v.strip() for k, v in headers.items()}
        signed_keys = sorted(canon_map)
        canonical_headers = "".join(f"{k}:{canon_map[k]}\n" for k in signed_keys)
        signed_headers = ";".join(signed_keys)
        canonical_request = "\n".join([
            method.upper(),
            parsed.path or "/",
            parsed.query or "",
            canonical_headers,
            signed_headers,
            payload_hash,
        ])
        scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join([
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ])

        def _sign(key_bytes: bytes, msg: str) -> bytes:
            return hmac.new(key_bytes, msg.encode("utf-8"), hashlib.sha256).digest()

        k_date = _sign(f"AWS4{self.secret_key}".encode("utf-8"), date_stamp)
        k_region = _sign(k_date, self.region)
        k_service = _sign(k_region, "s3")
        k_signing = _sign(k_service, "aws4_request")
        sig = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        headers["Authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={sig}"
        )
        return headers

    def probe(self) -> ProviderResult:
        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(self.endpoint, headers={"User-Agent": "ZONATA-Storage/1.0"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                lat = (time.perf_counter() - t0) * 1000.0
                return ProviderResult(
                    status=PortStatus.OK,
                    provider=self.provider_name,
                    provider_ref=f"s3_ping_{resp.status}",
                    sandbox=False,
                    latency_ms=lat,
                    cost=0.0,
                    metadata={"endpoint": self.endpoint, "http_status": resp.status}
                )
        except urllib.error.HTTPError as e:
            lat = (time.perf_counter() - t0) * 1000.0
            if e.code in (200, 403, 404):
                return ProviderResult(
                    status=PortStatus.OK,
                    provider=self.provider_name,
                    provider_ref=f"s3_ping_{e.code}",
                    sandbox=False,
                    latency_ms=lat,
                    cost=0.0,
                    metadata={"endpoint": self.endpoint, "http_status": e.code}
                )
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=f"HTTP {e.code}: {e.reason}"
            )
        except Exception as e:
            lat = (time.perf_counter() - t0) * 1000.0
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=str(e)
            )

    def put(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream"
    ) -> ProviderResult:
        """Stores object and enforces Reality Ladder: reads back and validates SHA-256."""
        t0 = time.perf_counter()
        expected_sha = hashlib.sha256(data).hexdigest()
        target_url = self._url(bucket, key)

        try:
            # 1. HTTP PUT upload
            put_headers = self._signed_headers(
                "PUT",
                target_url,
                expected_sha,
                {
                    "Content-Type": content_type,
                    "Content-Length": str(len(data)),
                    "x-amz-content-sha256": expected_sha,
                },
            )
            req = urllib.request.Request(
                target_url,
                data=data,
                headers=put_headers,
                method="PUT"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                etag = (resp.headers.get("ETag") or "").strip('"')

            # 2. Reality Ladder: Real read-back verification
            empty_sha = hashlib.sha256(b"").hexdigest()
            read_req = urllib.request.Request(
                target_url,
                headers=self._signed_headers("GET", target_url, empty_sha),
                method="GET",
            )
            with urllib.request.urlopen(read_req, timeout=10) as read_resp:
                read_back_data = read_resp.read()
                read_back_etag = (read_resp.headers.get("ETag") or "").strip('"')

            # 3. Checksum verification
            actual_sha = hashlib.sha256(read_back_data).hexdigest()
            if actual_sha != expected_sha:
                lat = (time.perf_counter() - t0) * 1000.0
                return ProviderResult(
                    status=PortStatus.FAILED,
                    provider=self.provider_name,
                    provider_ref=None,
                    latency_ms=lat,
                    error=f"Integrity check failed: expected {expected_sha}, got {actual_sha}"
                )

            lat = (time.perf_counter() - t0) * 1000.0
            ref = read_back_etag or etag or f"sha256_{expected_sha[:16]}"
            return ProviderResult(
                status=PortStatus.OK,
                provider=self.provider_name,
                provider_ref=ref,
                sandbox=False,
                latency_ms=lat,
                cost=0.0,
                metadata={
                    "bucket": bucket,
                    "key": key,
                    "size_bytes": len(data),
                    "sha256": actual_sha,
                    "etag": ref,
                    "stored": True
                }
            )
        except Exception as e:
            lat = (time.perf_counter() - t0) * 1000.0
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=f"S3 PUT failure: {str(e)}"
            )

    def get(self, bucket: str, key: str) -> Tuple[ProviderResult, Optional[bytes]]:
        t0 = time.perf_counter()
        target_url = self._url(bucket, key)
        try:
            req = urllib.request.Request(target_url, method="GET")
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
                etag = (resp.headers.get("ETag") or "").strip('"')
                ct = resp.headers.get("Content-Type", "application/octet-stream")

            digest = hashlib.sha256(data).hexdigest()
            lat = (time.perf_counter() - t0) * 1000.0
            ref = etag or f"sha256_{digest[:16]}"
            res = ProviderResult(
                status=PortStatus.OK,
                provider=self.provider_name,
                provider_ref=ref,
                sandbox=False,
                latency_ms=lat,
                cost=0.0,
                metadata={"size_bytes": len(data), "sha256": digest, "content_type": ct}
            )
            return res, data
        except urllib.error.HTTPError as e:
            lat = (time.perf_counter() - t0) * 1000.0
            st = PortStatus.FAILED
            res = ProviderResult(
                status=st,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=f"HTTP {e.code}: {e.reason}"
            )
            return res, None
        except Exception as e:
            lat = (time.perf_counter() - t0) * 1000.0
            res = ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=str(e)
            )
            return res, None

    def head(self, bucket: str, key: str) -> ProviderResult:
        t0 = time.perf_counter()
        target_url = self._url(bucket, key)
        try:
            req = urllib.request.Request(target_url, method="HEAD")
            with urllib.request.urlopen(req, timeout=5) as resp:
                etag = (resp.headers.get("ETag") or "").strip('"')
                clen = int(resp.headers.get("Content-Length", 0))
                ct = resp.headers.get("Content-Type", "")

            lat = (time.perf_counter() - t0) * 1000.0
            return ProviderResult(
                status=PortStatus.OK,
                provider=self.provider_name,
                provider_ref=etag or f"head_{bucket}_{key}",
                sandbox=False,
                latency_ms=lat,
                cost=0.0,
                metadata={"content_length": clen, "content_type": ct, "etag": etag}
            )
        except Exception as e:
            lat = (time.perf_counter() - t0) * 1000.0
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=str(e)
            )

    def delete(self, bucket: str, key: str) -> ProviderResult:
        t0 = time.perf_counter()
        target_url = self._url(bucket, key)
        try:
            req = urllib.request.Request(target_url, method="DELETE")
            with urllib.request.urlopen(req, timeout=5) as resp:
                status_code = resp.status

            lat = (time.perf_counter() - t0) * 1000.0
            return ProviderResult(
                status=PortStatus.OK,
                provider=self.provider_name,
                provider_ref=f"del_{status_code}",
                sandbox=False,
                latency_ms=lat,
                cost=0.0,
                metadata={"bucket": bucket, "key": key, "deleted": True}
            )
        except Exception as e:
            lat = (time.perf_counter() - t0) * 1000.0
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=str(e)
            )

    def list(self, bucket: str, prefix: str = "") -> Tuple[ProviderResult, List[Dict[str, Any]]]:
        t0 = time.perf_counter()
        qs = f"?prefix={urllib.parse.quote(prefix)}" if prefix else ""
        target_url = f"{self._url(bucket)}{qs}"
        try:
            req = urllib.request.Request(target_url, method="GET")
            with urllib.request.urlopen(req, timeout=10) as resp:
                content = resp.read()

            items: List[Dict[str, Any]] = []
            try:
                root = ET.fromstring(content)
                # Parse standard S3 ListBucketResult XML
                ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"} if "http://" in content.decode("utf-8", "ignore") else {}
                contents = root.findall(".//Contents") or root.findall(".//s3:Contents", ns)
                for item in contents:
                    k = (item.find("Key") or item.find("s3:Key", ns))
                    s = (item.find("Size") or item.find("s3:Size", ns))
                    e = (item.find("ETag") or item.find("s3:ETag", ns))
                    if k is not None and k.text:
                        items.append({
                            "key": k.text,
                            "size": int(s.text) if s is not None and s.text else 0,
                            "etag": (e.text or "").strip('"') if e is not None else ""
                        })
            except Exception:
                # If SeaweedFS returns JSON or simple listing
                pass

            lat = (time.perf_counter() - t0) * 1000.0
            res = ProviderResult(
                status=PortStatus.OK,
                provider=self.provider_name,
                provider_ref=f"list_{bucket}_{len(items)}",
                sandbox=False,
                latency_ms=lat,
                cost=0.0,
                metadata={"count": len(items), "prefix": prefix}
            )
            return res, items
        except Exception as e:
            lat = (time.perf_counter() - t0) * 1000.0
            res = ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                latency_ms=lat,
                error=str(e)
            )
            return res, []


class NotConfiguredStorageProvider(StoragePort):
    def __init__(self, reason: str = "S3_ENDPOINT not configured in environment"):
        super().__init__(provider_name="not_configured", sandbox=False)
        self.reason = reason

    def probe(self) -> ProviderResult:
        return NotConfiguredProvider("storage", self.reason).probe()

    def put(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> ProviderResult:
        return self.probe()

    def get(self, bucket: str, key: str) -> Tuple[ProviderResult, Optional[bytes]]:
        return self.probe(), None

    def head(self, bucket: str, key: str) -> ProviderResult:
        return self.probe()

    def delete(self, bucket: str, key: str) -> ProviderResult:
        return self.probe()

    def list(self, bucket: str, prefix: str = "") -> Tuple[ProviderResult, List[Dict[str, Any]]]:
        return self.probe(), []


class SandboxStorageProvider(StoragePort):
    """In-memory simulation active only when ZONATA_TEST_MODE=1."""
    _store: Dict[str, Dict[str, Any]] = {}

    def __init__(self):
        super().__init__(provider_name="sandbox_storage", sandbox=True)
        self._store = SandboxStorageProvider._store

    def _is_test(self) -> bool:
        return os.environ.get("ZONATA_TEST_MODE") == "1" or os.environ.get("APP_ENV") in ("test", "testing")

    def probe(self) -> ProviderResult:
        if not self._is_test():
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                error="Sandbox rejected in non-test mode"
            )
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=f"sandbox_store_{len(self._store)}",
            sandbox=True,
            latency_ms=0.1,
            cost=0.0,
            metadata={"items_count": len(self._store)}
        )

    def put(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> ProviderResult:
        if not self._is_test():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Sandbox rejected")
        full_key = validate_relative_key(bucket, key)
        digest = hashlib.sha256(data).hexdigest()
        self._store[full_key] = {
            "data": data,
            "sha256": digest,
            "size": len(data),
            "content_type": content_type,
            "etag": f"sandbox_etag_{digest[:12]}"
        }
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=self._store[full_key]["etag"],
            sandbox=True,
            latency_ms=0.2,
            cost=0.0,
            metadata={"bucket": bucket, "key": key, "sha256": digest, "size_bytes": len(data)}
        )

    def get(self, bucket: str, key: str) -> Tuple[ProviderResult, Optional[bytes]]:
        if not self._is_test():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Sandbox rejected"), None
        full_key = validate_relative_key(bucket, key)
        if full_key not in self._store:
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                error=f"Key not found: {full_key}"
            ), None
        item = self._store[full_key]
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=item["etag"],
            sandbox=True,
            latency_ms=0.1,
            cost=0.0,
            metadata={"sha256": item["sha256"], "size_bytes": item["size"]}
        ), item["data"]

    def head(self, bucket: str, key: str) -> ProviderResult:
        if not self._is_test():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Sandbox rejected")
        full_key = validate_relative_key(bucket, key)
        if full_key not in self._store:
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Not found")
        item = self._store[full_key]
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=item["etag"],
            sandbox=True,
            latency_ms=0.1,
            metadata={"content_length": item["size"]}
        )

    def delete(self, bucket: str, key: str) -> ProviderResult:
        if not self._is_test():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Sandbox rejected")
        full_key = validate_relative_key(bucket, key)
        self._store.pop(full_key, None)
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=f"del_{key}",
            sandbox=True,
            latency_ms=0.1,
            metadata={"deleted": True}
        )

    def list(self, bucket: str, prefix: str = "") -> Tuple[ProviderResult, List[Dict[str, Any]]]:
        if not self._is_test():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Sandbox rejected"), []
        match = []
        for k, v in self._store.items():
            if k.startswith(f"{bucket}/{prefix}"):
                obj_key = k[len(bucket) + 1:]
                match.append({"key": obj_key, "size": v["size"], "etag": v["etag"]})
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=f"list_{len(match)}",
            sandbox=True,
            latency_ms=0.1,
            metadata={"count": len(match)}
        ), match


class LocalStorageProvider(StoragePort):
    """Filesystem storage adapter for dev/local testing with strict safe-join confinement.

    Refuses with ``NOT_CONFIGURED`` when ``APP_ENV`` / ``ZONATA_ENV`` is
    ``staging`` or ``production`` unless ``ZONATA_ALLOW_LOCAL_STORAGE_DEV=1``.
    """

    def __init__(self, root_dir: Optional[str] = None):
        self.root_dir = pathlib.Path(
            root_dir or os.environ.get("ZONATA_LOCAL_STORAGE_DIR") or os.path.join(".", "storage", "objects")
        )
        super().__init__(provider_name="local_fs", sandbox=False)

    def _allowed_in_env(self) -> bool:
        app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
        if app_env in ("staging", "production", "prod"):
            return os.environ.get("ZONATA_ALLOW_LOCAL_STORAGE_DEV") == "1"
        return True

    def _resolve_target(self, bucket: str, key: str) -> pathlib.Path:
        clean_bucket = validate_single_segment(bucket, label="bucket")
        clean_key = validate_relative_key(key)
        parts = clean_key.split("/")
        # Route strictly through safe_tenant_join using tenant segment (parts[0] if prefixed, else clean_bucket)
        if len(parts) >= 2:
            return safe_tenant_join(self.root_dir / clean_bucket, parts[0], *parts[1:])
        return safe_tenant_join(self.root_dir, clean_bucket, parts[0])

    def probe(self) -> ProviderResult:
        if not self._allowed_in_env():
            return NotConfiguredProvider("storage", "Local storage disabled on staging/production").probe()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        return ProviderResult(
            status=PortStatus.OK,
            provider=self.provider_name,
            provider_ref=str(self.root_dir.resolve()),
            sandbox=False,
            latency_ms=0.1,
            cost=0.0,
            metadata={"root": str(self.root_dir.resolve())},
        )

    def put(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> ProviderResult:
        if not self._allowed_in_env():
            return NotConfiguredProvider("storage", "Local storage disabled on staging/production").probe()
        t0 = time.perf_counter()
        target = self._resolve_target(bucket, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        expected_sha = hashlib.sha256(data).hexdigest()
        target.write_bytes(data)
        read_back = target.read_bytes()
        actual_sha = hashlib.sha256(read_back).hexdigest()
        if actual_sha != expected_sha:
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                error=f"Integrity mismatch: {expected_sha} != {actual_sha}",
            )
        lat = (time.perf_counter() - t0) * 1000.0
        return ProviderResult(
            status=PortStatus.OK,
            provider=self.provider_name,
            provider_ref=f"local_{expected_sha[:16]}",
            sandbox=False,
            latency_ms=lat,
            cost=0.0,
            metadata={
                "bucket": bucket,
                "key": key,
                "sha256": actual_sha,
                "size_bytes": len(read_back),
                "stored": True,
            },
        )

    def get(self, bucket: str, key: str) -> Tuple[ProviderResult, Optional[bytes]]:
        if not self._allowed_in_env():
            return NotConfiguredProvider("storage", "Local storage disabled on staging/production").probe(), None
        t0 = time.perf_counter()
        target = self._resolve_target(bucket, key)
        if not target.is_file():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error=f"Not found: {key}"), None
        data = target.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        return ProviderResult(
            status=PortStatus.OK,
            provider=self.provider_name,
            provider_ref=f"local_{digest[:16]}",
            sandbox=False,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            metadata={"sha256": digest, "size_bytes": len(data)},
        ), data

    def head(self, bucket: str, key: str) -> ProviderResult:
        if not self._allowed_in_env():
            return NotConfiguredProvider("storage", "Local storage disabled on staging/production").probe()
        target = self._resolve_target(bucket, key)
        if not target.is_file():
            return ProviderResult(status=PortStatus.FAILED, provider=self.provider_name, error="Not found")
        return ProviderResult(
            status=PortStatus.OK,
            provider=self.provider_name,
            provider_ref=f"local_{target.name}",
            sandbox=False,
            metadata={"content_length": target.stat().st_size},
        )

    def delete(self, bucket: str, key: str) -> ProviderResult:
        if not self._allowed_in_env():
            return NotConfiguredProvider("storage", "Local storage disabled on staging/production").probe()
        target = self._resolve_target(bucket, key)
        if target.exists():
            target.unlink()
        return ProviderResult(status=PortStatus.OK, provider=self.provider_name, provider_ref="deleted", metadata={"deleted": True})

    def list(self, bucket: str, prefix: str = "") -> Tuple[ProviderResult, List[Dict[str, Any]]]:
        if not self._allowed_in_env():
            return NotConfiguredProvider("storage", "Local storage disabled on staging/production").probe(), []
        clean_bucket = validate_single_segment(bucket, label="bucket")
        bucket_dir = safe_tenant_join(self.root_dir, clean_bucket, "__list__").parent
        if not bucket_dir.exists():
            return ProviderResult(status=PortStatus.OK, provider=self.provider_name, provider_ref="list_0", metadata={"count": 0}), []
        items: List[Dict[str, Any]] = []
        clean_prefix = validate_relative_key(prefix) if prefix else ""
        for p in bucket_dir.rglob("*"):
            if p.is_file() and not p.is_symlink():
                rel = p.relative_to(bucket_dir).as_posix()
                if not clean_prefix or rel.startswith(clean_prefix):
                    items.append({"key": rel, "size": p.stat().st_size, "etag": f"local_{p.stat().st_size}"})
        return ProviderResult(status=PortStatus.OK, provider=self.provider_name, provider_ref=f"list_{len(items)}", metadata={"count": len(items)}), items


def resolve_storage_provider() -> StoragePort:
    """Resolve active storage provider based on environment and truth invariants."""
    s3_endpoint = (os.environ.get("S3_ENDPOINT") or os.environ.get("R2_ENDPOINT") or "").strip()
    if s3_endpoint:
        return SeaweedFSS3Provider(s3_endpoint)
    app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
    is_staging_or_prod = app_env in ("staging", "production", "prod")
    backend = (os.environ.get("ZONATA_STORAGE_BACKEND") or os.environ.get("STORAGE_BACKEND") or "").strip().lower()
    if backend == "local":
        if is_staging_or_prod and os.environ.get("ZONATA_ALLOW_LOCAL_STORAGE_DEV") != "1":
            return NotConfiguredStorageProvider("Local storage is refused on staging/production; configure S3/R2")
        return LocalStorageProvider()
    if is_staging_or_prod:
        return NotConfiguredStorageProvider("S3_ENDPOINT / R2_ENDPOINT not configured for staging/production")
    is_test = os.environ.get("ZONATA_TEST_MODE") == "1" or app_env in ("test", "testing")
    if is_test:
        return SandboxStorageProvider()
    return NotConfiguredStorageProvider()
