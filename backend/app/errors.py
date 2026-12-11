from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .schemas import ApiError, ErrorCode, ErrorDetails


class ApiException(Exception):
    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.headers = headers
        self.error = ApiError(error=ErrorDetails(code=code, message=message))


async def handle_api_exception(_: Request, exc: ApiException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code, content=exc.error.model_dump(), headers=exc.headers
    )


async def handle_request_validation(
    _: Request, __: RequestValidationError
) -> JSONResponse:
    error = ApiException(
        422, "VALIDATION_ERROR", "Запрос не соответствует формату API."
    )
    return JSONResponse(status_code=error.status_code, content=error.error.model_dump())


async def handle_internal_error(_: Request, __: Exception) -> JSONResponse:
    error = ApiException(500, "INTERNAL_ERROR", "Внутренняя ошибка сервиса.")
    return JSONResponse(status_code=error.status_code, content=error.error.model_dump())
