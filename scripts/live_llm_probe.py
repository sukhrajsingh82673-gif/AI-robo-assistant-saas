#!/usr/bin/env python3
"""Run a live LLM inference probe and write a proof artifact.

Without a configured provider the artifact records ``UNVERIFIED``; it never
invents a successful call.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.llm.live_probe import run_live_probe


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Live LLM proof probe")
    parser.add_argument("--provider", help="override provider (e.g. openai, anthropic, google)")
    parser.add_argument("--model", help="override model id")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument(
        "--out",
        default=str(ROOT / "docs" / "reports" / "LIVE_LLM_PROOF.json"),
        help="artifact path",
    )
    args = parser.parse_args(argv)

    result = run_live_probe(provider=args.provider, model=args.model, timeout=args.timeout)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(
        {key: result.get(key) for key in ("status", "provider", "model", "latency_ms", "reason", "detail")},
        sort_keys=True,
    ))
    return 0 if result["status"] in ("VERIFIED", "UNVERIFIED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
