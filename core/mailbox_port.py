"""Mailbox port.

A narrow mailbox interface so the product can send and read mail through any
provider. The in-memory implementation is for tests and local runs; a real
provider stays `NOT_CONFIGURED` until credentials exist.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional, Protocol


class MailboxNotConfigured(Exception):
    pass


class MailboxPort(Protocol):
    def send(self, tenant_id: str, message: Dict[str, Any]) -> Dict[str, Any]: ...
    def list(self, tenant_id: str, unread_only: bool = False) -> List[Dict[str, Any]]: ...
    def read(self, tenant_id: str, message_id: str) -> Optional[Dict[str, Any]]: ...
    def mark_read(self, tenant_id: str, message_id: str) -> bool: ...


class InMemoryMailboxPort:
    """Deterministic mailbox used by tests; not a real provider."""

    def __init__(self):
        self._messages: Dict[str, Dict[str, Any]] = {}

    def send(self, tenant_id: str, message: Dict[str, Any]) -> Dict[str, Any]:
        if not tenant_id:
            raise ValueError("tenant_id is required")
        to = str(message.get("to") or "").strip()
        subject = str(message.get("subject") or "").strip()
        body = str(message.get("body") or "")
        if not to or not subject:
            raise ValueError("message needs to and subject")
        mid = f"msg_{uuid.uuid4().hex[:12]}"
        record = {
            "message_id": mid,
            "tenant_id": tenant_id,
            "to": to,
            "from": str(message.get("from") or ""),
            "subject": subject,
            "body": body,
            "read": False,
            "created_at": time.time(),
        }
        self._messages[mid] = record
        return dict(record)

    def list(self, tenant_id: str, unread_only: bool = False) -> List[Dict[str, Any]]:
        rows = [m for m in self._messages.values() if m["tenant_id"] == tenant_id]
        if unread_only:
            rows = [m for m in rows if not m["read"]]
        return sorted((dict(m) for m in rows), key=lambda m: m["created_at"])

    def read(self, tenant_id: str, message_id: str) -> Optional[Dict[str, Any]]:
        message = self._messages.get(message_id)
        if not message or message["tenant_id"] != tenant_id:
            return None
        return dict(message)

    def mark_read(self, tenant_id: str, message_id: str) -> bool:
        message = self._messages.get(message_id)
        if not message or message["tenant_id"] != tenant_id:
            return False
        message["read"] = True
        return True
