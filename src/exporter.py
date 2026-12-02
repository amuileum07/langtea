"""Anki TSV exporter, PII-scrubbed evening correction bundler, README stats, and Git hooks."""

from __future__ import annotations

import html
import os
import stat
from pathlib import Path

from src.config import WorkspacePaths
from src.guard import scrub_text
from src.schemas import ChunkDocument, TranscriptDocument

STATS_START_MARKER = "<!-- LANGTEA_STATS_START -->"
STATS_END_MARKER = "<!-- LANGTEA_STATS_END -->"


def _sanitize_tsv_cell(value: str) -> str:
    return value.replace("\t", " ").replace("\r", "").replace("\n", "<br>").strip()


def render_anki_tsv(docs: list[ChunkDocument], deck_name: str = "LangTea") -> tuple[str, int]:
    """Render Anki 23.10+ headered TSV content. Returns `(tsv_text, card_count)`."""
    lines = [
        "#separator:tab",
        "#html:true",
        f"#deck:{deck_name}",
        "#tags column:3",
    ]
    count = 0
    for doc in sorted(docs, key=lambda d: (d.week, d.date, d.topic)):
        tag_tokens = [
            "langtea",
            f"week{doc.week:02d}",
            *[t.replace(" ", "_") for t in doc.tags if t.strip()],
        ]
        tags_str = " ".join(dict.fromkeys(tag_tokens))

        for item in doc.chunks:
            meaning_en = html.escape(item.meaning)
            meaning_ko = html.escape(item.meaning_ko)
            question = html.escape(item.drill_question)
            chunk = html.escape(item.chunk)
            example = html.escape(item.example)
            drill_past = html.escape(item.drill_past)
            dlg_a = html.escape(item.dialogue_a)
            dlg_b = html.escape(item.dialogue_b)

            ko_line = (
                f"<div style='color:#666;margin-top:4px;'>{meaning_ko}</div>" if meaning_ko else ""
            )
            dlg_html = (
                f"<div style='margin-top:8px;padding-top:6px;border-top:1px solid #ddd;'>"
                f"<b>A:</b> {dlg_a}<br><b>B:</b> {dlg_b}</div>"
                if (dlg_a and dlg_b)
                else ""
            )
            front = (
                f"<div><b>Meaning:</b> {meaning_en}</div>"
                f"{ko_line}"
                f"<hr><div><b>Speaking Prompt:</b> {question}</div>"
            )
            back = (
                f"<div style='font-size:1.25em;font-weight:700;'>{chunk}</div>"
                f"<hr>"
                f"<div><b>Example:</b> {example}</div>"
                f"<div style='margin-top:6px;'><b>Past Drill:</b> {drill_past}</div>"
                f"{dlg_html}"
            )
            lines.append(
                "\t".join(
                    [
                        _sanitize_tsv_cell(front),
                        _sanitize_tsv_cell(back),
                        _sanitize_tsv_cell(tags_str),
                    ]
                )
            )
            count += 1

    return "\n".join(lines) + "\n", count


def export_anki_file(
    docs: list[ChunkDocument],
    exports_dir: Path,
    *,
    deck: str | None = None,
    week: int | None = None,
) -> tuple[Path, int]:
    """Write an Anki-ready `.tsv` file into `private/exports/`."""
    exports_dir.mkdir(parents=True, exist_ok=True)
    parts = ["anki"]
    deck_parts = ["LangTea"]
    if deck:
        parts.append(deck)
        deck_parts.append(deck)
    if week is not None:
        parts.append(f"week{week:02d}")
        deck_parts.append(f"Week{week:02d}")
    if len(parts) == 1:
        parts.append("all")

    target = exports_dir / f"{'_'.join(parts)}.tsv"
    content, count = render_anki_tsv(docs, deck_name="::".join(deck_parts))
    target.write_text(content, encoding="utf-8")
    return target, count


def build_correction_bundle(
    *,
    date_str: str,
    chunk_docs: list[ChunkDocument],
    transcripts: list[TranscriptDocument],
    blocklist: list[str] | None = None,
) -> str:
    """Create a PII-scrubbed evening review prompt combining daily chunks and spoken logs."""
    chunk_lines: list[str] = []
    for doc in chunk_docs:
        for item in doc.chunks:
            chunk_lines.append(f"- **{item.chunk}** ({item.meaning})")

    if not chunk_lines:
        chunk_lines.append("- (No target chunks logged for this date yet.)")

    transcript_blocks: list[str] = []
    for idx, tr in enumerate(transcripts, start=1):
        safe_body = scrub_text(tr.text, blocklist=blocklist)
        transcript_blocks.append(
            f"### Recording {idx} ({tr.kind}, {tr.duration_sec:.0f}s)\n{safe_body}"
        )

    if not transcript_blocks:
        transcript_blocks.append(
            "_No spoken transcripts found for this date. "
            "Record in `langtea ui` or run `langtea transcribe`._"
        )

    return (
        f"# Evening FSI Speaking Review Bundle ({date_str})\n\n"
        "You are a concise FSI English speaking coach. Review my spoken transcript(s) below:\n"
        "1. Fix grammar breakdowns or unnatural phrasing while preserving my intended meaning.\n"
        "2. Show how I could naturally weave today's target chunks into my spoken summary.\n"
        "3. Give me 3 short oral substitution drills to speak aloud tomorrow morning.\n\n"
        "## Today's Target Chunks\n"
        + "\n".join(chunk_lines)
        + "\n\n## My Spoken Transcripts (PII Auto-Redacted)\n"
        + "\n\n".join(transcript_blocks)
        + "\n"
    )


def save_correction_bundle(
    bundles_dir: Path,
    *,
    date_str: str,
    chunk_docs: list[ChunkDocument],
    transcripts: list[TranscriptDocument],
    blocklist: list[str] | None = None,
) -> tuple[Path, str]:
    bundles_dir.mkdir(parents=True, exist_ok=True)
    content = build_correction_bundle(
        date_str=date_str,
        chunk_docs=chunk_docs,
        transcripts=transcripts,
        blocklist=blocklist,
    )
    target = bundles_dir / f"cloud_prompt_{date_str}.txt"
    target.write_text(content, encoding="utf-8")
    return target, content


def compute_study_stats(docs: list[ChunkDocument]) -> dict[str, object]:
    """Compute summary metrics across all public `study/` chunk documents."""
    by_week: dict[int, dict[str, object]] = {}
    total_chunks = 0
    for doc in docs:
        total_chunks += len(doc.chunks)
        entry = by_week.setdefault(
            doc.week,
            {"week": doc.week, "sessions": 0, "chunks": 0, "topics": []},
        )
        entry["sessions"] = int(entry["sessions"]) + 1
        entry["chunks"] = int(entry["chunks"]) + len(doc.chunks)
        topics_list: list[str] = entry["topics"]  # type: ignore[assignment]
        if doc.topic not in topics_list:
            topics_list.append(doc.topic)

    weeks_sorted = [by_week[w] for w in sorted(by_week)]
    return {
        "total_sessions": len(docs),
        "total_chunks": total_chunks,
        "total_weeks": len(weeks_sorted),
        "weeks": weeks_sorted,
    }


def render_stats_markdown_table(docs: list[ChunkDocument]) -> str:
    stats = compute_study_stats(docs)
    weeks: list[dict[str, object]] = stats["weeks"]  # type: ignore[assignment]
    if not weeks:
        return "_No public study chunks recorded yet._"

    rows = [
        (
            f"Total public chunks: **{stats['total_chunks']}** "
            f"across **{stats['total_sessions']}** sessions."
        ),
        "",
        "| Week | Sessions | Chunks | Topics |",
        "| --- | ---: | ---: | --- |",
    ]
    for w in weeks:
        topics = ", ".join(list(w["topics"])[:4])  # type: ignore[arg-type]
        rows.append(f"| `week{int(w['week']):02d}` | {w['sessions']} | {w['chunks']} | {topics} |")  # type: ignore[call-overload]
    return "\n".join(rows)


def update_readme_stats(readme_path: Path, docs: list[ChunkDocument]) -> None:
    """Insert or update the weekly progress table inside `README.md`."""
    table_block = f"{STATS_START_MARKER}\n{render_stats_markdown_table(docs)}\n{STATS_END_MARKER}"
    if not readme_path.is_file():
        readme_path.write_text(
            f"# LangTea\n\n## Study Deck Progress\n\n{table_block}\n", encoding="utf-8"
        )
        return

    current = readme_path.read_text(encoding="utf-8")
    if STATS_START_MARKER in current and STATS_END_MARKER in current:
        before = current.split(STATS_START_MARKER, 1)[0]
        after = current.split(STATS_END_MARKER, 1)[1]
        updated = f"{before}{table_block}{after}"
    else:
        updated = current.rstrip() + f"\n\n## Study Deck Progress\n\n{table_block}\n"
    readme_path.write_text(updated, encoding="utf-8")


def install_pre_commit_hook(paths: WorkspacePaths) -> Path:
    """Install a Git pre-commit hook that runs `langtea check --staged` before every commit."""
    hooks_dir = paths.git_hooks_dir
    if not hooks_dir.parent.is_dir():
        raise RuntimeError("No `.git` repository found in workspace root. Run `git init` first.")
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"
    hook_script = (
        "#!/bin/sh\n"
        "# Auto-generated by LangTea Privacy & Copyright Guard\n"
        "uv run --no-sync langtea check --staged\n"
    )
    hook_path.write_text(hook_script, encoding="utf-8", newline="\n")
    if os.name != "nt":
        hook_path.chmod(hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook_path
