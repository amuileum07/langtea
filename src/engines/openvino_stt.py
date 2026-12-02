"""OpenVINO GenAI Whisper wrapper for Intel Core Ultra NPU / iGPU / CPU."""

from __future__ import annotations

import numpy as np

from src.config import AppConfig


class OpenVinoSpeechEngine:
    """Runs Whisper speech-to-text locally via `openvino_genai.WhisperPipeline`."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._pipeline: object | None = None
        self._active_device: str = "UNINITIALIZED"

    def _ensure_pipeline(self) -> tuple[object, str]:
        if self._pipeline is not None:
            return self._pipeline, self._active_device

        try:
            import openvino_genai as ov_genai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "openvino-genai is not installed. Install AI extras with: uv sync --extra ai"
            ) from exc

        model_dir = self.config.paths.stt_model_dir
        if not model_dir.is_dir() or not any(model_dir.glob("*.xml")):
            raise FileNotFoundError(
                f"No OpenVINO IR Whisper model found at '{model_dir}'. "
                "Download recommended weights with: uv run langtea models --download stt"
            )

        cache_dir = str(self.config.paths.ov_cache_dir)
        errors: list[str] = []
        for device in self.config.stt_device_candidates():
            try:
                pipe = ov_genai.WhisperPipeline(str(model_dir), device, CACHE_DIR=cache_dir)
                self._pipeline = pipe
                self._active_device = device
                return pipe, device
            except Exception as exc:
                errors.append(f"{device}: {exc}")

        joined = "; ".join(errors)
        raise RuntimeError(f"Failed to initialize OpenVINO WhisperPipeline ({joined})")

    def transcribe(self, audio_16k: np.ndarray, duration_sec: float) -> tuple[str, str]:
        _ = duration_sec
        pipe, device = self._ensure_pipeline()
        speech_list = audio_16k.astype(np.float32).tolist()
        result = pipe.generate(speech_list, language="<|en|>", task="transcribe")  # type: ignore[attr-defined]
        texts = getattr(result, "texts", None)
        if texts and isinstance(texts, list):
            transcript = " ".join(str(part).strip() for part in texts if str(part).strip())
        else:
            transcript = str(result).strip()
        return transcript, f"openvino-whisper:{device.lower()}"
