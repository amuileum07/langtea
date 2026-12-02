"""Text ingestion and rolling-deduplicated YouTube VTT/SRT subtitle parser."""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

_YOUTUBE_URL_RE = re.compile(
    r"^https?://(?:www\.|m\.)?(?:youtube\.com/\S+|youtu\.be/\S+)$",
    re.IGNORECASE,
)
_VTT_TIMESTAMP_RE = re.compile(
    r"^\s*(?:\d+\s*$|\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}.*$)"
)
_INLINE_TAG_RE = re.compile(r"<[^>]+>")
_STAGE_DIR_RE = re.compile(r"\[(?:music|applause|laughter|silence|음|박수)\]", re.IGNORECASE)
_URL_INLINE_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def is_youtube_url(value: str) -> bool:
    return bool(_YOUTUBE_URL_RE.match(value.strip()))


def clean_plain_text(raw_text: str) -> str:
    """Normalize plain English prose and strip inline URLs/HTML entities."""
    unescaped = html.unescape(raw_text.lstrip("\ufeff"))
    no_tags = _INLINE_TAG_RE.sub(" ", unescaped)
    no_urls = _URL_INLINE_RE.sub(" ", no_tags)
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", no_urls):
        collapsed = " ".join(block.split()).strip()
        if collapsed:
            paragraphs.append(collapsed)
    return "\n\n".join(paragraphs)


def _merge_overlapping_lines(lines: list[str]) -> list[str]:
    """Deduplicate YouTube rolling auto-captions where lines repeat prefixes/suffixes."""
    merged: list[str] = []
    for line in lines:
        norm = " ".join(line.split()).strip()
        if not norm:
            continue
        if not merged:
            merged.append(norm)
            continue

        prev = merged[-1]
        if norm.lower() == prev.lower() or norm.lower() in prev.lower():
            continue
        if prev.lower() in norm.lower():
            merged[-1] = norm
            continue

        # Check word-level suffix/prefix overlap (e.g., "we are going" + "are going to talk")
        prev_words = prev.split()
        curr_words = norm.split()
        max_k = min(len(prev_words), len(curr_words) - 1, 10)
        overlap = 0
        for k in range(max_k, 0, -1):
            if [w.lower() for w in prev_words[-k:]] == [w.lower() for w in curr_words[:k]]:
                overlap = k
                break
        if overlap > 0:
            merged.append(" ".join(curr_words[overlap:]))
        else:
            merged.append(norm)
    return merged


def parse_subtitle_text(subtitle_raw: str) -> str:
    """Convert raw `.vtt` or `.srt` subtitle contents into clean, deduplicated prose."""
    raw_lines: list[str] = []
    for line in subtitle_raw.lstrip("\ufeff").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith(("WEBVTT", "KIND:", "LANGUAGE:", "NOTE", "STYLE")):
            continue
        if _VTT_TIMESTAMP_RE.match(stripped):
            continue
        cleaned = _INLINE_TAG_RE.sub("", html.unescape(stripped))
        cleaned = _STAGE_DIR_RE.sub("", cleaned).strip()
        if cleaned:
            raw_lines.append(cleaned)

    deduped = _merge_overlapping_lines(raw_lines)
    return clean_plain_text(" ".join(deduped))


def fetch_youtube_transcript(url: str, scratch_root: Path) -> tuple[str, str]:
    """Download English subtitles via `yt-dlp` into scratch space and return `(text, title)`."""
    yt_dlp_bin = shutil.which("yt-dlp")
    if yt_dlp_bin is None:
        raise RuntimeError(
            "yt-dlp is not installed. Install YouTube support with: uv sync --extra youtube"
        )

    scratch_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch_root, prefix="yt_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        out_template = str(tmp_dir / "%(title).60s.%(ext)s")
        cmd = [
            yt_dlp_bin,
            "--no-playlist",
            "--skip-download",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            "en.*,en",
            "--sub-format",
            "vtt",
            "-o",
            out_template,
            url.strip(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            err = proc.stderr.strip() or proc.stdout.strip() or "Unknown yt-dlp error"
            raise RuntimeError(f"Failed to download YouTube subtitles: {err}")

        vtt_files = sorted(tmp_dir.glob("*.vtt"))
        if not vtt_files:
            raise RuntimeError("No English subtitles found for the given YouTube URL.")

        chosen = vtt_files[0]
        raw_vtt = chosen.read_text(encoding="utf-8", errors="replace")
        # Strip language suffix like `.en.vtt` from title
        stem = re.sub(r"\.[a-zA-Z0-9_-]+$", "", chosen.stem).strip() or "YouTube Study"
        return parse_subtitle_text(raw_vtt), stem


def ingest_source(source: str, raw_input_dir: Path) -> tuple[str, str]:
    """Ingest a file path, YouTube URL, or raw text. Returns `(clean_text, suggested_topic)`."""
    candidate = source.strip()
    if not candidate:
        raise ValueError("Input source cannot be empty.")

    if is_youtube_url(candidate):
        return fetch_youtube_transcript(candidate, scratch_root=raw_input_dir)

    if "\n" not in candidate and len(candidate) < 260:
        path = Path(candidate).expanduser()
        if path.is_file():
            raw = path.read_text(encoding="utf-8", errors="replace")
            topic = (
                path.stem.replace("_", " ").replace("-", " ").strip().title() or "Reading Session"
            )
            if path.suffix.lower() in {".vtt", ".srt"}:
                return parse_subtitle_text(raw), topic
            return clean_plain_text(raw), topic

    return clean_plain_text(candidate), "Reading Session"
