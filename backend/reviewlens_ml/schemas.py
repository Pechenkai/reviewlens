from datetime import date as CalendarDate
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ReviewInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    rating: int | None = Field(default=None, ge=1, le=5)
    date: CalendarDate | None = None
    url: str | None = None


class Complaint(BaseModel):
    id: str
    review_id: str
    description: str
    evidence: str


class ExtractionResult(BaseModel):
    review_id: str
    complaints: list[Complaint]


class ComplaintGroup(BaseModel):
    id: str
    title: str
    description: str
    complaint_ids: list[str]


class IssueEvidence(BaseModel):
    review: ReviewInput
    evidence: list[str]


class IssueResult(BaseModel):
    group: ComplaintGroup
    reviews: list[IssueEvidence]
    review_count: int
    review_share: float
    average_rating: float | None
    priority: Literal["high", "medium", "low"]


class AnalysisSummary(BaseModel):
    total_reviews: int
    negative_reviews: int | None
    reviews_with_issues: int
    average_rating: float | None
    total_issues: int
    duration_seconds: float


class LLMUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reported: bool = True
    reasoning_tokens: int | None = Field(default=None, ge=0)


class PipelineResult(BaseModel):
    extraction: list[ExtractionResult]
    issues: list[IssueResult]
    summary: AnalysisSummary
    usage: LLMUsage
