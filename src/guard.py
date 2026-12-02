"""Multi-layer Personal Information (PII) and Copyright Guardrails.

Ensures that everything saved into `study/` (the public Git-tracked deck) is:
1. Free of personal identifiers (emails, phone numbers, IDs, local paths, handles, blocklist terms).
2. Free of copyrighted verbatim sentences, source URLs, or full-text excerpts.
"""

from __future__ import annotations

import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

import yaml

from src.schemas import ChunkDocument, ChunkItem, GuardReport

FORBIDDEN_FRONTMATTER_KEYS: frozenset[str] = frozenset(
    {
        "origin_url",
        "source_url",
        "url",
        "author",
        "raw_text",
        "original",
        "verbatim",
        "audio_path",
        "transcript",
    }
)

FORBIDDEN_PUBLIC_EXTENSIONS: frozenset[str] = frozenset(
    {".wav", ".m4a", ".mp3", ".flac", ".ogg", ".webm", ".aac", ".vtt", ".srt"}
)

PII_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "EMAIL",
        "Email address detected",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "PHONE_KR",
        "Korean phone number detected",
        re.compile(
            r"(?<!\d)(?:\+82[-.\s]?10|01[016789]|02|0[3-6][1-5])[-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"
        ),
    ),
    (
        "PHONE_INTL",
        "Phone number pattern detected",
        re.compile(r"(?<!\d)\+\d{1,3}[-.\s]\(?\d{2,4}\)?[-.\s]\d{3,4}[-.\s]\d{4}(?!\d)"),
    ),
    (
        "KR_RRN",
        "Korean resident registration number pattern detected",
        re.compile(r"\b\d{6}-[1-4]\d{6}\b"),
    ),
    (
        "URL",
        "Web URL detected (source links and personal URLs are barred from public decks)",
        re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE),
    ),
    (
        "LOCAL_PATH_WIN",
        "Windows local filesystem path detected",
        re.compile(r"\b[A-Za-z]:\\[^\s\"')]+"),
    ),
    (
        "LOCAL_PATH_POSIX",
        "Local user filesystem path detected",
        re.compile(r"(?<![A-Za-z0-9])/(?:Users|home|mnt|var/folders)/[^\s\"')]+"),
    ),
    (
        "IPV4",
        "IPv4 address detected",
        re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"),
    ),
    (
        "HANDLE",
        "Social handle (@username) detected",
        re.compile(r"(?<![A-Za-z0-9._%+-])@[A-Za-z][A-Za-z0-9_]{2,}\b"),
    ),
)

_HANGUL_OR_CJK_RE = re.compile(r"[\u3131-\u318E\uAC00-\uD7A3\u4E00-\u9FFF]")
_WORD_TOKEN_RE = re.compile(r"[a-z0-9']+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

VERBATIM_SIMILARITY_THRESHOLD = 0.65
CONTIGUOUS_NGRAM_LIMIT = 6
MAX_CHUNK_WORDS = 8


def load_blocklist(blocklist_path: Path | None) -> list[str]:
    """Load personal blocklist keywords from a git-ignored file."""
    if blocklist_path is None or not blocklist_path.is_file():
        return []
    terms: list[str] = []
    for raw_line in blocklist_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if len(line) >= 2:
            terms.append(line)
    return terms


def _contains_blocklist_term(text: str, term: str) -> bool:
    """Check if `term` appears in `text` (particle-aware for Korean/CJK, word-aware for ASCII)."""
    if _HANGUL_OR_CJK_RE.search(term):
        return term.lower() in text.lower()
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.IGNORECASE)
    return bool(pattern.search(text))


def scan_text_for_pii(
    text: str,
    location: str,
    blocklist: list[str] | None = None,
) -> GuardReport:
    """Scan a text string for regex PII patterns and user blocklist terms."""
    report = GuardReport()
    for _code, description, pattern in PII_PATTERNS:
        match = pattern.search(text)
        if match:
            snippet = match.group(0)
            masked = snippet[:3] + "***" if len(snippet) > 4 else "***"
            report.add_error("pii", location, f"{description}: '{masked}'")

    if blocklist:
        for term in blocklist:
            if _contains_blocklist_term(text, term):
                report.add_error(
                    "blocklist",
                    location,
                    "Personal blocklist keyword matched (redacted for safety)",
                )
    return report


def scrub_text(text: str, blocklist: list[str] | None = None) -> str:
    """Mask PII patterns and personal blocklist keywords before external sharing (e.g. Cloud AI)."""
    scrubbed = text
    for code, _description, pattern in PII_PATTERNS:
        scrubbed = pattern.sub(f"[REDACTED_{code}]", scrubbed)

    if blocklist:
        for term in sorted(blocklist, key=len, reverse=True):
            if _HANGUL_OR_CJK_RE.search(term):
                scrubbed = re.sub(
                    re.escape(term), "[REDACTED_PRIVATE]", scrubbed, flags=re.IGNORECASE
                )
            else:
                scrubbed = re.sub(
                    rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])",
                    "[REDACTED_PRIVATE]",
                    scrubbed,
                    flags=re.IGNORECASE,
                )
    return scrubbed


def _normalize_words(text: str) -> list[str]:
    return _WORD_TOKEN_RE.findall(text.lower())


def _extract_source_sentences(source_text: str) -> list[str]:
    sentences: list[str] = []
    for raw in _SENTENCE_SPLIT_RE.split(source_text):
        cleaned = " ".join(raw.split()).strip()
        if len(_normalize_words(cleaned)) >= 5:
            sentences.append(cleaned)
    return sentences


def _strip_chunk_tokens(sentence_words: list[str], chunk_words: list[str]) -> list[str]:
    """Remove occurrences of the target chunk's contiguous tokens before checking n-gram copy."""
    if not chunk_words or len(chunk_words) > len(sentence_words):
        return sentence_words
    result: list[str] = []
    idx = 0
    chunk_len = len(chunk_words)
    while idx < len(sentence_words):
        if sentence_words[idx : idx + chunk_len] == chunk_words:
            idx += chunk_len
        else:
            result.append(sentence_words[idx])
            idx += 1
    return result


def _has_verbatim_ngram_overlap(
    candidate: str,
    chunk: str,
    source_ngrams: set[tuple[str, ...]],
    n: int = CONTIGUOUS_NGRAM_LIMIT,
) -> bool:
    cand_words = _strip_chunk_tokens(_normalize_words(candidate), _normalize_words(chunk))
    if len(cand_words) < n:
        return False
    for idx in range(len(cand_words) - n + 1):
        if tuple(cand_words[idx : idx + n]) in source_ngrams:
            return True
    return False


def check_copyright_overlap(
    item: ChunkItem,
    location_prefix: str,
    source_text: str | None = None,
) -> GuardReport:
    """Ensure chunk length is idiomatic and example sentences do not copy source sentences."""
    report = GuardReport()
    chunk_words = _normalize_words(item.chunk)
    if not chunk_words:
        report.add_error("schema", f"{location_prefix}.chunk", "Chunk expression cannot be empty")
        return report
    if len(chunk_words) > MAX_CHUNK_WORDS:
        report.add_error(
            "copyright",
            f"{location_prefix}.chunk",
            f"Chunk has {len(chunk_words)} words (max {MAX_CHUNK_WORDS}); "
            "extract short phrases rather than full sentences",
        )

    for field_name in ("example", "drill_past", "drill_question", "dialogue_a", "dialogue_b"):
        value = getattr(item, field_name).strip()
        if not value:
            continue
        if "\n" in value or len(_normalize_words(value)) > 36:
            report.add_error(
                "copyright",
                f"{location_prefix}.{field_name}",
                "Example must be a single concise sentence (<= 36 words), not a paragraph excerpt",
            )

    if not source_text or not source_text.strip():
        return report

    source_sentences = _extract_source_sentences(source_text)
    source_ngrams: set[tuple[str, ...]] = set()
    for src_sent in source_sentences:
        words = _normalize_words(src_sent)
        for idx in range(max(0, len(words) - CONTIGUOUS_NGRAM_LIMIT + 1)):
            source_ngrams.add(tuple(words[idx : idx + CONTIGUOUS_NGRAM_LIMIT]))

    for field_name in ("example", "drill_past", "drill_question", "dialogue_a", "dialogue_b"):
        candidate = getattr(item, field_name).strip()
        if not candidate:
            continue
        cand_norm = " ".join(_normalize_words(candidate))
        for src_sent in source_sentences:
            src_norm = " ".join(_normalize_words(src_sent))
            ratio = SequenceMatcher(None, cand_norm, src_norm).ratio()
            if ratio >= VERBATIM_SIMILARITY_THRESHOLD:
                report.add_error(
                    "copyright",
                    f"{location_prefix}.{field_name}",
                    f"Sentence is too similar to source text ({ratio:.0%} match); "
                    "rewrite as an original example",
                )
                break
        else:
            if _has_verbatim_ngram_overlap(candidate, item.chunk, source_ngrams):
                report.add_error(
                    "copyright",
                    f"{location_prefix}.{field_name}",
                    f"Contains {CONTIGUOUS_NGRAM_LIMIT}+ consecutive verbatim source words",
                )

    return report


def validate_chunk_document(
    doc: ChunkDocument,
    *,
    source_text: str | None = None,
    blocklist: list[str] | None = None,
) -> GuardReport:
    """Run full schema, PII, blocklist, and copyright validation on a ChunkDocument."""
    report = GuardReport()
    if doc.week < 1:
        report.add_error("schema", "frontmatter.week", "Week must be >= 1")
    if not doc.topic.strip():
        report.add_error("schema", "frontmatter.topic", "Topic must not be empty")
    if not doc.chunks:
        report.add_error("schema", "chunks", "Document must contain at least one chunk")

    report.merge(scan_text_for_pii(doc.topic, "frontmatter.topic", blocklist))
    for idx, tag in enumerate(doc.tags):
        report.merge(scan_text_for_pii(tag, f"frontmatter.tags[{idx}]", blocklist))

    for idx, item in enumerate(doc.chunks, start=1):
        prefix = f"chunk[{idx}]"
        for field_name in ("chunk", "meaning", "example", "drill_past", "drill_question"):
            val = getattr(item, field_name).strip()
            if not val:
                report.add_error("schema", f"{prefix}.{field_name}", f"Missing '{field_name}'")
            report.merge(scan_text_for_pii(val, f"{prefix}.{field_name}", blocklist))
        if item.meaning_ko.strip():
            report.merge(scan_text_for_pii(item.meaning_ko, f"{prefix}.meaning_ko", blocklist))
        for opt_field in ("dialogue_a", "dialogue_b"):
            opt_val = getattr(item, opt_field).strip()
            if opt_val:
                report.merge(scan_text_for_pii(opt_val, f"{prefix}.{opt_field}", blocklist))
        report.merge(check_copyright_overlap(item, prefix, source_text=source_text))

    return report


def audit_markdown_file(file_path: Path, blocklist: list[str] | None = None) -> GuardReport:
    """Audit an on-disk Markdown file inside `study/` for forbidden metadata, PII, or leaks."""
    report = GuardReport()
    label = file_path.as_posix()

    if file_path.suffix.lower() in FORBIDDEN_PUBLIC_EXTENSIONS:
        report.add_error(
            "path_leak", label, f"Media/subtitle file ({file_path.suffix}) not allowed"
        )
        return report

    raw = file_path.read_text(encoding="utf-8")
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            try:
                meta = yaml.safe_load(parts[1]) or {}
            except yaml.YAMLError as exc:
                report.add_error("schema", label, f"Invalid YAML frontmatter: {exc}")
                meta = {}
            if isinstance(meta, dict):
                for key in meta:
                    if str(key).lower() in FORBIDDEN_FRONTMATTER_KEYS:
                        report.add_error(
                            "copyright",
                            f"{label}:frontmatter.{key}",
                            f"Forbidden frontmatter key '{key}' in public study file",
                        )
                if str(meta.get("visibility", "")).lower() == "private" or "kind" in meta:
                    report.add_error(
                        "path_leak",
                        f"{label}:frontmatter",
                        "Private transcript document detected inside public study directory",
                    )

    if "### Transcript" in raw:
        report.add_error(
            "path_leak",
            label,
            "Spoken transcript section ('### Transcript') is not allowed in public study files",
        )

    for line_no, line in enumerate(raw.splitlines(), start=1):
        report.merge(scan_text_for_pii(line, f"{label}:{line_no}", blocklist))

    return report


def audit_public_directory(study_dir: Path, blocklist_path: Path | None = None) -> GuardReport:
    """Audit all files in `study/` to ensure the entire public deck is safe to push to GitHub."""
    report = GuardReport()
    blocklist = load_blocklist(blocklist_path)
    if not study_dir.exists():
        return report

    for path in sorted(study_dir.rglob("*")):
        if path.is_dir():
            continue
        if path.suffix.lower() in FORBIDDEN_PUBLIC_EXTENSIONS:
            report.add_error(
                "path_leak",
                path.as_posix(),
                f"Forbidden raw media/subtitle file '{path.name}' inside public study/",
            )
        elif path.suffix.lower() == ".md":
            report.merge(audit_markdown_file(path, blocklist=blocklist))
    return report


def audit_git_staged(repo_root: Path, blocklist_path: Path | None = None) -> GuardReport:
    """Audit Git staged files before commit (used by `langtea check --staged` & pre-commit hook)."""
    report = GuardReport()
    blocklist = load_blocklist(blocklist_path)
    try:
        proc = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return report

    if proc.returncode != 0:
        return report

    for rel_line in proc.stdout.splitlines():
        rel = rel_line.strip()
        if not rel:
            continue
        rel_path = Path(rel)
        parts_lower = [part.lower() for part in rel_path.parts]
        if any(folder in parts_lower for folder in ("private", "models", "raw_input", "raw_audio")):
            report.add_error(
                "path_leak",
                rel,
                "Private or model file is staged for Git commit; unstage immediately",
            )
            continue
        if "blocklist" in rel.lower():
            report.add_error("path_leak", rel, "Personal blocklist file must never be staged")
            continue

        full_path = repo_root / rel_path
        if full_path.suffix.lower() in FORBIDDEN_PUBLIC_EXTENSIONS:
            report.add_error("path_leak", rel, f"Media/subtitle file '{rel}' must not be committed")
        elif parts_lower and parts_lower[0] == "study" and full_path.is_file():
            report.merge(audit_markdown_file(full_path, blocklist=blocklist))

    return report
