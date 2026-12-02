"""Resilient LLM output parsing and YAML Frontmatter + Markdown serialization."""

from __future__ import annotations

import json
import re
from datetime import date as dt_date

import yaml

from src.schemas import (
    USER_NOTES_DECK,
    VALID_TRANSCRIPT_KINDS,
    ChunkDocument,
    ChunkItem,
    TranscriptDocument,
    TranscriptKind,
)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")
_HEADING_RE = re.compile(r"^##\s+(?:\d+\.\s+)?(.+?)\s*$", re.MULTILINE)
_FIELD_BULLET_RE = re.compile(r"^\s*-\s*\*\*([a-zA-Z_]+):\*\*\s*(.+?)\s*$")


class ParseError(ValueError):
    """Raised when LLM output or Markdown document cannot be parsed."""


def _clean_json_candidate(raw: str) -> str:
    stripped_think = _THINK_BLOCK_RE.sub("", raw).strip()
    fenced = _CODE_FENCE_RE.search(stripped_think)
    candidate = fenced.group(1).strip() if fenced else stripped_think
    start_arr = candidate.find("[")
    end_arr = candidate.rfind("]")
    if start_arr != -1 and end_arr != -1 and end_arr > start_arr:
        candidate = candidate[start_arr : end_arr + 1]
    return _TRAILING_COMMA_RE.sub(r"\1", candidate)


def parse_llm_chunks(raw_output: str) -> list[ChunkItem]:
    """Parse LLM chunk output from JSON array, JSONL, or pipe-delimited fallback."""
    if not raw_output or not raw_output.strip():
        raise ParseError("Empty output from LLM engine.")

    cleaned = _clean_json_candidate(raw_output)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and "chunks" in parsed:
            parsed = parsed["chunks"]
        if isinstance(parsed, list):
            items = [_coerce_chunk_dict(entry) for entry in parsed if isinstance(entry, dict)]
            valid = [item for item in items if item.chunk and item.example]
            if valid:
                return valid
    except json.JSONDecodeError:
        pass

    # Fallback 1: JSONL (one JSON object per line)
    jsonl_items: list[ChunkItem] = []
    for line in raw_output.splitlines():
        stripped = line.strip().rstrip(",")
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                item = _coerce_chunk_dict(obj)
                if item.chunk and item.example:
                    jsonl_items.append(item)
    if jsonl_items:
        return jsonl_items

    # Fallback 2: Pipe-separated lines (chunk | meaning | meaning_ko | example | past | question)
    pipe_items: list[ChunkItem] = []
    for line in raw_output.splitlines():
        if line.count("|") >= 4 and not line.lstrip().startswith(("#", "|---", "---")):
            cols = [col.strip().strip("|").strip() for col in line.split("|")]
            cols = [c for c in cols if c]
            if len(cols) >= 5 and cols[0].lower() != "chunk":
                if len(cols) == 5:
                    chunk, meaning, example, drill_past, drill_question = cols[:5]
                    meaning_ko = ""
                else:
                    chunk, meaning, meaning_ko, example, drill_past, drill_question = cols[:6]
                pipe_items.append(
                    ChunkItem(
                        chunk=chunk,
                        meaning=meaning,
                        meaning_ko=meaning_ko,
                        example=example,
                        drill_past=drill_past,
                        drill_question=drill_question,
                    )
                )
    if pipe_items:
        return pipe_items

    raise ParseError("Could not parse structured chunks from model output.")


def _coerce_chunk_dict(entry: dict[str, object]) -> ChunkItem:
    return ChunkItem(
        chunk=str(entry.get("chunk") or entry.get("expression") or "").strip(),
        meaning=str(entry.get("meaning") or entry.get("meaning_en") or "").strip(),
        meaning_ko=str(entry.get("meaning_ko") or entry.get("korean") or "").strip(),
        example=str(entry.get("example") or entry.get("context_example") or "").strip(),
        drill_past=str(entry.get("drill_past") or entry.get("past") or "").strip(),
        drill_question=str(entry.get("drill_question") or entry.get("question") or "").strip(),
        dialogue_a=str(entry.get("dialogue_a") or "").strip(),
        dialogue_b=str(entry.get("dialogue_b") or "").strip(),
    )


def render_chunk_markdown(doc: ChunkDocument) -> str:
    """Serialize a ChunkDocument into Git-friendly YAML Frontmatter + Markdown."""
    frontmatter: dict[str, object] = {
        "deck": doc.deck,
        "date": doc.date,
        "week": doc.week,
    }
    if doc.day is not None:
        frontmatter["day"] = doc.day
    frontmatter.update(
        {
            "topic": doc.topic,
            "tags": doc.tags,
            "license": doc.license,
            "guard_verified": doc.guard_verified,
        }
    )
    yaml_header = yaml.safe_dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()

    sections: list[str] = [f"---\n{yaml_header}\n---"]
    for idx, item in enumerate(doc.chunks, start=1):
        lines = [
            f"## {idx}. {item.chunk.strip()}",
            f"- **meaning:** {item.meaning.strip()}",
        ]
        if item.meaning_ko.strip():
            lines.append(f"- **meaning_ko:** {item.meaning_ko.strip()}")
        lines.extend(
            [
                f"- **example:** {item.example.strip()}",
                f"- **drill_past:** {item.drill_past.strip()}",
                f"- **drill_question:** {item.drill_question.strip()}",
            ]
        )
        if item.dialogue_a.strip():
            lines.append(f"- **dialogue_a:** {item.dialogue_a.strip()}")
        if item.dialogue_b.strip():
            lines.append(f"- **dialogue_b:** {item.dialogue_b.strip()}")
        sections.append("\n".join(lines))

    return "\n\n".join(sections) + "\n"


def parse_chunk_markdown(markdown_text: str) -> ChunkDocument:
    """Parse a YAML Frontmatter + Markdown chunk file back into a ChunkDocument."""
    text = markdown_text.lstrip("\ufeff")
    if not text.startswith("---"):
        raise ParseError("Chunk Markdown file is missing YAML frontmatter ('---').")

    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ParseError("Chunk Markdown frontmatter is not properly closed.")

    meta_raw = yaml.safe_load(parts[1]) or {}
    if not isinstance(meta_raw, dict):
        raise ParseError("Chunk Markdown frontmatter must be a YAML mapping.")

    body = parts[2].strip()
    raw_date = meta_raw.get("date", dt_date.today().isoformat())
    doc_date = raw_date.isoformat() if isinstance(raw_date, dt_date) else str(raw_date)
    deck = str(meta_raw.get("deck") or USER_NOTES_DECK).strip()
    week = int(meta_raw.get("week", 1))
    raw_day = meta_raw.get("day")
    day = int(raw_day) if raw_day is not None else None
    topic = str(meta_raw.get("topic", "Study Session")).strip()
    raw_tags = meta_raw.get("tags") or []
    tags = [str(tag).strip() for tag in raw_tags if str(tag).strip()]
    license_id = str(meta_raw.get("license", "CC0-1.0"))
    guard_verified = bool(meta_raw.get("guard_verified", True))

    matches = list(_HEADING_RE.finditer(body))
    chunks: list[ChunkItem] = []
    for idx, match in enumerate(matches):
        chunk_title = match.group(1).strip()
        block_start = match.end()
        block_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        block = body[block_start:block_end]

        fields: dict[str, str] = {}
        for line in block.splitlines():
            bullet = _FIELD_BULLET_RE.match(line)
            if bullet:
                fields[bullet.group(1).lower()] = bullet.group(2).strip()

        chunks.append(
            ChunkItem(
                chunk=chunk_title,
                meaning=fields.get("meaning", ""),
                meaning_ko=fields.get("meaning_ko", ""),
                example=fields.get("example", ""),
                drill_past=fields.get("drill_past", ""),
                drill_question=fields.get("drill_question", ""),
                dialogue_a=fields.get("dialogue_a", ""),
                dialogue_b=fields.get("dialogue_b", ""),
            )
        )

    return ChunkDocument(
        date=doc_date,
        week=week,
        day=day,
        deck=deck,
        topic=topic,
        tags=tags,
        chunks=chunks,
        license=license_id,
        guard_verified=guard_verified,
    )


def render_transcript_markdown(doc: TranscriptDocument) -> str:
    """Serialize a private TranscriptDocument to YAML Frontmatter + Markdown."""
    frontmatter = {
        "date": doc.date,
        "kind": doc.kind,
        "duration_sec": round(doc.duration_sec, 1),
        "visibility": "private",
    }
    yaml_header = yaml.safe_dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()
    return f"---\n{yaml_header}\n---\n\n### Transcript\n{doc.text.strip()}\n"


def parse_transcript_markdown(markdown_text: str) -> TranscriptDocument:
    """Parse a private TranscriptDocument from YAML Frontmatter + Markdown."""
    text = markdown_text.lstrip("\ufeff")
    if not text.startswith("---"):
        raise ParseError("Transcript file is missing YAML frontmatter.")

    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ParseError("Transcript frontmatter is not closed.")

    meta = yaml.safe_load(parts[1]) or {}
    if not isinstance(meta, dict):
        raise ParseError("Transcript frontmatter must be a mapping.")

    raw_date = meta.get("date", dt_date.today().isoformat())
    doc_date = raw_date.isoformat() if isinstance(raw_date, dt_date) else str(raw_date)
    raw_kind = str(meta.get("kind") or meta.get("type") or "retelling").strip()
    kind: TranscriptKind = raw_kind if raw_kind in VALID_TRANSCRIPT_KINDS else "retelling"  # type: ignore[assignment]
    duration_sec = float(meta.get("duration_sec", 0.0))

    body = parts[2].strip()
    body = re.sub(r"^###\s+Transcript\s*", "", body, flags=re.IGNORECASE).strip()
    return TranscriptDocument(
        date=doc_date,
        kind=kind,
        duration_sec=duration_sec,
        text=body,
        visibility="private",
    )
