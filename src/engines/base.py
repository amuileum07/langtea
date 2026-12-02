"""Protocols and hardware capability inspection for inference engines."""

from __future__ import annotations

import importlib.util
import shutil
from typing import Protocol

import numpy as np

from src.config import AppConfig
from src.schemas import ChunkItem


class ChunkEngine(Protocol):
    """Interface for local chunk extraction engines."""

    def extract_chunks(self, text: str, count: int = 5) -> tuple[list[ChunkItem], str]:
        """Extract `count` synthesized chunks and return `(items, engine_id)`."""
        ...


class SpeechEngine(Protocol):
    """Interface for local speech-to-text transcription engines."""

    def transcribe(self, audio_16k: np.ndarray, duration_sec: float) -> tuple[str, str]:
        """Transcribe 16kHz mono PCM audio and return `(transcript_text, engine_id)`."""
        ...


def has_openvino_model(model_dir_path: object) -> bool:
    """Check whether an OpenVINO IR model directory contains exported `.xml` weights."""
    from pathlib import Path

    path = Path(str(model_dir_path))
    if not path.is_dir():
        return False
    return any(path.glob("*.xml"))


def inspect_runtime_capabilities(config: AppConfig) -> dict[str, object]:
    """Inspect installed optional tools, OpenVINO devices, and local model availability."""
    ov_genai_installed = importlib.util.find_spec("openvino_genai") is not None
    ov_installed = importlib.util.find_spec("openvino") is not None
    devices: list[str] = []

    if ov_installed:
        try:
            import openvino as ov  # type: ignore[import-not-found]

            devices = list(ov.Core().available_devices)
        except Exception:
            devices = []

    llm_ready = ov_genai_installed and has_openvino_model(config.paths.llm_model_dir)
    stt_ready = ov_genai_installed and has_openvino_model(config.paths.stt_model_dir)
    tts_ready = ov_genai_installed and has_openvino_model(config.paths.tts_model_dir)

    return {
        "openvino_genai_installed": ov_genai_installed,
        "available_devices": devices,
        "llm_model_ready": llm_ready,
        "llm_model_dir": config.paths.llm_model_dir.as_posix(),
        "llm_preferred_devices": config.llm_device_candidates(),
        "stt_model_ready": stt_ready,
        "stt_model_dir": config.paths.stt_model_dir.as_posix(),
        "stt_preferred_devices": config.stt_device_candidates(),
        "tts_model_ready": tts_ready,
        "tts_model_dir": config.paths.tts_model_dir.as_posix(),
        "yt_dlp_installed": shutil.which("yt-dlp") is not None,
        "ffmpeg_installed": shutil.which("ffmpeg") is not None,
    }
