"""Workspace paths, device routing, and prompt configurations."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_LLM_REPO = "OpenVINO/Qwen3-4B-int4-ov"
DEFAULT_STT_REPO = "OpenVINO/whisper-small-fp16-ov"
DEFAULT_TTS_REPO = "OpenVINO/Kokoro-82M-int8-ov"

BLOCKLIST_TEMPLATE = """\
# LangTea Personal Blocklist (Strictly Local - Git Ignored)
# Add one keyword per line (names, school/lab, workplace, neighborhood, handles).
# Matching is case-insensitive; Korean terms also match with attached particles.
# Example:
# Hong Gildong
# 홍길동
"""

CHUNK_EXTRACTION_SYSTEM_PROMPT = """\
You are an expert English curriculum designer trained in FSI chunk drills.
Extract practical, reusable multi-word English chunks (collocations, phrasal verbs, idioms)
inspired by the user's input text, while strictly obeying copyright and privacy rules:

1. Extract {count} chunks, each 2 to 6 words long in base/dictionary form.
2. NEVER copy verbatim sentences, plot details, brand names, personal names, or URLs from input.
3. Synthesize 100% brand-new, neutral everyday example sentences suitable for any public learner.
4. Output ONLY a valid JSON array of objects with these exact string keys:
   - "chunk": base form of the expression (2-6 words)
   - "meaning": clear, concise English definition
   - "meaning_ko": natural Korean explanation
   - "example": newly written present/general example sentence using the chunk
   - "drill_past": newly written past-tense sentence using the chunk
   - "drill_question": newly written open-ended speaking question using the chunk
   - "dialogue_a": short natural line spoken by speaker A setting up a real situation
   - "dialogue_b": short natural reply by speaker B using the chunk
"""


def resolve_project_root(explicit_root: Path | None = None) -> Path:
    """Resolve the LangTea workspace root directory."""
    if explicit_root is not None:
        return explicit_root.resolve()
    env_root = os.environ.get("LANGTEA_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "pyproject.toml").is_file() or (candidate / "study").is_dir():
            return candidate
    return cwd


@dataclass(slots=True)
class WorkspacePaths:
    """Segregated Public (Git-tracked) and Private (Git-ignored) directory layout."""

    root: Path

    @property
    def study_dir(self) -> Path:
        """Public, Git-tracked directory for clean, shareable chunk decks."""
        return self.root / "study"

    @property
    def readme_path(self) -> Path:
        return self.root / "README.md"

    @property
    def git_hooks_dir(self) -> Path:
        return self.root / ".git" / "hooks"

    @property
    def private_dir(self) -> Path:
        """Strictly local, Git-ignored directory for personal data."""
        return self.root / "private"

    @property
    def raw_input_dir(self) -> Path:
        return self.private_dir / "raw_input"

    @property
    def audio_dir(self) -> Path:
        return self.private_dir / "audio"

    @property
    def transcripts_dir(self) -> Path:
        return self.private_dir / "transcripts"

    @property
    def roleplays_dir(self) -> Path:
        return self.private_dir / "roleplays"

    @property
    def bundles_dir(self) -> Path:
        return self.private_dir / "bundles"

    @property
    def exports_dir(self) -> Path:
        return self.private_dir / "exports"

    @property
    def ov_cache_dir(self) -> Path:
        return self.private_dir / "ov_cache"

    @property
    def tts_cache_dir(self) -> Path:
        return self.private_dir / "tts_cache"

    @property
    def blocklist_path(self) -> Path:
        return self.private_dir / "blocklist.txt"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def llm_model_dir(self) -> Path:
        env_path = os.environ.get("LANGTEA_LLM_MODEL")
        return Path(env_path).expanduser().resolve() if env_path else self.models_dir / "llm"

    @property
    def stt_model_dir(self) -> Path:
        env_path = os.environ.get("LANGTEA_STT_MODEL")
        return Path(env_path).expanduser().resolve() if env_path else self.models_dir / "stt"

    @property
    def tts_model_dir(self) -> Path:
        env_path = os.environ.get("LANGTEA_TTS_MODEL")
        return Path(env_path).expanduser().resolve() if env_path else self.models_dir / "tts"

    def ensure_dirs(self) -> None:
        """Create required public and private directories and initialize blocklist template."""
        for directory in (
            self.study_dir,
            self.private_dir,
            self.raw_input_dir,
            self.audio_dir,
            self.transcripts_dir,
            self.roleplays_dir,
            self.bundles_dir,
            self.exports_dir,
            self.ov_cache_dir,
            self.tts_cache_dir,
            self.models_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

        if not self.blocklist_path.exists():
            self.blocklist_path.write_text(BLOCKLIST_TEMPLATE, encoding="utf-8")


@dataclass(slots=True)
class AppConfig:
    """Application runtime configuration."""

    paths: WorkspacePaths
    llm_device: str = field(default_factory=lambda: os.environ.get("LANGTEA_LLM_DEVICE", "AUTO"))
    stt_device: str = field(default_factory=lambda: os.environ.get("LANGTEA_STT_DEVICE", "AUTO"))
    llm_repo_id: str = field(
        default_factory=lambda: os.environ.get("LANGTEA_LLM_REPO", DEFAULT_LLM_REPO)
    )
    stt_repo_id: str = field(
        default_factory=lambda: os.environ.get("LANGTEA_STT_REPO", DEFAULT_STT_REPO)
    )
    tts_repo_id: str = field(
        default_factory=lambda: os.environ.get("LANGTEA_TTS_REPO", DEFAULT_TTS_REPO)
    )
    tts_device: str = field(default_factory=lambda: os.environ.get("LANGTEA_TTS_DEVICE", "CPU"))
    max_new_tokens: int = 900

    @classmethod
    def load(cls, root: Path | None = None) -> AppConfig:
        paths = WorkspacePaths(resolve_project_root(root))
        paths.ensure_dirs()
        return cls(paths=paths)

    def llm_device_candidates(self) -> list[str]:
        requested = self.llm_device.upper().strip()
        if requested == "AUTO":
            return ["GPU", "NPU", "CPU"]
        return [requested]

    def stt_device_candidates(self) -> list[str]:
        requested = self.stt_device.upper().strip()
        if requested == "AUTO":
            return ["NPU", "GPU", "CPU"]
        return [requested]
