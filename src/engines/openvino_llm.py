"""OpenVINO GenAI LLM wrapper for Intel Core Ultra NPU / Arc iGPU."""

from __future__ import annotations

import threading

from src.config import CHUNK_EXTRACTION_SYSTEM_PROMPT, AppConfig
from src.parser import parse_llm_chunks
from src.schemas import ChunkItem


class OpenVinoChunkEngine:
    """Thread-safe quantized local LLM wrapper via `openvino_genai.LLMPipeline`."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._pipeline: object | None = None
        self._active_device: str = "UNINITIALIZED"

    def is_available(self) -> bool:
        model_dir = self.config.paths.llm_model_dir
        return model_dir.is_dir() and any(model_dir.glob("*.xml"))

    def _ensure_pipeline_unlocked(self) -> tuple[object, str]:
        if self._pipeline is not None:
            return self._pipeline, self._active_device

        try:
            import openvino_genai as ov_genai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "openvino-genai is not installed. Install AI extras with: uv sync --extra ai"
            ) from exc

        model_dir = self.config.paths.llm_model_dir
        if not self.is_available():
            raise FileNotFoundError(
                f"No OpenVINO IR LLM found at '{model_dir}'. "
                "Download recommended weights with: uv run langtea models --download llm"
            )

        cache_dir = str(self.config.paths.ov_cache_dir)
        errors: list[str] = []
        for device in self.config.llm_device_candidates():
            try:
                pipe = ov_genai.LLMPipeline(str(model_dir), device, CACHE_DIR=cache_dir)
                self._pipeline = pipe
                self._active_device = device
                return pipe, device
            except Exception as exc:
                errors.append(f"{device}: {exc}")

        joined = "; ".join(errors)
        raise RuntimeError(f"Failed to initialize OpenVINO LLMPipeline on any device ({joined})")

    def generate_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_new_tokens: int | None = None,
        do_sample: bool = False,
        temperature: float = 0.4,
    ) -> tuple[str, str]:
        """Run a thread-safe chat completion on the shared warm OpenVINO pipeline."""
        import openvino_genai as ov_genai  # type: ignore[import-not-found]

        with self._lock:
            pipe, device = self._ensure_pipeline_unlocked()
            try:
                tokenizer = pipe.get_tokenizer()  # type: ignore[attr-defined]
                full_prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True)
            except Exception:
                parts = [
                    f"<|im_start|>{msg['role']}\n{msg['content']}<|im_end|>" for msg in messages
                ]
                full_prompt = "\n".join(parts) + "\n<|im_start|>assistant\n"

            gen_config = ov_genai.GenerationConfig()
            gen_config.max_new_tokens = max_new_tokens or self.config.max_new_tokens
            gen_config.do_sample = do_sample
            if do_sample:
                gen_config.temperature = temperature
                gen_config.top_p = 0.9

            raw_result = pipe.generate(full_prompt, gen_config)  # type: ignore[attr-defined]
            return str(raw_result), f"openvino:{device.lower()}"

    def extract_chunks(self, text: str, count: int = 5) -> tuple[list[ChunkItem], str]:
        clipped_input = text.strip()[:4500]
        system_prompt = CHUNK_EXTRACTION_SYSTEM_PROMPT.format(count=count)
        user_msg = (
            f"/no_think\nInput themes/text (DO NOT copy sentences verbatim; "
            f"extract {count} reusable chunks and write brand-new examples):\n\n"
            f"{clipped_input}"
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ]
        raw_text, engine_label = self.generate_chat(
            messages,
            max_new_tokens=self.config.max_new_tokens,
            do_sample=False,
        )
        items = parse_llm_chunks(raw_text)
        return items[:count], engine_label
