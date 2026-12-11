import asyncio
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Literal

from pydantic import BaseModel

from .aggregation import aggregate
from .combined_grouping import group_and_summarize
from .config import PipelineConfig
from .extraction import extract_complaints
from .grouping import group_complaints, validate_partition
from .llm.client import LLMClient, LLMCompletion, LLMError
from .schemas import (
    Complaint,
    ComplaintGroup,
    ExtractionResult,
    LLMUsage,
    PipelineResult,
    ReviewInput,
)
from .summarization import summarize_groups

AnalysisStage = Literal["preprocessing", "extraction", "clustering", "aggregation"]

Extractor = Callable[
    [list[ReviewInput], LLMClient, PipelineConfig], Awaitable[list[ExtractionResult]]
]
Grouper = Callable[
    [list[Complaint], LLMClient, PipelineConfig], Awaitable[list[list[str]]]
]


CombinedGrouper = Callable[
    [list[Complaint], LLMClient, PipelineConfig], Awaitable[list[ComplaintGroup]]
]


class TrackingClient:
    def __init__(self, client: LLMClient) -> None:
        self.client = client
        self.input_tokens = 0
        self.output_tokens = 0
        self.usage_reported = True
        self.reasoning_tokens: int | None = None

    async def complete(
        self, *, instructions: str, payload: str, schema: type[BaseModel]
    ) -> LLMCompletion:
        result = await self.client.complete(
            instructions=instructions, payload=payload, schema=schema
        )
        self.input_tokens += result.usage.input_tokens
        self.output_tokens += result.usage.output_tokens
        self.usage_reported &= result.usage.reported
        if result.usage.reasoning_tokens is not None:
            self.reasoning_tokens = (
                self.reasoning_tokens or 0
            ) + result.usage.reasoning_tokens
        return result


async def analyze(
    reviews: list[ReviewInput],
    config: PipelineConfig,
    *,
    client: LLMClient,
    extractor: Extractor = extract_complaints,
    grouper: Grouper = group_complaints,
    combined_grouper: CombinedGrouper = group_and_summarize,
    on_stage: Callable[[AnalysisStage], None] | None = None,
) -> PipelineResult:
    started = perf_counter()
    tracker = TrackingClient(client)
    try:
        async with asyncio.timeout(config.timeout_seconds):
            if on_stage is not None:
                on_stage("preprocessing")
            by_id = {review.id: review for review in reviews}
            if len(by_id) != len(reviews):
                raise LLMError("Входные отзывы содержат повторяющиеся ID.")
            if on_stage is not None:
                on_stage("extraction")
            extraction = await extractor(reviews, tracker, config)
            if sorted(item.review_id for item in extraction) != sorted(by_id):
                raise LLMError(
                    "Извлечение не вернуло ровно один результат на каждый отзыв."
                )
            complaints = {}
            for result in extraction:
                for complaint in result.complaints:
                    if (
                        complaint.id in complaints
                        or complaint.review_id != result.review_id
                        or not complaint.evidence.strip()
                        or complaint.evidence not in by_id[result.review_id].text
                        or not complaint.description.strip()
                    ):
                        raise LLMError("Извлечение вернуло некорректную жалобу.")
                    complaints[complaint.id] = complaint

            if on_stage is not None:
                on_stage("clustering")
            if config.variant == "a2":
                groups = await combined_grouper(
                    list(complaints.values()), tracker, config
                )
                parts = [group.complaint_ids for group in groups]
            else:
                parts = await grouper(list(complaints.values()), tracker, config)
            try:
                validate_partition(parts, set(complaints))
            except ValueError:
                raise LLMError(
                    "Группировка не сохранила точное разбиение жалоб."
                ) from None
            if config.variant == "a1":
                groups = await summarize_groups(parts, complaints, tracker, config)
            if on_stage is not None:
                on_stage("aggregation")
            issues, summary = aggregate(reviews, groups, complaints, started=started)
            if summary.duration_seconds >= config.timeout_seconds:
                raise TimeoutError
    except TimeoutError:
        raise LLMError("Превышено время выполнения ML-пайплайна.") from None

    return PipelineResult(
        extraction=extraction,
        issues=issues,
        summary=summary,
        usage=LLMUsage(
            input_tokens=tracker.input_tokens,
            output_tokens=tracker.output_tokens,
            reported=tracker.usage_reported,
            reasoning_tokens=tracker.reasoning_tokens,
        ),
    )
