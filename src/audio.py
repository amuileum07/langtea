"""16kHz Mono float32 PCM audio loader/resampler for local Whisper STT."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

TARGET_SAMPLE_RATE = 16_000


def _resample_linear(
    mono: np.ndarray, orig_sr: int, target_sr: int = TARGET_SAMPLE_RATE
) -> np.ndarray:
    if orig_sr == target_sr or mono.size == 0:
        return mono.astype(np.float32, copy=False)
    duration = mono.shape[0] / float(orig_sr)
    target_len = max(1, round(duration * target_sr))
    old_indices = np.linspace(0.0, 1.0, num=mono.shape[0], endpoint=False)
    new_indices = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
    return np.interp(new_indices, old_indices, mono).astype(np.float32)


def _decode_pcm_bytes(raw_frames: bytes, sampwidth: int, nchannels: int) -> np.ndarray:
    if sampwidth == 1:
        # 8-bit WAV is unsigned [0, 255]
        samples = (np.frombuffer(raw_frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        samples = np.frombuffer(raw_frames, dtype="<i2").astype(np.float32) / 32768.0
    elif sampwidth == 3:
        raw_u8 = np.frombuffer(raw_frames, dtype=np.uint8).reshape(-1, 3)
        signed = (
            raw_u8[:, 0].astype(np.int32)
            | (raw_u8[:, 1].astype(np.int32) << 8)
            | (raw_u8[:, 2].astype(np.int8).astype(np.int32) << 16)
        )
        samples = signed.astype(np.float32) / 8388608.0
    elif sampwidth == 4:
        samples = np.frombuffer(raw_frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if nchannels > 1:
        samples = samples.reshape(-1, nchannels).mean(axis=1)
    return np.clip(samples, -1.0, 1.0).astype(np.float32)


def encode_wav_bytes(mono_samples: np.ndarray, sample_rate: int = 24_000) -> bytes:
    """Encode a 1D float32 mono waveform into normalized 16-bit PCM WAV bytes."""
    arr = np.asarray(mono_samples, dtype=np.float32).squeeze()
    if arr.ndim == 0:
        arr = arr.reshape(1)
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 0.01:
        arr = arr * min(2.4, 0.88 / peak)
    clipped = np.clip(arr, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def load_wav_bytes(wav_bytes: bytes) -> tuple[np.ndarray, float]:
    """Decode WAV bytes directly in pure Python + NumPy into `(pcm_16k_float32, duration_sec)`."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        nframes = wf.getnframes()
        raw_frames = wf.readframes(nframes)

    mono = _decode_pcm_bytes(raw_frames, sampwidth=sampwidth, nchannels=nchannels)
    duration_sec = mono.shape[0] / float(framerate) if framerate > 0 else 0.0
    resampled = _resample_linear(mono, orig_sr=framerate, target_sr=TARGET_SAMPLE_RATE)
    return resampled, duration_sec


def load_audio_file(audio_path: Path) -> tuple[np.ndarray, float]:
    """Load `.wav` natively or `.m4a`/`.mp3`/`.webm` via `ffmpeg` into 16kHz mono float32 PCM."""
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    if audio_path.suffix.lower() == ".wav":
        try:
            return load_wav_bytes(audio_path.read_bytes())
        except wave.Error:
            # Compressed WAV subformat (e.g., float/ADPCM): fall through to ffmpeg if available
            pass

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        raise RuntimeError(
            f"Cannot decode '{audio_path.suffix}' without ffmpeg. "
            "Use a standard PCM .wav file (or record directly in `langtea ui`), "
            "or install ffmpeg (`winget install Gyan.FFmpeg`)."
        )

    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(audio_path),
        "-f",
        "f32le",
        "-acodec",
        "pcm_f32le",
        "-ac",
        "1",
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg failed to decode audio: {err}")

    pcm = np.frombuffer(proc.stdout, dtype="<f4").astype(np.float32)
    duration_sec = pcm.shape[0] / float(TARGET_SAMPLE_RATE)
    return np.clip(pcm, -1.0, 1.0), duration_sec
