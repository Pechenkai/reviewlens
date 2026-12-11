import csv
import re
from dataclasses import dataclass
from datetime import date
from io import StringIO
from statistics import mean
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import AnyHttpUrl, TypeAdapter

from .errors import ApiException
from .schemas import Dataset, DatasetUploadResponse, Review

MAX_CSV_BYTES = 5_000_000
MAX_REVIEWS = 1000
PREVIEW_SIZE = 10

# Any UTF-8 field in an accepted file fits within the file's byte limit.
csv.field_size_limit(MAX_CSV_BYTES)
http_url = TypeAdapter(AnyHttpUrl)
invalid_uri_char = re.compile(
    r"[^A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]|%(?![0-9A-Fa-f]{2})"
)


@dataclass(frozen=True)
class ImportedDataset:
    metadata: Dataset
    reviews: tuple[Review, ...]

    def preview(self) -> DatasetUploadResponse:
        return DatasetUploadResponse(
            **self.metadata.model_dump(), preview=list(self.reviews[:PREVIEW_SIZE])
        )


def parse_review(row: dict[str, str], record: int) -> Review:
    text = row["text"]
    if not text.strip():
        raise ApiException(422, "INVALID_CSV", f"Запись {record}: поле text пустое.")

    raw_rating = row.get("rating", "").strip()
    if raw_rating and raw_rating not in {"1", "2", "3", "4", "5"}:
        raise ApiException(
            422, "INVALID_CSV", f"Запись {record}: rating должен быть от 1 до 5."
        )

    raw_date = row.get("date", "").strip()
    published = None
    if raw_date:
        try:
            published = date.fromisoformat(raw_date)
            if published.isoformat() != raw_date:
                raise ValueError
        except ValueError:
            raise ApiException(
                422,
                "INVALID_CSV",
                f"Запись {record}: ожидается дата в формате YYYY-MM-DD.",
            ) from None

    url = row.get("url", "").strip()
    if url:
        try:
            if not url.lower().startswith(
                ("http://", "https://")
            ) or invalid_uri_char.search(url):
                raise ValueError
            if not urlsplit(url).hostname:
                raise ValueError
            http_url.validate_python(url)
        except ValueError:
            raise ApiException(
                422,
                "INVALID_CSV",
                f"Запись {record}: ожидается абсолютная ссылка HTTP(S).",
            ) from None

    return Review(
        id=uuid4().hex,
        text=text,
        rating=int(raw_rating) if raw_rating else None,
        date=published,
        url=url or None,
    )


def parse_csv(filename: str, data: bytes) -> ImportedDataset:
    if not filename.lower().endswith(".csv"):
        raise ApiException(
            422, "INVALID_FILE_TYPE", "Выберите файл с расширением .csv."
        )
    if len(data) > MAX_CSV_BYTES:
        raise ApiException(
            413, "FILE_TOO_LARGE", "CSV-файл превышает лимит 5 000 000 байт."
        )

    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ApiException(
            400, "INVALID_CSV", "Ожидается CSV-файл в кодировке UTF-8."
        ) from None

    reviews: list[Review] = []
    try:
        rows = csv.reader(StringIO(text, newline=""), strict=True)
        headers = next((row for row in rows if row), [])
        if "text" not in headers:
            raise ApiException(
                400, "INVALID_CSV", "CSV-файл не содержит обязательную колонку text."
            )
        if len(set(headers)) != len(headers) or any(
            not name.strip() for name in headers
        ):
            raise ApiException(
                400,
                "INVALID_CSV",
                "Названия колонок должны быть непустыми и уникальными.",
            )

        for fields in rows:
            if not fields:
                continue
            if len(reviews) == MAX_REVIEWS:
                raise ApiException(
                    413, "TOO_MANY_REVIEWS", "CSV содержит более 1000 отзывов."
                )
            record = len(reviews) + 1
            if len(fields) != len(headers):
                raise ApiException(
                    422,
                    "INVALID_CSV",
                    f"Запись {record}: число полей отличается от заголовка.",
                )
            reviews.append(
                parse_review(dict(zip(headers, fields, strict=True)), record)
            )
    except csv.Error:
        raise ApiException(
            400, "INVALID_CSV", "CSV содержит синтаксическую ошибку."
        ) from None

    if not reviews:
        raise ApiException(422, "EMPTY_DATASET", "CSV не содержит отзывов.")
    ratings = [review.rating for review in reviews if review.rating is not None]
    metadata = Dataset(
        dataset_id=uuid4().hex,
        filename=filename,
        total_reviews=len(reviews),
        average_rating=mean(ratings) if ratings else None,
    )
    return ImportedDataset(metadata=metadata, reviews=tuple(reviews))
