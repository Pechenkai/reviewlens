import os
from collections import OrderedDict

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from .errors import (
    ApiException,
    handle_api_exception,
    handle_internal_error,
    handle_request_validation,
)
from .reviews import MAX_CSV_BYTES, ImportedDataset, parse_csv
from .schemas import ApiError, DatasetUploadResponse, HealthResponse

MAX_STORED_DATASETS = 16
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


def create_app() -> CORSMiddleware:
    app = FastAPI(title="ReviewLens MVP API", version="1.0.0")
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
        response = dataset.preview()
        # There is no await during mutation, so concurrent requests cannot interleave eviction.
        datasets = request.app.state.datasets
        datasets[response.dataset_id] = dataset
        if len(datasets) > MAX_STORED_DATASETS:
            datasets.popitem(last=False)
        return response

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


app = create_app()
