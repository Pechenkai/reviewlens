import asyncio
from unittest.mock import Mock

import pytest
from httpx import ASGITransport, AsyncClient

from app import main
from app.main import MAX_STORED_DATASETS, create_app
from app.reviews import MAX_CSV_BYTES

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def application():
    return create_app()


@pytest.fixture
async def client(application):
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://testserver"
    ) as test_client:
        yield test_client


async def upload(client, data, filename="reviews.csv"):
    return await client.post(
        "/api/reviews/upload", files={"file": (filename, data, "text/plain")}
    )


async def test_health_and_cors(client, monkeypatch):
    assert (await client.get("/health")).json() == {"status": "ok"}
    origin = "http://localhost:3000"
    monkeypatch.setenv("REVIEWLENS_FRONTEND_ORIGIN", origin)
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://testserver"
    ) as configured:
        preflight = await configured.options(
            "/api/reviews/upload",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["Access-Control-Allow-Origin"] == origin
        response = await configured.get("/health", headers={"Origin": origin})
        assert response.headers["Access-Control-Expose-Headers"] == "Retry-After"


async def test_import_preserves_text_duplicates_and_distinct_dataset_ids(client):
    data = (
        "\ufeffid,text,rating,date,url,other\r\n"
        'duplicate,"  После обновления, ""ошибка""\r\nВторая строка  ",1,2026-12-01,,yes\r\n'
        'duplicate,"  После обновления, ""ошибка""\r\nВторая строка  ",1,2026-12-01,,yes\r\n'
        "\r\n"
        "another,Works well,,,,no\r\n"
    ).encode()
    response = await upload(client, data, "reviews.CSV")
    assert response.status_code == 200
    result = response.json()
    assert result["filename"] == "reviews.CSV"
    assert result["total_reviews"] == 3
    assert result["average_rating"] == 1
    first, duplicate, unrated = result["preview"]
    assert (
        first["text"]
        == duplicate["text"]
        == '  После обновления, "ошибка"\r\nВторая строка  '
    )
    assert first["id"] != duplicate["id"]
    assert first["date"] == "2026-12-01"
    assert {key: unrated[key] for key in ("rating", "date", "url")} == dict.fromkeys(
        ("rating", "date", "url")
    )
    assert (await upload(client, data)).json()["dataset_id"] != result["dataset_id"]


async def test_preview_only_contains_first_ten_but_average_uses_full_dataset(
    client, application
):
    data = b"text,rating\n" + b"Positive,5\n" * 10 + b"Last review,1\n" + b"Unrated,\n"
    response = await upload(client, data)
    assert response.status_code == 200
    result = response.json()
    assert result["total_reviews"] == 12
    assert result["average_rating"] == pytest.approx(51 / 11)
    assert len(result["preview"]) == 10
    assert all(review["text"] == "Positive" for review in result["preview"])
    saved = application.app.state.datasets[result["dataset_id"]]
    assert [r.text for r in saved.reviews[-2:]] == ["Last review", "Unrated"]


async def test_optional_columns_can_be_absent_and_url_source_is_preserved(client):
    result = (await upload(client, b"text\nWorks\n")).json()
    assert result["average_rating"] is None
    assert result["preview"][0]["rating"] is None
    url = "https://example.test/REV?from=csv"
    result = (await upload(client, f"text,url\nWorks,{url}\n".encode())).json()
    assert result["preview"][0]["url"] == url


@pytest.mark.parametrize(
    ("data", "filename", "status", "code"),
    [
        (b"text\nWorks\n", "reviews.txt", 422, "INVALID_FILE_TYPE"),
        (b"text\n\xff\n", "reviews.csv", 400, "INVALID_CSV"),
        (b"review\nWorks\n", "reviews.csv", 400, "INVALID_CSV"),
        (b"text,text\na,b\n", "reviews.csv", 400, "INVALID_CSV"),
        (b"text,\na,b\n", "reviews.csv", 400, "INVALID_CSV"),
        (b'text\n"Unterminated\n', "reviews.csv", 400, "INVALID_CSV"),
        (b"text\n\n", "reviews.csv", 422, "EMPTY_DATASET"),
        (b"text\nWorks\n   \n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text,rating\nWorks,5,x\n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text,rating\nWorks,5\nBroken,6\n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text,date\nWorks,20260229\n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text,date\nWorks,20261201\n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text,url\nWorks,ftp://example.org\n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text,url\nWorks,https://\n", "reviews.csv", 422, "INVALID_CSV"),
        (
            b"text,url\nWorks,https://example.test/a|b\n",
            "reviews.csv",
            422,
            "INVALID_CSV",
        ),
        (
            b"text,url\nWorks,http://example.test/a%zz\n",
            "reviews.csv",
            422,
            "INVALID_CSV",
        ),
        (
            rb"text,url" + b"\n" + rb"Works,https://example.test/a\b" + b"\n",
            "reviews.csv",
            422,
            "INVALID_CSV",
        ),
        (b"text,url\nWorks,https:///example.org\n", "reviews.csv", 422, "INVALID_CSV"),
        (b"text\n" + b"Entry\n" * 1001, "reviews.csv", 413, "TOO_MANY_REVIEWS"),
    ],
)
async def test_invalid_csv_errors_are_atomic(
    client, application, data, filename, status, code
):
    response = await upload(client, data, filename)
    assert response.status_code == status
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    assert list(body) == ["error"]
    assert not application.app.state.datasets


async def test_file_limit_checks_payload_bytes_not_multipart_envelope(client):
    data = b"text\n" + b"A" * (MAX_CSV_BYTES - len(b"text\n"))
    response = await upload(client, data)
    assert response.status_code == 200
    assert response.json()["total_reviews"] == 1
    response = await upload(client, data + b"A")
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


async def test_record_limit_accepts_exactly_one_thousand_rows(client):
    result = await upload(client, b"text\n" + b"Entry\n" * 1000)
    assert result.status_code == 200
    assert result.json()["total_reviews"] == 1000


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"files": {"other": ("reviews.csv", b"text\nWorks")}},
        {"files": [("file", ("reviews.csv", b"text\nWorks"))] * 2},
        {
            "files": {"file": ("reviews.csv", b"text\nWorks")},
            "data": {"other": "ignored"},
        },
        {"content": b"bad", "headers": {"Content-Type": "multipart/form-data"}},
    ],
)
async def test_malformed_upload_uses_api_error(client, kwargs):
    response = await client.post("/api/reviews/upload", **kwargs)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_dataset_retention_is_bounded_even_with_concurrent_uploads(
    client, application
):
    data = b"text\nEntry\n"
    first_id = (await upload(client, data)).json()["dataset_id"]
    responses = await asyncio.gather(
        *(upload(client, data) for _ in range(MAX_STORED_DATASETS))
    )
    ids = {response.json()["dataset_id"] for response in responses}
    store = application.app.state.datasets
    assert set(store) == ids
    assert len(store) == MAX_STORED_DATASETS
    assert first_id not in store


async def test_openapi_documents_multipart_and_normalized_http_errors(client):
    spec = (await client.get("/openapi.json")).json()
    assert spec["info"]["version"] == "1.0.0"
    operation = spec["paths"]["/api/reviews/upload"]["post"]
    body = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert body["required"] == ["file"]
    assert body["properties"]["file"]["format"] == "binary"
    assert set(operation["responses"]) == {"200", "400", "413", "422", "500"}
    for status in ("400", "413", "422", "500"):
        schema = operation["responses"][status]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ApiError"}


async def test_unexpected_error_still_has_cors_and_public_error_shape(monkeypatch):
    origin = "http://localhost:3000"
    monkeypatch.setenv("REVIEWLENS_FRONTEND_ORIGIN", origin)
    monkeypatch.setattr(
        main, "parse_csv", Mock(side_effect=RuntimeError("internal detail"))
    )
    async with AsyncClient(
        transport=ASGITransport(app=create_app(), raise_app_exceptions=False),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/reviews/upload",
            headers={"Origin": origin},
            files={"file": ("sample.csv", b"text\nEntry")},
        )
    assert response.status_code == 500
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.json() == {
        "error": {"code": "INTERNAL_ERROR", "message": "Внутренняя ошибка сервиса."}
    }
