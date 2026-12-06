"""Final Phase 4 — AI CEO research must cite every finding."""

from __future__ import annotations

import unittest

from core.ceo_research import ResearchError, build_research_brief

LIVE = {
    "source_id": "src-1",
    "title": "Market report",
    "url": "https://example.com/report",
    "publisher": "Example Research",
    "checked_on": "2026-12-05",
    "data_class": "LIVE_WEB",
}
SYNTH = {
    "source_id": "src-2",
    "title": "Synthetic benchmark",
    "publisher": "Test rig",
    "checked_on": "2026-12-05",
    "data_class": "SYNTHETIC_TEST",
}


class ResearchBriefTest(unittest.TestCase):
    def test_uncited_finding_is_refused(self):
        with self.assertRaises(ResearchError) as ctx:
            build_research_brief("Should we enter?", [LIVE], [{"finding": "Yes"}])
        self.assertEqual(ctx.exception.code, "UNCITED_FINDING")

    def test_unknown_source_is_refused(self):
        with self.assertRaises(ResearchError) as ctx:
            build_research_brief(
                "Question",
                [LIVE],
                [{"finding": "Claim", "evidence": [{"source_id": "src-x", "quote": "q"}]}],
            )
        self.assertEqual(ctx.exception.code, "UNKNOWN_SOURCE")

    def test_live_source_needs_a_url(self):
        broken = dict(LIVE, url="")
        with self.assertRaises(ResearchError) as ctx:
            build_research_brief("Question", [broken], [])
        self.assertEqual(ctx.exception.code, "SOURCE_URL_REQUIRED")

    def test_two_live_sources_give_high_confidence(self):
        brief = build_research_brief(
            "Should we enter the market?",
            [LIVE, dict(LIVE, source_id="src-3", title="Second report")],
            [
                {
                    "finding": "Demand is growing",
                    "evidence": [
                        {"source_id": "src-1", "quote": "Demand rose 12%"},
                        {"source_id": "src-3", "quote": "Growth continued"},
                    ],
                }
            ],
            as_of=100.0,
        )
        self.assertEqual(brief["confidence"], "HIGH")
        self.assertEqual(brief["data_class"], "LIVE_WEB")
        self.assertEqual(brief["cited_sources"], ["src-1", "src-3"])
        self.assertEqual(brief["as_of"], 100.0)
        self.assertIn("Live sources", brief["disclosure"])

    def test_synthetic_sources_are_disclosed(self):
        brief = build_research_brief(
            "Question",
            [SYNTH],
            [{"finding": "A test claim", "evidence": [{"source_id": "src-2", "quote": "q"}]}],
        )
        self.assertEqual(brief["confidence"], "MEDIUM")
        self.assertEqual(brief["data_class"], "SYNTHETIC_TEST")
        self.assertIn("not live", brief["disclosure"])


if __name__ == "__main__":
    unittest.main()
