from dataclasses import replace
from math import ceil

import httpx
from pydantic import BaseModel

from reviewlens_ml import PipelineConfig, ReviewInput, analyze
from reviewlens_ml.llm.client import LLMCompletion, LLMError
from reviewlens_ml.llm.free_routes import require_supported_free_route
from reviewlens_ml.llm.openai_compatible import (
    OpenAICompatibleClient,
    OpenAICompatibleSettings,
)

from .analysis import AnalysisRunner, LLMUnavailable


class ProviderClient(OpenAICompatibleClient):
    async def complete(
        self, *, instructions: str, payload: str, schema: type[BaseModel]
    ) -> LLMCompletion:
        try:
            return await super().complete(
                instructions=instructions, payload=payload, schema=schema
            )
        except LLMError:
            raise LLMUnavailable from None


def configured_runner(timeout_seconds: float) -> AnalysisRunner:
    try:
        settings = OpenAICompatibleSettings.from_env()
        require_supported_free_route(settings)
        # AnalysisStore owns the public deadline measured from acceptance.
        config = replace(
            PipelineConfig.from_env(), timeout_seconds=ceil(timeout_seconds) + 1
        )
    except (LLMError, ValueError):
        raise LLMUnavailable from None

    async def run(dataset, on_stage):
        reviews = [
            ReviewInput.model_validate(review.model_dump())
            for review in dataset.reviews
        ]
        async with httpx.AsyncClient(follow_redirects=False) as http:
            client = ProviderClient(settings, http)
            return await analyze(reviews, config, client=client, on_stage=on_stage)

    return run
