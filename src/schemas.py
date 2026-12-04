"""Core domain data models for LangTea."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

TranscriptKind = Literal["diagnostic", "retelling", "weekly_review", "free"]
FindingSeverity = Literal["error", "warning"]
FindingCategory = Literal["pii", "copyright", "blocklist", "schema", "path_leak"]

DEFAULT_CURRICULUM_DECK = "basic-conversation"
SURVIVAL_CURRICULUM_DECK = "high-pressure-survival"
WORK_CURRICULUM_DECK = "work-and-academic"
CURRICULUM_DECK_IDS: tuple[str, ...] = (
    DEFAULT_CURRICULUM_DECK,
    SURVIVAL_CURRICULUM_DECK,
    WORK_CURRICULUM_DECK,
)
USER_NOTES_DECK = "my-notes"

VALID_TRANSCRIPT_KINDS: tuple[TranscriptKind, ...] = (
    "diagnostic",
    "retelling",
    "weekly_review",
    "free",
)


def slugify(value: str, fallback: str = "session") -> str:
    """Convert an arbitrary topic string into a clean ASCII/Hangul-safe filename slug."""
    cleaned = value.strip().lower()
    cleaned = re.sub(r"[^\w\s-]", "", cleaned)
    cleaned = re.sub(r"[\s_]+", "-", cleaned).strip("-")
    return cleaned[:48] or fallback


@dataclass(slots=True)
class ChunkItem:
    """A single reusable English chunk and its synthesized speaking drills."""

    chunk: str
    meaning: str
    meaning_ko: str
    example: str
    drill_past: str
    drill_question: str
    dialogue_a: str = ""
    dialogue_b: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "chunk": self.chunk.strip(),
            "meaning": self.meaning.strip(),
            "meaning_ko": self.meaning_ko.strip(),
            "example": self.example.strip(),
            "drill_past": self.drill_past.strip(),
            "drill_question": self.drill_question.strip(),
            "dialogue_a": self.dialogue_a.strip(),
            "dialogue_b": self.dialogue_b.strip(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> ChunkItem:
        return cls(
            chunk=str(payload.get("chunk", "")).strip(),
            meaning=str(payload.get("meaning", "")).strip(),
            meaning_ko=str(payload.get("meaning_ko", "")).strip(),
            example=str(payload.get("example", "")).strip(),
            drill_past=str(payload.get("drill_past", "")).strip(),
            drill_question=str(payload.get("drill_question", "")).strip(),
            dialogue_a=str(payload.get("dialogue_a", "")).strip(),
            dialogue_b=str(payload.get("dialogue_b", "")).strip(),
        )


@dataclass(slots=True)
class ChunkDocument:
    """Public, shareable Markdown document containing synthesized chunk drills."""

    date: str
    week: int
    topic: str
    tags: list[str] = field(default_factory=list)
    chunks: list[ChunkItem] = field(default_factory=list)
    deck: str = USER_NOTES_DECK
    day: int | None = None
    license: str = "CC0-1.0"
    guard_verified: bool = True

    @property
    def week_folder(self) -> str:
        return f"week{self.week:02d}"

    @property
    def slug(self) -> str:
        return slugify(self.topic, fallback="chunks")

    @property
    def default_filename(self) -> str:
        if self.day is not None:
            return f"day{self.day:02d}_{self.slug}.md"
        return f"{self.date}_{self.slug}.md"

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "deck": self.deck,
            "date": self.date,
            "week": self.week,
            "day": self.day,
            "topic": self.topic,
            "tags": list(self.tags),
            "license": self.license,
            "guard_verified": self.guard_verified,
            "chunks": [item.to_dict() for item in self.chunks],
        }
        return payload


@dataclass(slots=True)
class TranscriptDocument:
    """Strictly private spoken transcript document (never committed to Git)."""

    date: str
    kind: TranscriptKind
    duration_sec: float
    text: str
    visibility: str = "private"

    @property
    def default_filename(self) -> str:
        return f"{self.date}_{self.kind}.md"

    def word_count(self) -> int:
        return len(re.findall(r"[A-Za-z']+", self.text))

    def to_dict(self) -> dict[str, object]:
        return {
            "date": self.date,
            "kind": self.kind,
            "duration_sec": round(self.duration_sec, 1),
            "visibility": self.visibility,
            "word_count": self.word_count(),
            "text": self.text,
        }


@dataclass(slots=True)
class GuardFinding:
    """Single privacy, copyright, or schema finding."""

    severity: FindingSeverity
    category: FindingCategory
    location: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "category": self.category,
            "location": self.location,
            "message": self.message,
        }


@dataclass(slots=True)
class GuardReport:
    """Aggregated validation report from the Privacy & Copyright Guard."""

    findings: list[GuardFinding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(finding.severity != "error" for finding in self.findings)

    @property
    def error_count(self) -> int:
        return sum(1 for finding in self.findings if finding.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for finding in self.findings if finding.severity == "warning")

    def add_error(self, category: FindingCategory, location: str, message: str) -> None:
        self.findings.append(
            GuardFinding(
                severity="error",
                category=category,
                location=location,
                message=message,
            )
        )

    def add_warning(self, category: FindingCategory, location: str, message: str) -> None:
        self.findings.append(
            GuardFinding(
                severity="warning",
                category=category,
                location=location,
                message=message,
            )
        )

    def merge(self, other: GuardReport) -> None:
        self.findings.extend(other.findings)

    def to_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "findings": [item.to_dict() for item in self.findings],
        }
