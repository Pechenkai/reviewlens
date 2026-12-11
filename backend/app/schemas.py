from datetime import date as CalendarDate
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from reviewlens_ml.pipeline import AnalysisStage

Identifier = Annotated[str, Field(min_length=1)]
AverageRating = Annotated[float, Field(ge=1, le=5)]
ReviewCount = Annotated[int, Field(ge=1, le=1000)]

ErrorCode = Literal[
    "INVALID_CSV",
    "EMPTY_DATASET",
    "INVALID_FILE_TYPE",
    "FILE_TOO_LARGE",
    "TOO_MANY_REVIEWS",
    "VALIDATION_ERROR",
    "DATASET_NOT_FOUND",
    "ANALYSIS_NOT_FOUND",
    "ANALYSIS_NOT_COMPLETED",
    "ISSUE_NOT_FOUND",
    "ANALYSIS_FAILED",
    "ANALYSIS_TIMEOUT",
    "LLM_UNAVAILABLE",
    "INTERNAL_ERROR",
    "ANALYSIS_BUSY",
]


class Review(BaseModel):
    id: Identifier
    text: Annotated[str, Field(min_length=1)]
    rating: Annotated[int, Field(ge=1, le=5)] | None
    date: CalendarDate | None
    url: (
        Annotated[
            str,
            Field(
                pattern=r"^[Hh][Tt][Tt][Pp][Ss]?://",
                json_schema_extra={"format": "uri"},
            ),
        ]
        | None
    )


class Dataset(BaseModel):
    dataset_id: Identifier
    filename: Annotated[str, Field(min_length=1)]
    total_reviews: ReviewCount
    average_rating: AverageRating | None


class DatasetUploadResponse(Dataset):
    preview: Annotated[list[Review], Field(min_length=1, max_length=10)]


class ErrorDetails(BaseModel):
    code: ErrorCode
    message: Annotated[str, Field(min_length=1)]


class ApiError(BaseModel):
    error: ErrorDetails


class HealthResponse(BaseModel):
    status: Literal["ok"]


class AnalysisCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: Identifier


class AnalysisAcceptedResponse(BaseModel):
    analysis_id: Identifier
    status: Literal["pending", "processing"]


class AnalysisReusedResponse(BaseModel):
    analysis_id: Identifier
    status: Literal["completed"]


class AnalysisSummary(BaseModel):
    total_reviews: ReviewCount
    negative_reviews: Annotated[int, Field(ge=0, le=1000)] | None
    reviews_with_issues: Annotated[int, Field(ge=0, le=1000)]
    average_rating: AverageRating | None
    total_issues: Annotated[int, Field(ge=0)]
    duration_seconds: Annotated[float, Field(ge=0)]


class Issue(BaseModel):
    id: Identifier
    title: Annotated[str, Field(min_length=1)]
    description: Annotated[str, Field(min_length=1)]
    review_count: ReviewCount
    review_share: Annotated[float, Field(gt=0, le=1)]
    average_rating: AverageRating | None
    priority: Literal["high", "medium", "low"]


class IssueReview(Review):
    evidence: Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1)]


class IssueDetails(Issue):
    reviews: Annotated[list[IssueReview], Field(min_length=1, max_length=1000)]


class AnalysisSnapshot(BaseModel):
    # The API always emits the defaulted fields in every status snapshot.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    analysis_id: Identifier


class AnalysisPendingResponse(AnalysisSnapshot):
    status: Literal["pending"] = "pending"
    stage: None = None
    progress: None = None
    summary: None = None
    issues: Annotated[list[Issue], Field(max_length=0)] = Field(default_factory=list)


class AnalysisProcessingResponse(AnalysisSnapshot):
    status: Literal["processing"] = "processing"
    stage: AnalysisStage
    progress: Annotated[int, Field(ge=0, le=99)] | None = None
    summary: None = None
    issues: Annotated[list[Issue], Field(max_length=0)] = Field(default_factory=list)


class AnalysisCompletedResponse(AnalysisSnapshot):
    status: Literal["completed"] = "completed"
    stage: None = None
    progress: Literal[100] = 100
    summary: AnalysisSummary
    issues: list[Issue]


AnalysisFailureCode = Literal["ANALYSIS_FAILED", "ANALYSIS_TIMEOUT", "LLM_UNAVAILABLE"]


class AnalysisFailureDetails(BaseModel):
    code: AnalysisFailureCode
    message: Annotated[str, Field(min_length=1)]


class AnalysisFailedResponse(AnalysisSnapshot):
    status: Literal["failed"] = "failed"
    stage: None = None
    progress: None = None
    summary: None = None
    issues: Annotated[list[Issue], Field(max_length=0)] = Field(default_factory=list)
    error: AnalysisFailureDetails


AnalysisResponse = Annotated[
    AnalysisPendingResponse
    | AnalysisProcessingResponse
    | AnalysisCompletedResponse
    | AnalysisFailedResponse,
    Field(discriminator="status"),
]
