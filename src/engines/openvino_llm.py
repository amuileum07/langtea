"""OpenVINO GenAI LLM wrapper for Intel Core Ultra NPU / Arc iGPU."""

from __future__ import annotations

from src.config import CHUNK_EXTRACTION_SYSTEM_PROMPT, AppConfig
from src.parser import parse_llm_chunks
from src.schemas import ChunkItem


class OpenVinoChunkEngine:
    """Runs quantized local LLMs on Intel iGPU/NPU/CPU via `openvino_genai.LLMPipeline`."""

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

        model_dir = self.config.paths.llm_model_dir
        if not model_dir.is_dir() or not any(model_dir.glob("*.xml")):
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

    def extract_chunks(self, text: str, count: int = 5) -> tuple[list[ChunkItem], str]:
        import openvino_genai as ov_genai  # type: ignore[import-not-found]

        pipe, device = self._ensure_pipeline()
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
        try:
            tokenizer = pipe.get_tokenizer()  # type: ignore[attr-defined]
            full_prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True)
        except Exception:
            full_prompt = (
                f"<|im_start|>system\n{system_prompt}<|im_end|>\n"
                f"<|im_start|>user\n{user_msg}<|im_end|>\n"
                f"<|im_start|>assistant\n"
            )

        gen_config = ov_genai.GenerationConfig()
        gen_config.max_new_tokens = self.config.max_new_tokens
        gen_config.do_sample = False

        raw_result = pipe.generate(full_prompt, gen_config)  # type: ignore[attr-defined]
        items = parse_llm_chunks(str(raw_result))
        return items[:count], f"openvino:{device.lower()}"
