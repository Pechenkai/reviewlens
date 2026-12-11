import asyncio
import json
import os
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import isfinite
from typing import Literal

import httpx
from pydantic import BaseModel

from ..schemas import LLMUsage
from .client import LLMCompletion, LLMError

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODEL = "gemini-3.1-flash-lite"
GROQ_HOST = "api.groq.com"
RESPONSE_MODES = {"json_schema", "json_object", "prompt"}
TRANSIENT_STATUSES = {408, 429, 500, 502, 503, 504}
MAX_RETRY_DELAY_SECONDS = 30.0
GEMINI_REASONING_EFFORTS = {"minimal", "low", "medium", "high"}
AttemptReason = Literal[
    "success", "http_error", "timeout", "network_error", "invalid_response", "cancelled"
]


@dataclass(frozen=True, slots=True)
class LLMAttempt:
    """Local timings and counters only, with no request or response text."""

    request_number: int
    call_id: int
    attempt_number: int
    schema: str
    reason: AttemptReason
    http_status: int | None
    duration_seconds: float
    pacing_seconds: float
    queue_seconds: float
    retry_after_seconds: float | None = None
    backoff_seconds: float = 0.0
    backoff_requested_seconds: float = 0.0
    error_type: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None


def _is_openrouter(host: str) -> bool:
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _number_env(name: str, default: float) -> int | float:
    try:
        return type(default)(os.getenv(name, str(default)).strip())
    except ValueError:
        raise LLMError(f"{name} must be a number.") from None


@dataclass(frozen=True, slots=True)
class OpenAICompatibleSettings:
    api_key: str = field(repr=False)
    base_url: str = GEMINI_BASE_URL
    model: str = GEMINI_MODEL
    timeout_seconds: float = 60.0
    max_retries: int = 3
    max_concurrency: int = 3
    batch_size: int = 20
    requests_per_minute: int = 8
    max_requests: int = 24
    max_output_tokens: int = 4096
    response_mode: str = "json_schema"
    openrouter_provider: str = ""
    reasoning_effort: str | None = None

    def __post_init__(self) -> None:
        if (
            not self.api_key
            or not self.api_key.isascii()
            or any(
                char.isspace() or ord(char) < 33 or ord(char) == 127
                for char in self.api_key
            )
        ):
            raise LLMError("Set LLM_API_KEY to a valid provider API key.")
        try:
            url = httpx.URL(self.base_url)
        except httpx.InvalidURL:
            raise LLMError("LLM_BASE_URL must be an HTTPS API base URL.") from None
        if (
            url.scheme != "https"
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or url.path.rstrip("/").endswith("/chat/completions")
        ):
            raise LLMError("LLM_BASE_URL must be an HTTPS API base URL.")
        if not self.model or any(char.isspace() for char in self.model):
            raise LLMError("Set LLM_MODEL to a single provider model ID.")
        if self.response_mode not in RESPONSE_MODES:
            raise LLMError(
                "LLM_RESPONSE_MODE must be json_schema, json_object or prompt."
            )
        if _is_openrouter(url.host):
            if not self.model.endswith(":free"):
                raise LLMError("OpenRouter requires an explicit :free model ID.")
            if not re.fullmatch(
                r"[a-z0-9][a-z0-9_-]*(?:/[a-z0-9][a-z0-9_-]*)?",
                self.openrouter_provider,
            ):
                raise LLMError(
                    "OpenRouter requires one provider slug in LLM_OPENROUTER_PROVIDER."
                )
        elif self.openrouter_provider:
            raise LLMError("LLM_OPENROUTER_PROVIDER is only for OpenRouter.")
        if self.reasoning_effort is not None and (
            self.reasoning_effort not in GEMINI_REASONING_EFFORTS
            or str(url).rstrip("/") != GEMINI_BASE_URL
            or self.model != GEMINI_MODEL
        ):
            raise LLMError(
                "LLM_REASONING_EFFORT supports minimal, low, medium or high "
                "only on Gemini 3.1 Flash-Lite's OpenAI-compatible endpoint."
            )
        if not isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise LLMError("LLM_TIMEOUT_SECONDS must be positive and finite.")
        if self.max_retries < 0:
            raise LLMError("LLM_MAX_RETRIES must be non-negative.")
        for name, value in (
            ("LLM_MAX_CONCURRENCY", self.max_concurrency),
            ("LLM_BATCH_SIZE", self.batch_size),
            ("LLM_REQUESTS_PER_MINUTE", self.requests_per_minute),
            ("LLM_MAX_REQUESTS", self.max_requests),
            ("LLM_MAX_OUTPUT_TOKENS", self.max_output_tokens),
        ):
            if value < 1:
                raise LLMError(f"{name} must be positive.")
        if self.batch_size > 40:
            raise LLMError("LLM_BATCH_SIZE cannot exceed 40 reviews.")

    @classmethod
    def from_env(cls) -> "OpenAICompatibleSettings":
        return cls(
            api_key=os.getenv("LLM_API_KEY", "").strip(),
            base_url=os.getenv("LLM_BASE_URL", "").strip() or GEMINI_BASE_URL,
            model=os.getenv("LLM_MODEL", "").strip() or GEMINI_MODEL,
            timeout_seconds=_number_env("LLM_TIMEOUT_SECONDS", 60.0),
            max_retries=int(_number_env("LLM_MAX_RETRIES", 3)),
            max_concurrency=int(_number_env("LLM_MAX_CONCURRENCY", 3)),
            batch_size=int(_number_env("LLM_BATCH_SIZE", 20)),
            requests_per_minute=int(_number_env("LLM_REQUESTS_PER_MINUTE", 8)),
            max_requests=int(_number_env("LLM_MAX_REQUESTS", 24)),
            max_output_tokens=int(_number_env("LLM_MAX_OUTPUT_TOKENS", 4096)),
            response_mode=os.getenv("LLM_RESPONSE_MODE", "json_schema").strip(),
            openrouter_provider=os.getenv("LLM_OPENROUTER_PROVIDER", "").strip(),
            reasoning_effort=os.getenv("LLM_REASONING_EFFORT", "").strip() or None,
        )


def _retry_after_seconds(header: str | None) -> float | None:
    if header is None:
        return None
    try:
        seconds = float(header)
    except ValueError:
        try:
            date = parsedate_to_datetime(header)
        except (ValueError, TypeError, OverflowError):
            return None
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        seconds = (date - datetime.now(UTC)).total_seconds()
    return max(0, seconds) if isfinite(seconds) else None


class OpenAICompatibleClient:
    """One configured model and request budget over a caller-owned HTTP session."""

    def __init__(
        self, settings: OpenAICompatibleSettings, http: httpx.AsyncClient
    ) -> None:
        self.settings = settings
        self._http = http
        url = httpx.URL(settings.base_url)
        self._host = url.host
        self._endpoint = str(url).rstrip("/") + "/chat/completions"
        self._slots = asyncio.Semaphore(settings.max_concurrency)
        self._pacing_lock = asyncio.Lock()
        self._next_request = 0.0
        self._requests_used = 0
        self._calls_started = 0
        self._attempts: dict[int, LLMAttempt] = {}
        self._quota_blocked = False

    @property
    def requests_used(self) -> int:
        """Physical attempts including transport errors and retries."""
        return self._requests_used

    @property
    def attempts(self) -> tuple[LLMAttempt, ...]:
        """Recorded HTTP attempts in dispatch order."""
        return tuple(self._attempts[index] for index in sorted(self._attempts))

    async def _reserve_request(self) -> int:
        loop = asyncio.get_running_loop()
        while True:
            async with self._pacing_lock:
                if self._quota_blocked:
                    raise LLMError(
                        "LLM provider quota cooldown exceeds the local retry window."
                    )
                if self._requests_used >= self.settings.max_requests:
                    raise LLMError("LLM request budget exhausted for this run.")
                now = loop.time()
                delay = self._next_request - now
                if delay <= 0:
                    self._requests_used += 1
                    self._next_request = now + 60 / self.settings.requests_per_minute
                    return self._requests_used
            await asyncio.sleep(delay)

    def _body(
        self, instructions: str, payload: str, schema: type[BaseModel]
    ) -> dict[str, object]:
        schema_document = schema.model_json_schema()
        body: dict[str, object] = {
            "model": self.settings.model,
            "stream": False,
        }
        token_parameter = (
            "max_completion_tokens" if self._host == GROQ_HOST else "max_tokens"
        )
        body[token_parameter] = self.settings.max_output_tokens
        if self.settings.reasoning_effort is not None:
            body["reasoning_effort"] = self.settings.reasoning_effort
        if self.settings.response_mode == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema_document,
                },
            }
        else:
            instructions += (
                "\nReturn only a JSON object matching this schema.\n"
                + json.dumps(schema_document, ensure_ascii=False)
            )
            if self.settings.response_mode == "json_object":
                body["response_format"] = {"type": "json_object"}
        body["messages"] = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": payload},
        ]
        if _is_openrouter(self._host):
            body["provider"] = {
                "only": [self.settings.openrouter_provider],
                "allow_fallbacks": False,
                "require_parameters": True,
                "max_price": {"prompt": 0, "completion": 0, "request": 0},
            }
        return body

    async def complete(
        self, *, instructions: str, payload: str, schema: type[BaseModel]
    ) -> LLMCompletion:
        settings = self.settings
        body = self._body(instructions, payload, schema)
        loop = asyncio.get_running_loop()
        self._calls_started += 1
        call_id = self._calls_started
        for attempt in range(settings.max_retries + 1):
            queued = loop.time()
            retry_after = None
            status = None
            usage = None
            error_type = None
            received = None
            reason: AttemptReason = "cancelled"
            async with self._slots:
                pacing = loop.time()
                request_number = await self._reserve_request()
                started = loop.time()
                try:
                    try:
                        async with asyncio.timeout(settings.timeout_seconds):
                            response = await self._http.post(
                                self._endpoint,
                                headers={"Authorization": f"Bearer {settings.api_key}"},
                                json=body,
                                timeout=settings.timeout_seconds,
                                follow_redirects=False,
                            )
                    except (TimeoutError, httpx.TransportError) as error:
                        reason = (
                            "timeout"
                            if isinstance(error, (TimeoutError, httpx.TimeoutException))
                            else "network_error"
                        )
                        error_type = type(error).__name__
                        failure = (
                            "LLM provider request timed out or the connection failed."
                        )
                    else:
                        received = loop.time()
                        status = response.status_code
                        if response.is_success:
                            reason = "invalid_response"
                            result = _completion(response)
                            reason = "success"
                            usage = result.usage if result.usage.reported else None
                            return result
                        reason = "http_error"
                        failure = f"LLM provider returned HTTP {status}."
                        if status not in TRANSIENT_STATUSES:
                            raise LLMError(failure)
                        retry_after = _retry_after_seconds(
                            response.headers.get("Retry-After")
                        )
                        if status == 429:
                            if retry_after is None and _is_openrouter(self._host):
                                retry_after = _openrouter_reset_seconds(response)
                            if (
                                retry_after is not None
                                and retry_after > MAX_RETRY_DELAY_SECONDS
                            ):
                                self._quota_blocked = True
                            # Share the provider cooldown with other in-flight batches.
                            self._next_request = max(
                                self._next_request, loop.time() + (retry_after or 0)
                            )
                finally:
                    self._attempts[request_number] = LLMAttempt(
                        request_number=request_number,
                        call_id=call_id,
                        attempt_number=attempt + 1,
                        schema=schema.__name__,
                        reason=reason,
                        http_status=status,
                        duration_seconds=(
                            received if received is not None else loop.time()
                        )
                        - started,
                        pacing_seconds=started - pacing,
                        queue_seconds=pacing - queued,
                        retry_after_seconds=retry_after,
                        error_type=error_type,
                        input_tokens=usage.input_tokens if usage else None,
                        output_tokens=usage.output_tokens if usage else None,
                        reasoning_tokens=usage.reasoning_tokens if usage else None,
                    )
            if attempt == settings.max_retries:
                raise LLMError(failure)
            if retry_after is not None and retry_after > MAX_RETRY_DELAY_SECONDS:
                raise LLMError(f"{failure} Retry-After exceeds the local retry window.")
            backoff = max(
                retry_after or 0,
                min(0.5 * 2 ** min(attempt, 6), MAX_RETRY_DELAY_SECONDS),
            )
            began_backoff = loop.time()
            try:
                await asyncio.sleep(backoff)
            finally:
                self._attempts[request_number] = replace(
                    self._attempts[request_number],
                    backoff_seconds=loop.time() - began_backoff,
                    backoff_requested_seconds=backoff,
                )
        raise AssertionError("validated retry range cannot be empty")


def _openrouter_reset_seconds(response: httpx.Response) -> float | None:
    reset_ms = response.headers.get("X-RateLimit-Reset", "")
    if not reset_ms.isascii() or not reset_ms.isdigit() or len(reset_ms) > 16:
        return None
    return max(0, int(reset_ms) / 1000 - datetime.now(UTC).timestamp())


def _completion(response: httpx.Response) -> LLMCompletion:
    try:
        data = response.json()
        [choice] = data["choices"]
        message = choice["message"]
        content = message["content"]
        usage = data.get("usage")
    except (ValueError, KeyError, TypeError):
        raise LLMError(
            "LLM provider returned an invalid completion envelope."
        ) from None
    if choice.get("finish_reason") != "stop" or message.get("refusal"):
        raise LLMError("LLM provider did not return a complete answer.")
    if not isinstance(content, str) or not content.strip():
        raise LLMError("LLM provider returned an empty completion.")
    if usage is None:
        return LLMCompletion(content=content)
    if not isinstance(usage, dict):
        raise LLMError("LLM provider returned invalid token usage.")
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    if (
        type(input_tokens) is not int
        or type(output_tokens) is not int
        or input_tokens < 0
        or output_tokens < 0
    ):
        raise LLMError("LLM provider returned invalid token usage.")
    return LLMCompletion(
        content=content,
        usage=LLMUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=_reasoning_tokens(usage),
        ),
    )


def _reasoning_tokens(usage: dict[str, object]) -> int | None:
    for detail_key in ("completion_tokens_details", "output_tokens_details"):
        details = usage.get(detail_key)
        if isinstance(details, dict):
            count = details.get("reasoning_tokens")
            if type(count) is int and count >= 0:
                return count
    count = usage.get("reasoning_tokens")
    return count if type(count) is int and count >= 0 else None
