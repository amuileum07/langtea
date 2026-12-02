"""Tests for LLM chunk parser, Markdown round-trip, VTT deduplication, and WAV audio loader."""

from __future__ import annotations

import io
import wave

import numpy as np

from src.audio import TARGET_SAMPLE_RATE, load_wav_bytes
from src.ingest import parse_subtitle_text
from src.parser import (
    parse_chunk_markdown,
    parse_llm_chunks,
    parse_transcript_markdown,
    render_chunk_markdown,
    render_transcript_markdown,
)
from src.schemas import ChunkDocument, ChunkItem, TranscriptDocument


def test_parse_llm_chunks_json_and_pipe_fallback() -> None:
    fenced_json = """
    Here are your chunks:
    ```json
    [
      {
        "chunk": "take a step back",
        "meaning": "pause to see the bigger picture",
        "meaning_ko": "한 걸음 물러서서 보다",
        "example": "Let us take a step back before changing the plan.",
        "drill_past": "I took a step back and simplified the schedule.",
        "drill_question": "When helps you take a step back during busy weeks?",
      }
    ]
    ```
    """
    items = parse_llm_chunks(fenced_json)
    assert len(items) == 1
    assert items[0].chunk == "take a step back"

    pipe_output = (
        "boil down to | have as the main factor | 결국 ~로 귀결되다 | "
        "It boils down to practice. | It boiled down to timing. | What does it boil down to?"
    )
    pipe_items = parse_llm_chunks(pipe_output)
    assert len(pipe_items) == 1
    assert pipe_items[0].chunk == "boil down to"

    think_wrapped = (
        "<think>Let me select a short phrase.</think>\n"
        '[{"chunk":"brush up on","meaning":"review","meaning_ko":"복습하다",'
        '"example":"I want to brush up on notes.","drill_past":"He brushed up on notes.",'
        '"drill_question":"What will you brush up on?"}]'
    )
    assert parse_llm_chunks(think_wrapped)[0].chunk == "brush up on"


def test_markdown_roundtrip_for_chunks_and_transcripts() -> None:
    doc = ChunkDocument(
        date="2026-12-02",
        week=2,
        topic="Clear Decisions",
        tags=["decision", "clarity"],
        chunks=[
            ChunkItem(
                chunk="narrow down the options",
                meaning="reduce possibilities",
                meaning_ko="선택지를 좁히다",
                example="We should narrow down the options today.",
                drill_past="They narrowed down the options quickly.",
                drill_question="How do you narrow down the options?",
            )
        ],
    )
    md = render_chunk_markdown(doc)
    restored = parse_chunk_markdown(md)
    assert restored.week == 2
    assert restored.topic == "Clear Decisions"
    assert len(restored.chunks) == 1
    assert restored.chunks[0].meaning_ko == "선택지를 좁히다"

    tr = TranscriptDocument(
        date="2026-12-02",
        kind="retelling",
        duration_sec=95.4,
        text="Today I practiced speaking aloud for two minutes.",
    )
    tr_md = render_transcript_markdown(tr)
    tr_restored = parse_transcript_markdown(tr_md)
    assert tr_restored.kind == "retelling"
    assert "two minutes" in tr_restored.text


def test_rolling_vtt_caption_deduplication() -> None:
    rolling_vtt = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.000
so today we are going

00:00:02.000 --> 00:00:04.500
so today we are going to talk about

00:00:04.500 --> 00:00:07.000
to talk about <c>building</c> steady habits [Music]
"""
    cleaned = parse_subtitle_text(rolling_vtt)
    assert cleaned == "so today we are going to talk about building steady habits"


def test_load_wav_bytes_resamples_stereo_44k_to_mono_16k() -> None:
    sr = 44_100
    t = np.linspace(0, 0.5, sr // 2, endpoint=False)
    tone = (0.4 * np.sin(2 * np.pi * 440 * t) * 32767).astype("<i2")
    stereo = np.column_stack([tone, tone]).reshape(-1)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())

    pcm_16k, duration = load_wav_bytes(buf.getvalue())
    assert abs(duration - 0.5) < 0.02
    assert pcm_16k.dtype == np.float32
    assert abs(pcm_16k.shape[0] - TARGET_SAMPLE_RATE // 2) <= 2
