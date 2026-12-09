from datetime import date as CalendarDate
from typing import Annotated, Literal

from pydantic import BaseModel, Field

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
