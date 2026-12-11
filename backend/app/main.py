import os
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from .analysis import AnalysisRunner, AnalysisStore
from .analysis_adapter import configured_runner
from .analysis_routes import router as analysis_router
from .errors import (
    ApiException,
    handle_api_exception,
    handle_internal_error,
    handle_request_validation,
)
from .reviews import MAX_CSV_BYTES, ImportedDataset, parse_csv
from .schemas import ApiError, DatasetUploadResponse, HealthResponse

MAX_STORED_DATASETS = 16
MAX_STORED_ANALYSES = 8
DEMO_CSV = Path(__file__).resolve().parents[1] / "experiments" / "data" / "demo.csv"
UPLOAD_ERRORS = {
    400: {
        "model": ApiError,
        "description": "Неверная кодировка, синтаксис или заголовок CSV.",
    },
    413: {"model": ApiError, "description": "Превышен лимит файла или записей."},
    422: {
        "model": ApiError,
        "description": "Запрос или данные CSV не прошли валидацию.",
    },
    500: {"model": ApiError, "description": "Внутренняя ошибка сервиса."},
}
UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "additionalProperties": False,
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


def create_app(
    *,
    analysis_runner: AnalysisRunner | None = None,
    analysis_timeout_seconds: float | None = None,
    analysis_retention: int = MAX_STORED_ANALYSES,
) -> CORSMiddleware:
    timeout = (
        float(os.getenv("ANALYSIS_TIMEOUT_SECONDS", "300"))
        if analysis_timeout_seconds is None
        else analysis_timeout_seconds
    )

    def runner_factory() -> AnalysisRunner:
        return (
            analysis_runner
            if analysis_runner is not None
            else configured_runner(timeout)
        )

    analyses = AnalysisStore(
        runner_factory, timeout_seconds=timeout, retention=analysis_retention
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await analyses.shutdown()

    app = FastAPI(title="ReviewLens MVP API", version="1.0.0", lifespan=lifespan)
    app.state.analyses = analyses
    app.state.datasets = OrderedDict[str, ImportedDataset]()
    app.add_exception_handler(ApiException, handle_api_exception)
    app.add_exception_handler(RequestValidationError, handle_request_validation)
    app.add_exception_handler(Exception, handle_internal_error)

    @app.get("/health", response_model=HealthResponse, operation_id="getHealth")
    async def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app.post(
        "/api/reviews/upload",
        response_model=DatasetUploadResponse,
        operation_id="uploadReviews",
        responses=UPLOAD_ERRORS,
        openapi_extra=UPLOAD_BODY,
    )
    async def upload_reviews(request: Request) -> DatasetUploadResponse:
        try:
            async with request.form(max_files=1, max_fields=0) as form:
                file = form.get("file")
                if not isinstance(file, UploadFile):
                    raise ApiException(
                        422, "VALIDATION_ERROR", "Добавьте CSV в поле file."
                    )
                if file.size is not None and file.size > MAX_CSV_BYTES:
                    raise ApiException(
                        413,
                        "FILE_TOO_LARGE",
                        "CSV-файл превышает лимит 5 000 000 байт.",
                    )
                data = await file.read(MAX_CSV_BYTES + 1)
                filename = file.filename or ""
        except (HTTPException, MultiPartException):
            raise ApiException(
                422, "VALIDATION_ERROR", "Не удалось прочитать multipart-запрос."
            ) from None

        dataset = await run_in_threadpool(parse_csv, filename, data)
        return save_dataset(request, dataset)

    @app.post(
        "/api/reviews/demo",
        operation_id="loadDemoReviews",
        response_model=DatasetUploadResponse,
        responses={500: UPLOAD_ERRORS[500]},
    )
    async def load_demo_reviews(request: Request) -> DatasetUploadResponse:
        dataset = await run_in_threadpool(load_demo_dataset)
        return save_dataset(request, dataset)

    app.include_router(analysis_router)

    # Wrap FastAPI so even responses from ServerErrorMiddleware get CORS headers.
    return CORSMiddleware(
        app,
        allow_origins=[
            os.getenv("REVIEWLENS_FRONTEND_ORIGIN", "http://localhost:5173")
        ],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        expose_headers=["Retry-After"],
    )


def load_demo_dataset() -> ImportedDataset:
    return parse_csv(DEMO_CSV.name, DEMO_CSV.read_bytes())


def save_dataset(request: Request, dataset: ImportedDataset) -> DatasetUploadResponse:
    response = dataset.preview()
    datasets = request.app.state.datasets
    # Mutation cannot interleave with another handler on the same event loop.
    datasets[response.dataset_id] = dataset
    if len(datasets) > MAX_STORED_DATASETS:
        datasets.popitem(last=False)
    return response


app = create_app()
