"""Local Neural Text-to-Speech (TTS) engine powered by OpenVINO GenAI + Kokoro-82M."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import numpy as np

from src.audio import encode_wav_bytes
from src.config import AppConfig

VOICE_CATALOG: tuple[dict[str, str], ...] = (
    {"id": "af_heart", "label": "미국 여성 (Heart)", "lang": "en-us", "partner": "am_michael"},
    {"id": "am_michael", "label": "미국 남성 (Michael)", "lang": "en-us", "partner": "af_heart"},
    {"id": "af_bella", "label": "미국 여성 (Bella)", "lang": "en-us", "partner": "am_adam"},
    {"id": "am_adam", "label": "미국 남성 (Adam)", "lang": "en-us", "partner": "af_bella"},
    {"id": "bf_emma", "label": "영국 여성 (Emma)", "lang": "en-gb", "partner": "bm_george"},
    {"id": "bm_george", "label": "영국 남성 (George)", "lang": "en-gb", "partner": "bf_emma"},
)

VOICE_MAP: dict[str, dict[str, str]] = {item["id"]: item for item in VOICE_CATALOG}
DEFAULT_VOICE_ID = "af_heart"


class OpenVinoTtsEngine:
    """Thread-safe local Kokoro-82M neural TTS wrapper with disk WAV caching."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._pipeline: object | None = None
        self._voice_tensors: dict[str, object] = {}

    def is_available(self) -> bool:
        model_dir = self.config.paths.tts_model_dir
        return (model_dir / "openvino_model.xml").is_file() and (model_dir / "voices").is_dir()

    def _ensure_pipeline_unlocked(self) -> object:
        if self._pipeline is not None:
            return self._pipeline

        try:
            import openvino_genai as ov_genai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("openvino-genai is not installed. Run: uv sync --extra ai") from exc

        model_dir = self.config.paths.tts_model_dir
        if not self.is_available():
            raise FileNotFoundError(
                f"No Kokoro TTS model found at '{model_dir}'. "
                "Download with: uv run langtea models --download tts"
            )

        self._pipeline = ov_genai.Text2SpeechPipeline(str(model_dir), self.config.tts_device)
        return self._pipeline

    def _load_voice_tensor_unlocked(self, voice_id: str) -> tuple[object, dict[str, str]]:
        import openvino as ov  # type: ignore[import-not-found]

        meta = VOICE_MAP.get(voice_id, VOICE_MAP[DEFAULT_VOICE_ID])
        resolved_id = meta["id"]
        if resolved_id in self._voice_tensors:
            return self._voice_tensors[resolved_id], meta

        voice_file = self.config.paths.tts_model_dir / "voices" / f"{resolved_id}.bin"
        if not voice_file.is_file():
            raise FileNotFoundError(f"Voice embedding file missing: {voice_file}")

        raw = np.fromfile(voice_file, dtype=np.float32).reshape(-1, 1, 256)
        tensor = ov.Tensor(raw)
        self._voice_tensors[resolved_id] = tensor
        return tensor, meta

    def _cache_file(self, cache_key: str) -> Path:
        digest = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:24]
        return self.config.paths.tts_cache_dir / f"{digest}.wav"

    def _synth_waveform_unlocked(
        self,
        text: str,
        voice_id: str,
        speed: float,
    ) -> tuple[np.ndarray, int]:
        pipe = self._ensure_pipeline_unlocked()
        speaker_tensor, meta = self._load_voice_tensor_unlocked(voice_id)
        res = pipe.generate(  # type: ignore[attr-defined]
            text.strip(),
            speaker_embedding=speaker_tensor,
            language=meta["lang"],
            speed=float(speed),
        )
        samples = np.array(res.speeches[0].data, dtype=np.float32).squeeze()
        return samples, int(res.output_sample_rate)

    def synthesize_wav(
        self,
        text: str,
        *,
        voice_id: str = DEFAULT_VOICE_ID,
        speed: float = 1.0,
    ) -> bytes:
        """Synthesize single-utterance English audio and return 24kHz PCM WAV bytes."""
        cleaned = " ".join(text.split()).strip()
        if not cleaned:
            raise ValueError("TTS text cannot be empty.")
        clamped_speed = max(0.65, min(1.4, float(speed)))
        cache_path = self._cache_file(f"v1|{voice_id}|{clamped_speed:.2f}|{cleaned}")
        if cache_path.is_file():
            return cache_path.read_bytes()

        with self._lock:
            if cache_path.is_file():
                return cache_path.read_bytes()
            samples, sr = self._synth_waveform_unlocked(cleaned, voice_id, clamped_speed)
            wav_bytes = encode_wav_bytes(samples, sample_rate=sr)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_bytes(wav_bytes)
            return wav_bytes

    def synthesize_dialogue_wav(
        self,
        line_a: str,
        line_b: str,
        *,
        voice_id: str = DEFAULT_VOICE_ID,
        speed: float = 1.0,
    ) -> bytes:
        """Synthesize a 2-speaker A/B conversational exchange with contrasting voices."""
        clean_a = " ".join(line_a.split()).strip()
        clean_b = " ".join(line_b.split()).strip()
        if not clean_a or not clean_b:
            raise ValueError("Both dialogue lines are required.")

        clamped_speed = max(0.65, min(1.4, float(speed)))
        meta = VOICE_MAP.get(voice_id, VOICE_MAP[DEFAULT_VOICE_ID])
        partner_id = meta["partner"]
        cache_path = self._cache_file(
            f"dlg1|{meta['id']}|{partner_id}|{clamped_speed:.2f}|{clean_a}||{clean_b}"
        )
        if cache_path.is_file():
            return cache_path.read_bytes()

        with self._lock:
            if cache_path.is_file():
                return cache_path.read_bytes()
            wav_a, sr = self._synth_waveform_unlocked(clean_a, meta["id"], clamped_speed)
            wav_b, _ = self._synth_waveform_unlocked(clean_b, partner_id, clamped_speed)
            pause = np.zeros(int(sr * 0.28), dtype=np.float32)
            combined = np.concatenate([wav_a, pause, wav_b])
            wav_bytes = encode_wav_bytes(combined, sample_rate=sr)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_bytes(wav_bytes)
            return wav_bytes
