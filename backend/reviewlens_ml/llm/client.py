from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel

from ..schemas import LLMUsage


class LLMError(RuntimeError):
    """A controlled LLM failure safe to display without provider response data."""


@dataclass(frozen=True, slots=True)
class LLMCompletion:
    content: str
    usage: LLMUsage = field(default_factory=lambda: LLMUsage(reported=False))


class LLMClient(Protocol):
    async def complete(
        self, *, instructions: str, payload: str, schema: type[BaseModel]
    ) -> LLMCompletion: ...
