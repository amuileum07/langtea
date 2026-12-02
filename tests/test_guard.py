"""Tests for multi-layer PII and copyright guardrails."""

from __future__ import annotations

from pathlib import Path

from src.guard import (
    audit_markdown_file,
    check_copyright_overlap,
    scan_text_for_pii,
    scrub_text,
    validate_chunk_document,
)
from src.schemas import ChunkDocument, ChunkItem


def _make_clean_item() -> ChunkItem:
    return ChunkItem(
        chunk="carve out time",
        meaning="to intentionally set aside time in a busy schedule",
        meaning_ko="바쁜 와중에 시간을 따로 내다",
        example="Even on busy days, try to carve out time for quiet reading.",
        drill_past="She carved out time before dinner to review her notes.",
        drill_question="How do you carve out time for rest during exam week?",
    )


def test_pii_scanner_catches_identifiers_and_korean_particles() -> None:
    blocklist = ["홍길동", "UNIST"]

    r_email = scan_text_for_pii("Contact me at student@example.org tomorrow.", "loc", blocklist)
    assert not r_email.passed

    r_phone = scan_text_for_pii("Call 010-1234-5678 when you arrive.", "loc", blocklist)
    assert not r_phone.passed

    r_path = scan_text_for_pii(r"Saved in C:\Users\alice\Documents\secret.txt", "loc", blocklist)
    assert not r_path.passed

    r_url = scan_text_for_pii("Read https://nytimes.com/paid-article for more.", "loc", blocklist)
    assert not r_url.passed

    # Korean blocklist term with subject particle attached ('홍길동이')
    r_ko = scan_text_for_pii("어제 홍길동이 도서관에서 공부했다.", "loc", blocklist)
    assert not r_ko.passed

    # English blocklist term with word boundaries
    r_en = scan_text_for_pii("We met near the UNIST library.", "loc", blocklist)
    assert not r_en.passed


def test_copyright_guard_blocks_verbatim_source_lifts() -> None:
    source = (
        "Modern knowledge workers constantly get sidetracked by urgent slack pings "
        "during the middle of complex engineering sprints."
    )
    copied_item = ChunkItem(
        chunk="get sidetracked",
        meaning="lose focus",
        meaning_ko="주의가 분산되다",
        example=(
            "Modern knowledge workers constantly get sidetracked by urgent slack pings "
            "during the middle of complex engineering sprints."
        ),
        drill_past="I got sidetracked while tidying up my room.",
        drill_question="What makes you get sidetracked most often?",
    )
    report = check_copyright_overlap(copied_item, "chunk[1]", source_text=source)
    assert not report.passed
    assert any(f.category == "copyright" for f in report.findings)

    clean_doc = ChunkDocument(
        date="2026-12-02",
        week=1,
        topic="Focus Routine",
        tags=["focus"],
        chunks=[_make_clean_item()],
    )
    clean_report = validate_chunk_document(clean_doc, source_text=source, blocklist=["홍길동"])
    assert clean_report.passed


def test_audit_markdown_blocks_forbidden_frontmatter_and_transcripts(tmp_path: Path) -> None:
    leaked_md = tmp_path / "2026-12-02_leaked.md"
    leaked_md.write_text(
        "---\ndate: 2026-12-02\norigin_url: https://secret.example.com\n---\n\n"
        "### Transcript\nHello\n",
        encoding="utf-8",
    )
    report = audit_markdown_file(leaked_md)
    assert not report.passed
    categories = {f.category for f in report.findings}
    assert "copyright" in categories
    assert "path_leak" in categories


def test_scrub_text_redacts_pii_and_blocklist_for_cloud_bundle() -> None:
    raw = "Hi, I am 홍길동 (gildong@example.com, 010-9999-8888) studying at UNIST."
    scrubbed = scrub_text(raw, blocklist=["홍길동", "UNIST"])
    assert "홍길동" not in scrubbed
    assert "UNIST" not in scrubbed
    assert "gildong@example.com" not in scrubbed
    assert "010-9999-8888" not in scrubbed
    assert "[REDACTED_" in scrubbed
