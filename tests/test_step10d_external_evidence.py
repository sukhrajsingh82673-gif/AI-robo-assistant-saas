import datetime

from core.readiness.external_evidence import (
    REQUIRED_EVIDENCE,
    render_evidence_index,
    validate_external_evidence,
)


def _row(evidence_id, status="SUPPLIED", owner="Owner", supplied="2026-01-01", expires="2030-01-01", ref="artifact"):
    return (
        f"| {evidence_id} | Evidence | {owner} | {status} | {supplied} | {expires} | {ref} |"
    )


def _write(tmp_path, rows):
    path = tmp_path / "EXTERNAL_EVIDENCE_INDEX.md"
    path.write_text(
        "\n".join(
            [
                "| ID | Evidence | Owner role | Status | Supplied date | Expires | Reference |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                *rows,
            ]
        ),
        encoding="utf-8",
    )
    return path


def test_default_index_fails_closed(tmp_path):
    path = tmp_path / "index.md"
    path.write_text(render_evidence_index(), encoding="utf-8")
    result = validate_external_evidence(path)
    assert result["status"] == "FAIL"
    assert len(result["blockers"]) == len(REQUIRED_EVIDENCE)


def test_supplied_and_unexpired_evidence_passes(tmp_path):
    path = _write(tmp_path, [_row(i) for i in REQUIRED_EVIDENCE])
    result = validate_external_evidence(path, as_of=datetime.date(2026, 6, 1))
    assert result["status"] == "PASS", result["blockers"]
    assert result["supplied_count"] == len(REQUIRED_EVIDENCE)


def test_expired_missing_owner_and_future_date_fail(tmp_path):
    rows = [_row(i) for i in REQUIRED_EVIDENCE]
    rows[0] = _row("EV-01", expires="2020-01-01")
    rows[1] = _row("EV-02", owner="-")
    rows[2] = _row("EV-03", supplied="2030-01-01")
    rows[3] = _row("EV-04", status="NOT_SUPPLIED")
    path = _write(tmp_path, rows)
    result = validate_external_evidence(path, as_of=datetime.date(2026, 6, 1))
    assert result["status"] == "FAIL"
    joined = " ".join(result["blockers"])
    assert "EV-01" in joined and "expired" in joined
    assert "EV-02" in joined and "owner" in joined
    assert "EV-03" in joined and "future" in joined
    assert "EV-04" in joined and "NOT_SUPPLIED" in joined


def test_missing_file_and_unknown_ids(tmp_path):
    missing = validate_external_evidence(tmp_path / "nope.md")
    assert missing["status"] == "FAIL"
    rows = [_row(i) for i in REQUIRED_EVIDENCE] + [_row("EV-99")]
    path = _write(tmp_path, rows)
    result = validate_external_evidence(path, as_of=datetime.date(2026, 6, 1))
    assert result["status"] == "PASS"
    assert result["warnings"]
