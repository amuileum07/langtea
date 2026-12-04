"""Safe persistence layer enforcing strict separation of public vs. private files."""

from __future__ import annotations

from pathlib import Path

from src.config import WorkspacePaths
from src.curriculum import DECK_METADATA
from src.guard import load_blocklist, validate_chunk_document
from src.parser import (
    parse_chunk_markdown,
    parse_transcript_markdown,
    render_chunk_markdown,
    render_transcript_markdown,
)
from src.schemas import (
    CURRICULUM_DECK_IDS,
    USER_NOTES_DECK,
    ChunkDocument,
    GuardReport,
    TranscriptDocument,
    slugify,
)


class GuardViolationError(ValueError):
    """Raised when attempting to write unverified or tainted content to public `study/`."""

    def __init__(self, report: GuardReport) -> None:
        self.report = report
        details = "; ".join(
            f"[{f.category}] {f.location}: {f.message}"
            for f in report.findings
            if f.severity == "error"
        )
        super().__init__(f"Privacy/Copyright Guard blocked public save: {details}")


def _infer_deck_from_path(study_root: Path, file_path: Path, parsed_deck: str) -> str:
    rel_parts = file_path.resolve().relative_to(study_root.resolve()).parts
    if len(rel_parts) >= 2 and not rel_parts[0].startswith("week"):
        return rel_parts[0]
    return parsed_deck or USER_NOTES_DECK


class StudyRepository:
    """Manages public `study/` chunk decks and private `private/` transcripts."""

    def __init__(self, paths: WorkspacePaths) -> None:
        self.paths = paths
        self.paths.ensure_dirs()

    @property
    def progress_path(self) -> Path:
        return self.paths.private_dir / "progress.json"

    def blocklist(self) -> list[str]:
        return load_blocklist(self.paths.blocklist_path)

    def read_blocklist_raw(self) -> str:
        if not self.paths.blocklist_path.is_file():
            return ""
        return self.paths.blocklist_path.read_text(encoding="utf-8")

    def write_blocklist_raw(self, content: str) -> None:
        self.paths.blocklist_path.parent.mkdir(parents=True, exist_ok=True)
        normalized = content.rstrip() + "\n"
        self.paths.blocklist_path.write_text(normalized, encoding="utf-8")

    def save_chunk_document(
        self,
        doc: ChunkDocument,
        *,
        source_text: str | None = None,
        filename: str | None = None,
    ) -> Path:
        """Validate via Guard and persist a clean ChunkDocument to `study/<deck>/weekXX/`."""
        report = validate_chunk_document(
            doc,
            source_text=source_text,
            blocklist=self.blocklist(),
        )
        if not report.passed:
            raise GuardViolationError(report)

        doc.guard_verified = True
        deck_slug = slugify(doc.deck or USER_NOTES_DECK, fallback=USER_NOTES_DECK)
        doc.deck = deck_slug
        week_dir = self.paths.study_dir / deck_slug / doc.week_folder
        week_dir.mkdir(parents=True, exist_ok=True)

        target_name = Path(filename).name if filename else doc.default_filename
        if not target_name.endswith(".md"):
            target_name = f"{target_name}.md"
        target_path = (week_dir / target_name).resolve()
        if self.paths.study_dir.resolve() not in target_path.parents:
            raise ValueError("Invalid target path outside study directory.")

        target_path.write_text(render_chunk_markdown(doc), encoding="utf-8")
        return target_path

    def list_chunk_files(
        self,
        *,
        deck: str | None = None,
        week: int | None = None,
        date: str | None = None,
    ) -> list[Path]:
        """Return Markdown chunk files in `study/`, optionally filtered by deck/week/date."""
        if not self.paths.study_dir.exists():
            return []

        if deck:
            deck_base = self.paths.study_dir / deck
            candidates = sorted(deck_base.rglob("*.md")) if deck_base.exists() else []
            # Legacy root `study/weekXX/*.md` belongs to `my-notes`
            if deck == USER_NOTES_DECK:
                for week_dir in sorted(self.paths.study_dir.glob("week*")):
                    if week_dir.is_dir():
                        candidates.extend(sorted(week_dir.rglob("*.md")))
        else:
            candidates = sorted(self.paths.study_dir.rglob("*.md"))

        if week is not None:
            week_name = f"week{week:02d}"
            candidates = [f for f in candidates if week_name in f.parts]
        if date:
            candidates = [f for f in candidates if f.name.startswith(f"{date}_")]
        return candidates

    def load_chunk_documents(
        self,
        *,
        deck: str | None = None,
        week: int | None = None,
        date: str | None = None,
    ) -> list[tuple[Path, ChunkDocument]]:
        results: list[tuple[Path, ChunkDocument]] = []
        for path in self.list_chunk_files(deck=deck, week=week):
            doc = parse_chunk_markdown(path.read_text(encoding="utf-8"))
            doc.deck = _infer_deck_from_path(self.paths.study_dir, path, doc.deck)
            if deck and doc.deck != deck:
                continue
            if week is not None and doc.week != week:
                continue
            if date and doc.date != date:
                continue
            results.append((path, doc))

        results.sort(
            key=lambda pair: (
                CURRICULUM_DECK_IDS.index(pair[1].deck)
                if pair[1].deck in CURRICULUM_DECK_IDS
                else len(CURRICULUM_DECK_IDS),
                pair[1].week,
                pair[1].day if pair[1].day is not None else -1,
                pair[1].date,
                pair[0].name,
            )
        )
        return results

    def list_decks_summary(self) -> list[dict[str, object]]:
        all_docs = [doc for _, doc in self.load_chunk_documents()]
        counts: dict[str, dict[str, int]] = {}
        for doc in all_docs:
            stat = counts.setdefault(doc.deck, {"notes": 0, "chunks": 0})
            stat["notes"] += 1
            stat["chunks"] += len(doc.chunks)

        deck_ids = list(dict.fromkeys([*CURRICULUM_DECK_IDS, USER_NOTES_DECK, *counts.keys()]))
        summaries: list[dict[str, object]] = []
        for d_id in deck_ids:
            meta = DECK_METADATA.get(
                d_id,
                {"id": d_id, "name": d_id, "description": "사용자 정의 청크장"},
            )
            stat = counts.get(d_id, {"notes": 0, "chunks": 0})
            summaries.append(
                {
                    "id": d_id,
                    "name": meta["name"],
                    "description": meta["description"],
                    "note_count": stat["notes"],
                    "chunk_count": stat["chunks"],
                    "is_curriculum": d_id in CURRICULUM_DECK_IDS,
                }
            )
        return summaries

    def load_single_chunk_document(self, rel_path: str) -> tuple[Path, ChunkDocument]:
        candidate = (self.paths.study_dir / rel_path).resolve()
        if self.paths.study_dir.resolve() not in candidate.parents or not candidate.is_file():
            raise FileNotFoundError(f"Chunk file not found: {rel_path}")
        doc = parse_chunk_markdown(candidate.read_text(encoding="utf-8"))
        doc.deck = _infer_deck_from_path(self.paths.study_dir, candidate, doc.deck)
        return candidate, doc

    def delete_chunk_document(self, rel_path: str) -> None:
        candidate = (self.paths.study_dir / rel_path).resolve()
        if self.paths.study_dir.resolve() not in candidate.parents or not candidate.is_file():
            raise FileNotFoundError(f"Chunk file not found: {rel_path}")
        candidate.unlink()

    def save_transcript(
        self,
        doc: TranscriptDocument,
        *,
        filename: str | None = None,
    ) -> Path:
        """Persist a spoken transcript strictly inside git-ignored `private/transcripts/`."""
        self.paths.transcripts_dir.mkdir(parents=True, exist_ok=True)
        base_name = Path(filename).name if filename else doc.default_filename
        if not base_name.endswith(".md"):
            base_name = f"{base_name}.md"

        target = self.paths.transcripts_dir / base_name
        counter = 2
        while target.exists() and filename is None:
            stem = Path(doc.default_filename).stem
            target = self.paths.transcripts_dir / f"{stem}_{counter}.md"
            counter += 1

        target.write_text(render_transcript_markdown(doc), encoding="utf-8")
        return target

    def load_transcripts(self, date: str | None = None) -> list[tuple[Path, TranscriptDocument]]:
        if not self.paths.transcripts_dir.exists():
            return []
        files = sorted(self.paths.transcripts_dir.glob("*.md"), reverse=True)
        results: list[tuple[Path, TranscriptDocument]] = []
        for path in files:
            doc = parse_transcript_markdown(path.read_text(encoding="utf-8"))
            if date and doc.date != date:
                continue
            results.append((path, doc))
        return results
