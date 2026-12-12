"""Run fixed free model profiles on one ordered CSV slice; cache complete runs."""

import argparse
import asyncio
import csv
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter, process_time

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

import reviewlens_ml
from reviewlens_ml import PipelineConfig, PipelineResult, ReviewInput, analyze
from reviewlens_ml.combined_grouping import (
    CombinedGroupResponse,
    combined_prompt,
    group_and_summarize,
)
from reviewlens_ml.extraction import extract_complaints, extraction_prompt
from reviewlens_ml.grouping import GROUP_PROMPT, GroupResponse, group_complaints
from reviewlens_ml.llm.client import LLMClient, LLMCompletion, LLMError
from reviewlens_ml.llm.free_routes import require_supported_free_route
from reviewlens_ml.llm.openai_compatible import (
    LLMAttempt,
    OpenAICompatibleClient,
    OpenAICompatibleSettings,
)
from reviewlens_ml.llm.structured import REPAIR, payload_json, request_size
from reviewlens_ml.pipeline import AnalysisStage
from reviewlens_ml.schemas import Complaint, ComplaintGroup, ExtractionResult
from reviewlens_ml.summarization import summary_prompt


class ModelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    api_key_env: str = Field(default="LLM_API_KEY", pattern=r"^[A-Z_][A-Z0-9_]*$")
    base_url: str
    model: str
    response_mode: str = "json_schema"
    openrouter_provider: str = ""
    requests_per_minute: int = 8
    max_requests: int = 24
    max_output_tokens: int = 4096
    timeout_seconds: float = 60
    max_retries: int = 3
    max_concurrency: int = 3
    batch_size: int = 20
    reasoning_effort: str | None = None

    def settings(self, api_key: str) -> OpenAICompatibleSettings:
        return OpenAICompatibleSettings(
            api_key=api_key, **self.model_dump(exclude={"name", "api_key_env"})
        )


class SavedExperiment(PipelineResult):
    fingerprint: str
    model: str
    provider_route: str
    requests: int
    generation_calls: int | None = None
    transport_retries: int | None = None
    structured_retries: int | None = None
    retry_count: int | None = None
    original_reviews: list[ReviewInput] | None = None
    stage_seconds: dict[str, float] | None = None
    configuration: dict[str, dict[str, str | int | float | None]] | None = None
    prompt_hashes: dict[str, str] | None = None
    attempts: list[LLMAttempt] | None = None
    frozen_extraction_sha256: str | None = None
    frozen_extraction_seconds: float | None = None
    full_grouping_records: bool = False
    local_cpu_seconds: float | None = None
    run_id: str | None = None


class FailedExperiment(BaseModel):
    fingerprint: str
    model: str
    reason: str
    attempts: list[LLMAttempt]
    structured_retries: int


class MeasuredRun:
    def __init__(
        self, client: OpenAICompatibleClient, *, grouping_payload: str | None = None
    ) -> None:
        self.client = client
        self.grouping_payload = grouping_payload
        self.generation_calls = 0
        self.structured_retries = 0
        self.stage_started: dict[AnalysisStage, float] = {}
        self.grouping_finished: float | None = None

    async def complete(
        self, *, instructions: str, payload: str, schema: type[BaseModel]
    ) -> LLMCompletion:
        self.generation_calls += 1
        self.structured_retries += instructions.endswith(REPAIR)
        if self.grouping_payload is not None and schema in (
            GroupResponse,
            CombinedGroupResponse,
        ):
            payload = self.grouping_payload
        return await self.client.complete(
            instructions=instructions, payload=payload, schema=schema
        )

    def on_stage(self, stage: AnalysisStage) -> None:
        self.stage_started[stage] = perf_counter()

    async def group(
        self, complaints: list[Complaint], client: LLMClient, config: PipelineConfig
    ) -> list[list[str]]:
        result = await group_complaints(complaints, client, config)
        self.grouping_finished = perf_counter()
        return result

    async def combined(
        self, complaints: list[Complaint], client: LLMClient, config: PipelineConfig
    ) -> list[ComplaintGroup]:
        return await group_and_summarize(complaints, client, config)

    def durations(self, *, variant: str) -> dict[str, float]:
        stopped = perf_counter()
        start = self.stage_started
        timings = {
            "preprocessing": start["extraction"] - start["preprocessing"],
            "extraction": start["clustering"] - start["extraction"],
            "aggregation": stopped - start["aggregation"],
        }
        if variant == "a2":
            timings["grouping_summarization"] = (
                start["aggregation"] - start["clustering"]
            )
        else:
            assert self.grouping_finished is not None
            timings["grouping"] = self.grouping_finished - start["clustering"]
            timings["summarization"] = start["aggregation"] - self.grouping_finished
        return timings


def load_reviews(
    path: Path, count: int, selected_ids: set[str] | None = None
) -> list[ReviewInput]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [
            row
            for row in csv.DictReader(stream)
            if selected_ids is None or row["id"] in selected_ids
        ]
    if selected_ids is not None and (
        len(rows) != len(selected_ids) or {row["id"] for row in rows} != selected_ids
    ):
        raise ValueError("CSV не совпадает с выбранным разбиением manifest.")
    rows = rows[:count]
    if len(rows) != count:
        raise ValueError(f"В CSV меньше {count} отзывов.")
    return [
        ReviewInput(
            id=row["id"],
            text=row["text"],
            rating=row.get("rating") or None,
            date=row.get("date") or None,
            url=row.get("url") or None,
        )
        for row in rows
    ]


def configuration(
    settings: OpenAICompatibleSettings, config: PipelineConfig
) -> dict[str, dict[str, str | int | float | None]]:
    settings_snapshot = asdict(settings)
    del settings_snapshot["api_key"]
    return {"llm": settings_snapshot, "pipeline": asdict(config)}


def prompt_hashes(config: PipelineConfig | None = None) -> dict[str, str]:
    config = config or PipelineConfig()
    prompts = {
        "extraction": extraction_prompt(config.prompt_version),
        "structured_repair": REPAIR,
    }
    if config.variant == "a2":
        prompts["grouping_summarization"] = combined_prompt(config.prompt_version)
    else:
        prompts["grouping"] = GROUP_PROMPT
        prompts["summarization"] = summary_prompt(config.prompt_version)
    return {
        stage: hashlib.sha256(prompt.encode()).hexdigest()
        for stage, prompt in prompts.items()
    }


def load_frozen_extraction(
    path: Path, reviews: list[ReviewInput]
) -> tuple[list[ExtractionResult], str, str | None, float | None]:
    artifact = SavedExperiment.model_validate_json(path.read_bytes())
    if artifact.original_reviews != reviews:
        raise ValueError(
            "Замороженное извлечение и выбранные исходные отзывы различаются."
        )
    serialized = TypeAdapter(list[ExtractionResult]).dump_json(artifact.extraction)
    return (
        artifact.extraction,
        hashlib.sha256(serialized).hexdigest(),
        (artifact.prompt_hashes or {}).get("extraction"),
        (artifact.stage_seconds or {}).get("extraction"),
    )


def fingerprint(
    reviews: list[ReviewInput],
    settings: OpenAICompatibleSettings,
    config: PipelineConfig,
    *,
    extraction_sha256: str | None = None,
    extraction_prompt_sha256: str | None = None,
    frozen_extraction_seconds: float | None = None,
    full_grouping_records: bool = False,
    run_id: str | None = None,
) -> str:
    metadata = {
        "reviews": [review.model_dump(mode="json") for review in reviews],
        "settings": configuration(settings, config)["llm"],
        "pipeline": asdict(config),
        "extraction_sha256": extraction_sha256,
        "extraction_prompt_sha256": extraction_prompt_sha256,
        "frozen_extraction_seconds": frozen_extraction_seconds,
        "run_id": run_id,
    }
    if full_grouping_records:
        metadata["grouping_input"] = "full-records-v1"
    digest = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode())
    package = Path(reviewlens_ml.__file__).parent
    for source in sorted(package.rglob("*.py")):
        digest.update(str(source.relative_to(package)).encode())
        digest.update(source.read_bytes())
    return digest.hexdigest()


def write_atomically(path: Path, result: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        try:
            stream.write(result.model_dump_json(indent=2).encode())
            stream.close()
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)


async def compare(args: argparse.Namespace) -> None:
    full_grouping_records = getattr(args, "full_grouping_records", False)
    if full_grouping_records and args.frozen_extraction is None:
        raise ValueError("--full-grouping-records требует --frozen-extraction.")
    selected = None
    if args.split:
        ids = json.loads(args.manifest.read_text())["review_ids"][args.split]
        selected = set(ids)
        if len(selected) != len(ids):
            raise ValueError("В разбиении manifest найдены повторяющиеся ID.")
    reviews = load_reviews(args.input, args.count, selected)
    variant = args.variant
    if variant == "a2" and args.frozen_extraction is None:
        raise ValueError("Для A2 передайте --frozen-extraction с общим набором жалоб.")
    frozen, extraction_sha256, extraction_prompt_sha256, frozen_extraction_seconds = (
        load_frozen_extraction(args.frozen_extraction, reviews)
        if args.frozen_extraction
        else (None, None, None, None)
    )
    grouping_payload = (
        payload_json(
            "complaints",
            [
                {
                    "id": complaint.id,
                    "review_id": complaint.review_id,
                    "description": complaint.description,
                    "evidence": complaint.evidence,
                }
                for review in frozen
                for complaint in review.complaints
            ],
        )
        if full_grouping_records and frozen is not None
        else None
    )

    async def extract(items, client, config):
        if frozen is not None:
            return frozen
        return await extract_complaints(items, client, config)

    profiles = TypeAdapter(list[ModelProfile]).validate_json(args.profiles.read_bytes())
    if not profiles or len({p.name for p in profiles}) != len(profiles):
        raise ValueError("Нужен непустой список профилей с уникальными именами.")
    async with httpx.AsyncClient(follow_redirects=False) as http:
        for profile in profiles:
            key = os.getenv(profile.api_key_env, "").strip()
            # Cache fingerprints are independent of credentials and can be replayed offline.
            settings = profile.settings(key or "cache-only")
            require_supported_free_route(settings)
            config = replace(
                PipelineConfig.from_env(),
                batch_size=settings.batch_size,
                max_concurrency=settings.max_concurrency,
                prompt_version=args.prompt_version,
                variant=variant,
            )
            if grouping_payload is not None:
                # The full-record benchmark deliberately makes one ordered grouping
                # request. Reject oversize input before the standard A1 can batch it.
                instructions, schema = (
                    (combined_prompt(config.prompt_version), CombinedGroupResponse)
                    if variant == "a2"
                    else (GROUP_PROMPT, GroupResponse)
                )
                if (
                    request_size(instructions, grouping_payload, schema)
                    > config.max_input_bytes
                ):
                    raise ValueError(
                        "Полный список жалоб превышает лимит одного запроса группировки."
                    )
            version = fingerprint(
                reviews,
                settings,
                config,
                extraction_sha256=extraction_sha256,
                extraction_prompt_sha256=extraction_prompt_sha256,
                frozen_extraction_seconds=frozen_extraction_seconds,
                full_grouping_records=full_grouping_records,
                run_id=args.run_id,
            )
            path = args.cache_dir / f"{version}.json"
            if path.exists():
                result = SavedExperiment.model_validate_json(path.read_bytes())
                if (
                    result.fingerprint != version
                    or result.full_grouping_records != full_grouping_records
                ):
                    raise ValueError(
                        "Отпечаток записи кеша не совпадает с экспериментом."
                    )
                print(f"{profile.name}: кеш, 0 новых запросов, {path}")
                continue
            if not args.confirm_free_network or not key:
                raise LLMError(
                    f"Для {profile.name} нужны --confirm-free-network и {profile.api_key_env}."
                )
            client = OpenAICompatibleClient(settings, http)
            run = MeasuredRun(client, grouping_payload=grouping_payload)
            cpu_started = process_time() if full_grouping_records else None
            try:
                result = await analyze(
                    reviews,
                    config,
                    client=run,
                    extractor=extract,
                    grouper=run.group,
                    combined_grouper=run.combined,
                    on_stage=run.on_stage,
                )
            except LLMError as error:
                failed_path = args.cache_dir / f"{version}.failed.json"
                write_atomically(
                    failed_path,
                    FailedExperiment(
                        fingerprint=version,
                        model=settings.model,
                        reason=type(error).__name__,
                        attempts=list(client.attempts),
                        structured_retries=run.structured_retries,
                    ),
                )
                print(f"{profile.name}: диагностика сбоя сохранена в {failed_path}")
                raise
            local_cpu_seconds = (
                process_time() - cpu_started if cpu_started is not None else None
            )
            stage_seconds = run.durations(variant=variant)
            transport_retries = client.requests_used - run.generation_calls
            hashes = prompt_hashes(config)
            if frozen is not None:
                hashes.pop("extraction")
                if extraction_prompt_sha256 is not None:
                    hashes["extraction"] = extraction_prompt_sha256
            saved = SavedExperiment(
                **result.model_dump(),
                fingerprint=version,
                model=settings.model,
                provider_route=settings.openrouter_provider or settings.base_url,
                requests=client.requests_used,
                generation_calls=run.generation_calls,
                transport_retries=transport_retries,
                structured_retries=run.structured_retries,
                retry_count=transport_retries + run.structured_retries,
                original_reviews=reviews,
                stage_seconds=stage_seconds,
                configuration=configuration(settings, config),
                prompt_hashes=hashes,
                attempts=list(client.attempts),
                frozen_extraction_sha256=extraction_sha256,
                frozen_extraction_seconds=frozen_extraction_seconds,
                full_grouping_records=full_grouping_records,
                local_cpu_seconds=local_cpu_seconds,
                run_id=args.run_id,
            )
            write_atomically(path, saved)
            print(
                f"{profile.name}: {saved.requests} запросов, "
                f"{saved.usage.input_tokens}/{saved.usage.output_tokens} токенов"
                f"{' (частичные данные)' if not saved.usage.reported else ''}, "
                f"{saved.summary.duration_seconds:.1f} с, {path}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--split", choices=("tuning", "evaluation", "demo"))
    parser.add_argument(
        "--manifest", type=Path, default=Path("experiments/data/manifest.json")
    )
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--variant", choices=("a1", "a2"), default="a1")
    parser.add_argument("--prompt-version", choices=("v1", "v2"), default="v1")
    parser.add_argument("--frozen-extraction", type=Path)
    parser.add_argument(
        "--full-grouping-records",
        action="store_true",
        help="Send identical four-field frozen complaint records to A1 and A2.",
    )
    parser.add_argument("--run-id", help="Явный идентификатор независимого прогона.")
    parser.add_argument(
        "--count", type=int, default=10, choices=range(1, 201), metavar="1..200"
    )
    parser.add_argument("--cache-dir", type=Path, default=Path("experiments/.cache"))
    parser.add_argument("--confirm-free-network", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(compare(args))
    except ValidationError:
        parser.exit(
            1,
            "Некорректный формат CSV, профиля или кеша. Ключи задаются только через окружение.\n",
        )
    except (LLMError, ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"Эксперимент остановлен: {error}\n")


if __name__ == "__main__":
    main()
