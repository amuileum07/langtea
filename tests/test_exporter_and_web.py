"""Integration tests for Repository, Anki Exporter, CLI, and Local Web Studio API."""

from __future__ import annotations

import base64
import io
import json
import wave
from pathlib import Path

import numpy as np
import pytest

from src.cli import main as cli_main
from src.config import AppConfig
from src.exporter import export_anki_file
from src.repository import GuardViolationError, StudyRepository
from src.schemas import ChunkDocument, ChunkItem
from src.web import StudioApp


def _make_wav_base64() -> str:
    buf = io.BytesIO()
    samples = np.zeros(8000, dtype="<i2").tobytes()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(samples)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_repository_blocks_pii_and_exports_anki(tmp_path: Path) -> None:
    cfg = AppConfig.load(tmp_path)
    repo = StudyRepository(cfg.paths)
    repo.write_blocklist_raw("SecretUniversity\n")

    bad_doc = ChunkDocument(
        date="2026-12-02",
        week=1,
        topic="My Day",
        tags=["daily"],
        chunks=[
            ChunkItem(
                chunk="keep track of",
                meaning="monitor progress",
                meaning_ko="기록하다",
                example="I keep track of classes at SecretUniversity.",
                drill_past="I kept track of notes.",
                drill_question="How do you keep track of study hours?",
            )
        ],
    )
    with pytest.raises(GuardViolationError):
        repo.save_chunk_document(bad_doc)

    good_doc = ChunkDocument(
        date="2026-12-02",
        week=1,
        topic="Habit Tracking",
        tags=["habits"],
        chunks=[
            ChunkItem(
                chunk="keep track of",
                meaning="monitor progress over time",
                meaning_ko="꾸준히 기록하다",
                example="A notebook helps me keep track of daily reading, step by step.",
                drill_past="She kept track of her expenses in a spreadsheet.",
                drill_question="How do you keep track of long projects?",
            )
        ],
    )
    saved = repo.save_chunk_document(good_doc)
    assert saved.is_file()

    anki_path, count = export_anki_file([good_doc], cfg.paths.exports_dir, week=1)
    assert count == 1
    tsv_text = anki_path.read_text(encoding="utf-8")
    assert "#separator:tab" in tsv_text
    assert "keep track of" in tsv_text


def test_web_studio_end_to_end_router(tmp_path: Path) -> None:
    cfg = AppConfig.load(tmp_path)
    app = StudioApp(cfg)

    # 1. Static HTML & CSS served with clean product guide & Chan's Log styling
    home = app.dispatch("GET", "/")
    assert home.status == 200
    home_html = home.body.decode("utf-8")
    assert "영어 표현 노트, LangTea" in home_html
    assert "1. 청크장" in home_html
    assert "2. 청크 추가" in home_html
    assert "공개 vs 비공개 완전 분리" not in home_html

    css = app.dispatch("GET", "/style.css")
    assert css.status == 200
    assert "#161616" in css.body.decode("utf-8")

    # 2. Preview extraction via offline heuristic engine
    preview_resp = app.dispatch(
        "POST",
        "/api/extract/preview",
        json.dumps(
            {
                "source": (
                    "It is easy to lose focus when notifications distract your morning routine."
                ),
                "week": 1,
                "count": 3,
                "topic": "Morning Focus",
                "tags": "focus,routine",
                "engine": "heuristic",
            }
        ).encode("utf-8"),
    )
    assert preview_resp.status == 200
    preview = json.loads(preview_resp.body.decode("utf-8"))
    assert preview["guard_report"]["passed"] is True
    assert len(preview["doc"]["chunks"]) == 3

    # 3. Save clean preview to study/
    save_resp = app.dispatch(
        "POST",
        "/api/decks/save",
        json.dumps({"doc": preview["doc"], "source_text": preview["source_text"]}).encode("utf-8"),
    )
    assert save_resp.status == 200
    assert json.loads(save_resp.body.decode("utf-8"))["saved"] is True

    # 4. Reject tainted save with HTTP 422
    tainted_doc = preview["doc"]
    tainted_doc["chunks"][0]["example"] = "Email me at leak@example.com right away."
    bad_resp = app.dispatch(
        "POST",
        "/api/decks/save",
        json.dumps({"doc": tainted_doc}).encode("utf-8"),
    )
    assert bad_resp.status == 422

    # 5. Private WAV transcription & PII-redacted bundle generation
    stt_resp = app.dispatch(
        "POST",
        "/api/transcribe",
        json.dumps(
            {
                "wav_base64": _make_wav_base64(),
                "date": preview["doc"]["date"],
                "kind": "retelling",
                "engine": "heuristic",
            }
        ).encode("utf-8"),
    )
    assert stt_resp.status == 200
    stt_res = json.loads(stt_resp.body.decode("utf-8"))
    assert stt_res["transcript"]["visibility"] == "private"
    assert not any(cfg.paths.study_dir.rglob("*retelling*"))

    bundle_resp = app.dispatch(
        "POST",
        "/api/export/bundle",
        json.dumps({"date": preview["doc"]["date"]}).encode("utf-8"),
    )
    assert bundle_resp.status == 200
    bundle_res = json.loads(bundle_resp.body.decode("utf-8"))
    assert "Evening FSI Speaking Review Bundle" in bundle_res["bundle_text"]

    anki_save_resp = app.dispatch(
        "POST",
        "/api/export/anki-save",
        json.dumps({"week": 1}).encode("utf-8"),
    )
    assert anki_save_resp.status == 200
    assert json.loads(anki_save_resp.body.decode("utf-8"))["card_count"] == 3

    # 6. CLI check command passes on workspace
    assert cli_main(["check"]) == 0


def test_builtin_basic_conversation_curriculum_and_pace_scaling() -> None:
    cfg = AppConfig.load()
    repo = StudyRepository(cfg.paths)
    docs = [doc for _, doc in repo.load_chunk_documents(deck="basic-conversation")]
    assert len(docs) == 28
    assert sum(len(d.chunks) for d in docs) == 140

    from src.curriculum import build_paced_curriculum

    # Standard: 5/day -> 28 days, 4 weeks
    std_plan = build_paced_curriculum(docs, daily_chunks=5)
    assert std_plan["total_days"] == 28
    assert std_plan["total_weeks"] == 4

    # Easy (longer duration): 3/day -> 47 days, 7 weeks
    easy_plan = build_paced_curriculum(docs, daily_chunks=3)
    assert easy_plan["total_days"] == 47
    assert easy_plan["total_weeks"] == 7

    # Fast (shorter duration): 10/day -> 14 days, 2 weeks
    fast_plan = build_paced_curriculum(docs, daily_chunks=10, learned_chunks={"sleep in"})
    assert fast_plan["total_days"] == 14
    assert fast_plan["total_weeks"] == 2
    assert fast_plan["learned_chunks"] == 1
