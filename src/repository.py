"""Safe persistence layer enforcing strict separation of public vs. private files."""

from __future__ import annotations

from pathlib import Path

from src.config import WorkspacePaths
from src.guard import load_blocklist, validate_chunk_document
from src.parser import (
    parse_chunk_markdown,
    parse_transcript_markdown,
    render_chunk_markdown,
    render_transcript_markdown,
)
from src.schemas import ChunkDocument, GuardReport, TranscriptDocument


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


class StudyRepository:
    """Manages public `study/` chunk decks and private `private/` transcripts."""

    def __init__(self, paths: WorkspacePaths) -> None:
        self.paths = paths
        self.paths.ensure_dirs()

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
        """Validate via Guard and persist a clean ChunkDocument to `study/weekXX/`."""
        report = validate_chunk_document(
            doc,
            source_text=source_text,
            blocklist=self.blocklist(),
        )
        if not report.passed:
            raise GuardViolationError(report)

        doc.guard_verified = True
        week_dir = self.paths.study_dir / doc.week_folder
        week_dir.mkdir(parents=True, exist_ok=True)
        target_name = Path(filename).name if filename else doc.default_filename
        if not target_name.endswith(".md"):
            target_name = f"{target_name}.md"
        target_path = (week_dir / target_name).resolve()
        if self.paths.study_dir.resolve() not in target_path.parents:
            raise ValueError("Invalid target path outside study directory.")

        target_path.write_text(render_chunk_markdown(doc), encoding="utf-8")
        return target_path

    def list_chunk_files(self, week: int | None = None, date: str | None = None) -> list[Path]:
        """Return sorted Markdown chunk files in `study/`."""
        base = (
            self.paths.study_dir / f"week{week:02d}" if week is not None else self.paths.study_dir
        )
        if not base.exists():
            return []
        files = sorted(base.rglob("*.md"), reverse=True)
        if date:
            files = [f for f in files if f.name.startswith(f"{date}_")]
        return files

    def load_chunk_documents(
        self,
        week: int | None = None,
        date: str | None = None,
    ) -> list[tuple[Path, ChunkDocument]]:
        results: list[tuple[Path, ChunkDocument]] = []
        for path in self.list_chunk_files(week=week, date=date):
            doc = parse_chunk_markdown(path.read_text(encoding="utf-8"))
            if date and doc.date != date:
                continue
            results.append((path, doc))
        return results

    def load_single_chunk_document(self, rel_path: str) -> tuple[Path, ChunkDocument]:
        candidate = (self.paths.study_dir / rel_path).resolve()
        if self.paths.study_dir.resolve() not in candidate.parents or not candidate.is_file():
            raise FileNotFoundError(f"Chunk file not found: {rel_path}")
        return candidate, parse_chunk_markdown(candidate.read_text(encoding="utf-8"))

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
