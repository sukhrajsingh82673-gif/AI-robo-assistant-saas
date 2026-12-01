"""Step 10H guard: the OSS register must track the pinned runtime dependency versions."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = ROOT / "requirements.txt"
REGISTER = ROOT / "docs" / "reports" / "OSS_REGISTER.md"

PIN_RE = re.compile(r"^([A-Za-z0-9_.\-]+)==([0-9][^\s\\]*)", re.MULTILINE)
REGISTER_RE = re.compile(r"\|\s*\*\*([A-Za-z0-9_.\-]+)\*\*\s*\|\s*`([^`]+)`")


def _requirement_pins(path: Path = REQUIREMENTS) -> dict:
    text = path.read_text(encoding="utf-8")
    return {m.group(1).lower(): m.group(2) for m in PIN_RE.finditer(text)}


def _register_versions(path: Path = REGISTER) -> dict:
    text = path.read_text(encoding="utf-8")
    return {m.group(1).lower(): m.group(2) for m in REGISTER_RE.finditer(text)}


def test_oss_register_matches_requirement_pins():
    pins = _requirement_pins()
    register = _register_versions()
    for package in ("numpy", "pandas", "psycopg2-binary"):
        assert package in register, f"{package} missing from OSS_REGISTER.md"
        assert register[package] == pins[package], (
            f"{package} register version {register[package]!r} != requirements pin {pins[package]!r}"
        )
