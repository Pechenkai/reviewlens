import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence

from pydantic import BaseModel, ConfigDict

from ..config import PipelineConfig
from .client import LLMClient, LLMError

PayloadItem = dict[str, str]
REPAIR = "\nПредыдущий ответ не прошёл проверку. Верни корректный JSON со всеми ожидаемыми ID."


class StructuredResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def payload_json(key: str, items: Sequence[PayloadItem]) -> str:
    return json.dumps({key: items}, ensure_ascii=False, separators=(",", ":"))


def request_size(instructions: str, payload: str, schema: type[BaseModel]) -> int:
    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    return sum(
        len(part.encode()) for part in (instructions, REPAIR, payload, schema_json)
    )


def batches(
    items: Sequence[PayloadItem],
    *,
    key: str,
    instructions: str,
    schema: type[BaseModel],
    max_input_bytes: int,
    max_items: int,
) -> list[list[PayloadItem]]:
    fixed = request_size(instructions, payload_json(key, []), schema)
    result: list[list[PayloadItem]] = []
    batch: list[PayloadItem] = []
    size = fixed
    for item in items:
        item_size = len(
            json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()
        )
        if fixed + item_size > max_input_bytes:
            raise LLMError("Одна запись превышает лимит контекста ML-запроса.")
        if batch and (
            len(batch) == max_items or size + 1 + item_size > max_input_bytes
        ):
            result.append(batch)
            batch = []
            size = fixed
        size += item_size + bool(batch)
        batch.append(item)
    if batch:
        result.append(batch)
    return result


async def validated_call[S: BaseModel, R](
    client: LLMClient,
    config: PipelineConfig,
    *,
    instructions: str,
    payload: str,
    schema: type[S],
    validate: Callable[[S], R],
) -> R:
    if request_size(instructions, payload, schema) > config.max_input_bytes:
        raise LLMError("Превышен лимит контекста ML-запроса.")
    for suffix in ("", REPAIR):
        answer = await client.complete(
            instructions=instructions + suffix, payload=payload, schema=schema
        )
        try:
            return validate(schema.model_validate_json(answer.content))
        except ValueError:
            continue
    raise LLMError(
        "Модель дважды вернула результат, не соответствующий схеме или исходным данным."
    )


async def ordered_concurrent[T, R](
    items: Sequence[T], limit: int, perform: Callable[[T], Awaitable[R]]
) -> list[R]:
    semaphore = asyncio.Semaphore(limit)

    async def work(item: T) -> R:
        async with semaphore:
            return await perform(item)

    pending = [asyncio.create_task(work(item)) for item in items]
    try:
        return await asyncio.gather(*pending)
    except BaseException:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        raise
