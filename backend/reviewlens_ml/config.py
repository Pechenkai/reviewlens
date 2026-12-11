import os
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class PipelineConfig:
    batch_size: int = 20
    # Conservative UTF-8 budget for instructions, payload and schema. Leave the
    # provider enough context for output and its request framing.
    max_input_bytes: int = 24_000
    max_concurrency: int = 3
    timeout_seconds: int = 300
    prompt_version: Literal["v1", "v2"] = "v1"
    variant: Literal["a1", "a2"] = "a1"

    def __post_init__(self) -> None:
        if not 1 <= self.batch_size <= 40:
            raise ValueError("LLM_BATCH_SIZE must be between 1 and 40.")
        if self.prompt_version not in {"v1", "v2"} or self.variant not in {"a1", "a2"}:
            raise ValueError("Choose prompt version v1/v2 and variant a1/a2.")
        if min(self.max_input_bytes, self.max_concurrency, self.timeout_seconds) < 1:
            raise ValueError("Pipeline budgets and timeout must be positive.")

    @classmethod
    def from_env(cls) -> "PipelineConfig":
        return cls(
            batch_size=int(os.getenv("LLM_BATCH_SIZE", "20")),
            max_input_bytes=int(os.getenv("LLM_MAX_INPUT_BYTES", "24000")),
            max_concurrency=int(os.getenv("LLM_MAX_CONCURRENCY", "3")),
            timeout_seconds=int(os.getenv("ANALYSIS_TIMEOUT_SECONDS", "300")),
        )
