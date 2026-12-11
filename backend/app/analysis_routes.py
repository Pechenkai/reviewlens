from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from .schemas import (
    AnalysisAcceptedResponse,
    AnalysisCreateRequest,
    AnalysisResponse,
    AnalysisReusedResponse,
    ApiError,
    Identifier,
    IssueDetails,
)

router = APIRouter()
VALIDATION_ERROR = {"model": ApiError, "description": "Запрос не соответствует схеме."}
INTERNAL_ERROR = {"model": ApiError, "description": "Внутренняя ошибка сервиса."}
NOT_FOUND = {"model": ApiError, "description": "Запрошенная запись не найдена."}


@router.post(
    "/api/analysis",
    operation_id="createAnalysis",
    response_model=AnalysisAcceptedResponse,
    status_code=202,
    responses={
        200: {
            "model": AnalysisReusedResponse,
            "description": "Переиспользован завершённый анализ.",
        },
        404: NOT_FOUND,
        422: VALIDATION_ERROR,
        429: {
            "model": ApiError,
            "description": "Единственный слот занят анализом другого набора.",
            "headers": {
                "Retry-After": {
                    "required": True,
                    "schema": {"type": "integer", "const": 2},
                }
            },
        },
        500: INTERNAL_ERROR,
        503: {"model": ApiError, "description": "Запуск анализа сейчас недоступен."},
    },
)
async def create_analysis(
    body: AnalysisCreateRequest, request: Request
) -> AnalysisAcceptedResponse | JSONResponse:
    result = request.app.state.analyses.start(
        body.dataset_id, request.app.state.datasets
    )
    if result.status == "completed":
        return JSONResponse(status_code=200, content=result.model_dump())
    return result


@router.get(
    "/api/analysis/{analysis_id}",
    operation_id="getAnalysis",
    response_model=AnalysisResponse,
    responses={
        200: {
            "headers": {
                "Cache-Control": {
                    "required": True,
                    "schema": {"type": "string", "const": "no-store"},
                }
            }
        },
        404: NOT_FOUND,
        422: VALIDATION_ERROR,
        500: INTERNAL_ERROR,
    },
)
async def get_analysis(
    analysis_id: Identifier, request: Request, response: Response
) -> AnalysisResponse:
    result = request.app.state.analyses.get(analysis_id)
    response.headers["Cache-Control"] = "no-store"
    return result.snapshot


@router.get(
    "/api/analysis/{analysis_id}/issues/{issue_id}",
    operation_id="getIssueDetails",
    response_model=IssueDetails,
    responses={
        404: NOT_FOUND,
        409: {"model": ApiError, "description": "Анализ не завершён."},
        422: VALIDATION_ERROR,
        500: INTERNAL_ERROR,
    },
)
async def get_issue_details(
    analysis_id: Identifier, issue_id: Identifier, request: Request
) -> IssueDetails:
    return request.app.state.analyses.issue(analysis_id, issue_id)
