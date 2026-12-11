"""Opt-in probes for an explicitly selected free model."""

import argparse
import asyncio
from time import perf_counter

import httpx

from reviewlens_ml.config import PipelineConfig
from reviewlens_ml.extraction import extract_complaints
from reviewlens_ml.llm.client import LLMError
from reviewlens_ml.llm.free_routes import require_supported_free_route
from reviewlens_ml.llm.openai_compatible import (
    OpenAICompatibleClient,
    OpenAICompatibleSettings,
)
from reviewlens_ml.pipeline import TrackingClient
from reviewlens_ml.schemas import ReviewInput


async def run(probe: str, settings: OpenAICompatibleSettings) -> None:
    require_supported_free_route(settings)
    async with httpx.AsyncClient(follow_redirects=False) as http:
        if probe == "availability":
            try:
                response = await http.get(
                    settings.base_url.rstrip("/") + "/models",
                    headers={"Authorization": f"Bearer {settings.api_key}"},
                    timeout=settings.timeout_seconds,
                )
                if not response.is_success:
                    raise LLMError(
                        f"Каталог моделей вернул HTTP {response.status_code}."
                    )
                known = {
                    item["id"].removeprefix("models/")
                    for item in response.json()["data"]
                }
            except (
                httpx.TransportError,
                KeyError,
                TypeError,
                ValueError,
                AttributeError,
            ):
                raise LLMError(
                    "Каталог моделей недоступен или имеет неожиданный формат."
                ) from None
            if settings.model not in known:
                raise LLMError("Настроенная модель отсутствует в каталоге аккаунта.")
            print(f"Модель доступна в каталоге: {settings.model}")
            return

        client = OpenAICompatibleClient(settings, http)
        tracker = TrackingClient(client)
        samples = [
            ReviewInput(
                id="broken", text="The app crashes when I open settings.", rating=5
            ),
            ReviewInput(id="positive", text="Works great, thank you.", rating=5),
        ]
        started = perf_counter()
        extracted = await extract_complaints(
            samples, tracker, PipelineConfig.from_env()
        )
        if not extracted[0].complaints or extracted[1].complaints:
            raise LLMError(
                "Схема валидна, но результат не прошёл содержательную проверку smoke."
            )
        print(
            f"Режим {settings.response_mode} и точные evidence проверены. "
            f"Запросов: {client.requests_used}, время: {perf_counter() - started:.2f} с."
        )
        print(
            f"Токены: {tracker.input_tokens} вход / {tracker.output_tokens} выход."
            if tracker.usage_reported
            else "Провайдер не отчитался об использовании токенов по всем запросам."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", choices=("availability", "structured"))
    parser.add_argument("--confirm-free-network", action="store_true")
    args = parser.parse_args()
    if not args.confirm_free_network:
        parser.error("Нужен --confirm-free-network и аккаунт без платного биллинга.")
    try:
        asyncio.run(run(args.probe, OpenAICompatibleSettings.from_env()))
    except (LLMError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
