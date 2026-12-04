"""Engine factory and OpenVINO IR model downloader."""

from __future__ import annotations

from typing import Literal

from src.config import AppConfig
from src.engines.base import (
    ChunkEngine,
    SpeechEngine,
    has_openvino_model,
    inspect_runtime_capabilities,
)
from src.engines.heuristic import HeuristicChunkEngine, PlaceholderSpeechEngine
from src.engines.openvino_llm import OpenVinoChunkEngine
from src.engines.openvino_stt import OpenVinoSpeechEngine
from src.engines.openvino_tts import VOICE_CATALOG, OpenVinoTtsEngine
from src.engines.roleplay import PRESSURE_PROFILES, RoleplayManager, detect_used_chunks

EngineMode = Literal["auto", "openvino", "heuristic"]

__all__ = [
    "PRESSURE_PROFILES",
    "VOICE_CATALOG",
    "ChunkEngine",
    "EngineMode",
    "HeuristicChunkEngine",
    "OpenVinoChunkEngine",
    "OpenVinoSpeechEngine",
    "OpenVinoTtsEngine",
    "PlaceholderSpeechEngine",
    "RoleplayManager",
    "SpeechEngine",
    "create_chunk_engine",
    "create_speech_engine",
    "detect_used_chunks",
    "download_models",
    "inspect_runtime_capabilities",
]


def create_chunk_engine(config: AppConfig, mode: EngineMode = "auto") -> ChunkEngine:
    """Create the requested ChunkEngine, automatically falling back to heuristic if needed."""
    if mode == "heuristic":
        return HeuristicChunkEngine()
    if mode == "openvino":
        return OpenVinoChunkEngine(config)

    caps = inspect_runtime_capabilities(config)
    if caps["llm_model_ready"] and has_openvino_model(config.paths.llm_model_dir):
        return OpenVinoChunkEngine(config)
    return HeuristicChunkEngine()


def create_speech_engine(config: AppConfig, mode: EngineMode = "auto") -> SpeechEngine:
    """Create the requested SpeechEngine, falling back cleanly if Whisper IR isn't installed."""
    if mode == "heuristic":
        return PlaceholderSpeechEngine()
    if mode == "openvino":
        return OpenVinoSpeechEngine(config)

    caps = inspect_runtime_capabilities(config)
    if caps["stt_model_ready"] and has_openvino_model(config.paths.stt_model_dir):
        return OpenVinoSpeechEngine(config)
    return PlaceholderSpeechEngine()


def _snapshot_public_safe(repo_id: str, local_dir: str) -> None:
    """Download from Hugging Face anonymously first so stale local tokens never cause 401s."""
    from huggingface_hub import snapshot_download  # type: ignore[import-not-found]

    try:
        snapshot_download(repo_id=repo_id, local_dir=local_dir, token=False)
    except Exception:
        snapshot_download(repo_id=repo_id, local_dir=local_dir)


def download_models(
    config: AppConfig,
    target: Literal["llm", "stt", "tts", "all"] = "all",
    *,
    llm_repo: str | None = None,
    stt_repo: str | None = None,
    tts_repo: str | None = None,
) -> list[str]:
    """Download pre-quantized OpenVINO IR models from Hugging Face into `models/`."""
    try:
        import huggingface_hub as _hf  # type: ignore[import-not-found]  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("huggingface-hub is not installed. Run: uv sync --extra ai") from exc

    chosen_llm = (llm_repo or config.llm_repo_id).strip()
    chosen_stt = (stt_repo or config.stt_repo_id).strip()
    chosen_tts = (tts_repo or config.tts_repo_id).strip()

    downloaded: list[str] = []
    if target in ("llm", "all"):
        config.paths.llm_model_dir.mkdir(parents=True, exist_ok=True)
        print(f"Downloading LLM '{chosen_llm}' -> {config.paths.llm_model_dir} ...")
        _snapshot_public_safe(repo_id=chosen_llm, local_dir=str(config.paths.llm_model_dir))
        downloaded.append(f"LLM ({chosen_llm}) -> {config.paths.llm_model_dir}")

    if target in ("stt", "all"):
        config.paths.stt_model_dir.mkdir(parents=True, exist_ok=True)
        print(f"Downloading STT '{chosen_stt}' -> {config.paths.stt_model_dir} ...")
        _snapshot_public_safe(repo_id=chosen_stt, local_dir=str(config.paths.stt_model_dir))
        downloaded.append(f"STT ({chosen_stt}) -> {config.paths.stt_model_dir}")

    if target in ("tts", "all"):
        config.paths.tts_model_dir.mkdir(parents=True, exist_ok=True)
        print(f"Downloading TTS '{chosen_tts}' -> {config.paths.tts_model_dir} ...")
        _snapshot_public_safe(repo_id=chosen_tts, local_dir=str(config.paths.tts_model_dir))
        downloaded.append(f"TTS ({chosen_tts}) -> {config.paths.tts_model_dir}")

    return downloaded
