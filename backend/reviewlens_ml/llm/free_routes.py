from urllib.parse import urlsplit

from .client import LLMError
from .openai_compatible import OpenAICompatibleSettings

GROQ_FREE_CANDIDATES = {"openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"}


def require_supported_free_route(settings: OpenAICompatibleSettings) -> None:
    host = urlsplit(settings.base_url).hostname
    if (
        host == "generativelanguage.googleapis.com"
        and settings.model == "gemini-3.1-flash-lite"
    ):
        return
    if host == "api.groq.com" and settings.model in GROQ_FREE_CANDIDATES:
        return
    if host == "openrouter.ai" and settings.model.endswith(":free"):
        return
    raise LLMError(
        "Выберите один из документированных бесплатных маршрутов эксперимента."
    )
