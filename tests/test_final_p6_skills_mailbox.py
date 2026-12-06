"""Final Phase 6 — skill radar licence gate and mailbox port."""

from __future__ import annotations

import unittest

from core.skill_radar import SkillRadarError, adopt, scan
from core.mailbox_port import InMemoryMailboxPort


class SkillRadarTest(unittest.TestCase):
    def test_missing_licence_is_refused(self):
        with self.assertRaises(SkillRadarError) as ctx:
            scan([{"name": "mystery", "source_url": "https://example.com"}])
        self.assertEqual(ctx.exception.code, "LICENCE_REQUIRED")

    def test_copyleft_is_review_not_auto_adopt(self):
        result = scan([
            {"name": "helper", "version": "1.0.0", "licence": "MIT", "source_url": "https://a"},
            {"name": "copyleft", "version": "1.0.0", "licence": "AGPL-3.0", "source_url": "https://b"},
        ])
        self.assertEqual(result["adopt"], 1)
        decisions = {c["name"]: c["decision"] for c in result["candidates"]}
        self.assertEqual(decisions["helper"], "ADOPT")
        self.assertEqual(decisions["copyleft"], "REVIEW")

    def test_install_requires_owner_approval(self):
        result = scan([{"name": "helper", "version": "1.0.0", "licence": "MIT", "source_url": "https://a"}])
        candidate = result["candidates"][0]
        with self.assertRaises(SkillRadarError) as ctx:
            adopt(candidate, owner_approved=False)
        self.assertEqual(ctx.exception.code, "OWNER_APPROVAL_REQUIRED")
        installed = adopt(candidate, owner_approved=True)
        self.assertEqual(installed["status"], "ADOPTED")

    def test_duplicate_candidate_is_review(self):
        item = {"name": "dup", "version": "1.0.0", "licence": "MIT", "source_url": "https://a"}
        result = scan([item, dict(item)])
        self.assertEqual([c["decision"] for c in result["candidates"]], ["REVIEW", "REVIEW"])


class MailboxPortTest(unittest.TestCase):
    def test_send_list_read_and_isolation(self):
        box = InMemoryMailboxPort()
        sent = box.send("tnt_a", {"to": "ceo@example.com", "subject": "Hello", "body": "Hi"})
        self.assertTrue(sent["message_id"])
        self.assertEqual(len(box.list("tnt_a")), 1)
        self.assertEqual(box.list("tnt_b"), [])
        self.assertIsNone(box.read("tnt_b", sent["message_id"]))
        self.assertTrue(box.mark_read("tnt_a", sent["message_id"]))
        self.assertEqual(box.list("tnt_a", unread_only=True), [])

    def test_message_needs_to_and_subject(self):
        box = InMemoryMailboxPort()
        with self.assertRaises(ValueError):
            box.send("tnt_a", {"subject": "No recipient"})
        with self.assertRaises(ValueError):
            box.send("tnt_a", {"to": "x@example.com"})


if __name__ == "__main__":
    unittest.main()
