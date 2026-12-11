import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from math import isfinite
from uuid import uuid4

from reviewlens_ml.llm.client import LLMError
from reviewlens_ml.pipeline import AnalysisStage
from reviewlens_ml.schemas import PipelineResult

from .errors import ApiException
from .reviews import ImportedDataset
from .schemas import (
    AnalysisAcceptedResponse,
    AnalysisCompletedResponse,
    AnalysisFailedResponse,
    AnalysisFailureCode,
    AnalysisFailureDetails,
    AnalysisPendingResponse,
    AnalysisProcessingResponse,
    AnalysisReusedResponse,
    AnalysisSummary,
    Issue,
    IssueDetails,
    IssueReview,
)

AnalysisRunner = Callable[
    [ImportedDataset, Callable[[AnalysisStage], None]], Awaitable[PipelineResult]
]
Snapshot = (
    AnalysisPendingResponse
    | AnalysisProcessingResponse
    | AnalysisCompletedResponse
    | AnalysisFailedResponse
)

FAILURE_MESSAGES: dict[AnalysisFailureCode, str] = {
    "ANALYSIS_FAILED": "Не удалось завершить анализ.",
    "ANALYSIS_TIMEOUT": "Превышено время анализа.",
    "LLM_UNAVAILABLE": "Сервис анализа временно недоступен.",
}


class LLMUnavailable(LLMError):
    """Provider configuration or transport failure."""


@dataclass
class Analysis:
    dataset_id: str
    snapshot: Snapshot
    details: dict[str, IssueDetails] | None = None

    @property
    def id(self) -> str:
        return self.snapshot.analysis_id


def publish(
    analysis_id: str, result: PipelineResult, duration_seconds: float
) -> tuple[AnalysisCompletedResponse, dict[str, IssueDetails]]:
    issues = []
    details = {}
    for item in result.issues:
        issue = Issue(
            id=item.group.id,
            title=item.group.title,
            description=item.group.description,
            review_count=item.review_count,
            review_share=item.review_share,
            average_rating=item.average_rating,
            priority=item.priority,
        )
        issues.append(issue)
        details[issue.id] = IssueDetails(
            **issue.model_dump(),
            reviews=[
                IssueReview(**source.review.model_dump(), evidence=source.evidence)
                for source in item.reviews
            ],
        )
    summary = AnalysisSummary.model_validate(
        {**result.summary.model_dump(), "duration_seconds": duration_seconds}
    )
    return AnalysisCompletedResponse(
        analysis_id=analysis_id, summary=summary, issues=issues
    ), details


class AnalysisStore:
    """Single event-loop owner of acceptance, publication and eviction."""

    def __init__(
        self,
        runner_factory: Callable[[], AnalysisRunner],
        *,
        timeout_seconds: float,
        retention: int,
    ) -> None:
        if not isfinite(timeout_seconds) or timeout_seconds <= 0 or retention < 1:
            raise ValueError("Analysis timeout and retention must be positive.")
        self.runner_factory = runner_factory
        self.timeout_seconds = timeout_seconds
        self.retention = retention
        self.records: OrderedDict[str, Analysis] = OrderedDict()
        self.latest: dict[str, str] = {}
        self.active_id: str | None = None
        self.tasks: set[asyncio.Task] = set()
        self.workers: set[asyncio.Task[PipelineResult]] = set()

    def start(
        self, dataset_id: str, datasets: Mapping[str, ImportedDataset]
    ) -> AnalysisAcceptedResponse | AnalysisReusedResponse:
        previous_id = self.latest.get(dataset_id)
        if previous_id is not None:
            current = self.records[previous_id].snapshot
            if current.status == "completed":
                return AnalysisReusedResponse(
                    analysis_id=previous_id, status="completed"
                )
            if current.status in {"pending", "processing"}:
                return AnalysisAcceptedResponse(
                    analysis_id=previous_id, status=current.status
                )

        dataset = datasets.get(dataset_id)
        if dataset is None:
            raise ApiException(404, "DATASET_NOT_FOUND", "Набор отзывов не найден.")
        if self.active_id is not None:
            raise ApiException(
                429,
                "ANALYSIS_BUSY",
                "Уже выполняется анализ другого набора.",
                headers={"Retry-After": "2"},
            )

        # Allow one cancelled worker time to unwind, while bounding how many
        # input datasets can remain held by cancellation-resistant runners.
        if sum(not worker.done() for worker in self.workers) >= 2:
            raise ApiException(
                503, "LLM_UNAVAILABLE", FAILURE_MESSAGES["LLM_UNAVAILABLE"]
            )
        try:
            runner = self.runner_factory()
        except LLMUnavailable:
            raise ApiException(
                503, "LLM_UNAVAILABLE", FAILURE_MESSAGES["LLM_UNAVAILABLE"]
            ) from None

        analysis_id = uuid4().hex
        record = Analysis(dataset_id, AnalysisPendingResponse(analysis_id=analysis_id))
        self.records[analysis_id] = record
        self.latest[dataset_id] = analysis_id
        self.active_id = analysis_id
        deadline = asyncio.get_running_loop().time() + self.timeout_seconds
        self._track(asyncio.create_task(self._run(record, dataset, runner, deadline)))
        return AnalysisAcceptedResponse(analysis_id=analysis_id, status="pending")

    def get(self, analysis_id: str) -> Analysis:
        record = self.records.get(analysis_id)
        if record is None:
            raise ApiException(404, "ANALYSIS_NOT_FOUND", "Анализ не найден.")
        return record

    def issue(self, analysis_id: str, issue_id: str) -> IssueDetails:
        record = self.get(analysis_id)
        if record.details is None:
            raise ApiException(409, "ANALYSIS_NOT_COMPLETED", "Анализ ещё не завершён.")
        detail = record.details.get(issue_id)
        if detail is None:
            raise ApiException(404, "ISSUE_NOT_FOUND", "Проблема не найдена.")
        return detail

    def _track(self, task: asyncio.Task) -> None:
        self.tasks.add(task)

        def forget(completed: asyncio.Task) -> None:
            self.tasks.discard(completed)
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(forget)

    def _finish(
        self,
        record: Analysis,
        snapshot: Snapshot,
        details: dict[str, IssueDetails] | None = None,
    ) -> None:
        if self.active_id != record.id:
            return
        record.snapshot = snapshot
        record.details = details
        self.active_id = None
        while len(self.records) > self.retention:
            removed_id, removed = self.records.popitem(last=False)
            if self.latest.get(removed.dataset_id) == removed_id:
                del self.latest[removed.dataset_id]

    def _fail(self, record: Analysis, code: AnalysisFailureCode) -> None:
        self._finish(
            record,
            AnalysisFailedResponse(
                analysis_id=record.id,
                error=AnalysisFailureDetails(code=code, message=FAILURE_MESSAGES[code]),
            ),
        )

    async def _run(
        self,
        record: Analysis,
        dataset: ImportedDataset,
        runner: AnalysisRunner,
        deadline: float,
    ) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        if started >= deadline:
            self._fail(record, "ANALYSIS_TIMEOUT")
            return

        def stage_changed(stage: AnalysisStage) -> None:
            if self.active_id == record.id and loop.time() < deadline:
                record.snapshot = AnalysisProcessingResponse(
                    analysis_id=record.id, stage=stage
                )

        stage_changed("preprocessing")

        async def run_pipeline() -> PipelineResult:
            return await runner(dataset, stage_changed)

        worker = asyncio.create_task(run_pipeline())
        self._track(worker)
        self.workers.add(worker)
        worker.add_done_callback(self.workers.discard)
        try:
            done, _ = await asyncio.wait(
                {worker}, timeout=max(0, deadline - loop.time())
            )
            if not done or loop.time() >= deadline:
                self._fail(record, "ANALYSIS_TIMEOUT")
                return

            if worker.cancelled():
                self._fail(record, "ANALYSIS_FAILED")
                return

            result = worker.result()
            snapshot, details = publish(record.id, result, loop.time() - started)
            if loop.time() >= deadline:
                self._fail(record, "ANALYSIS_TIMEOUT")
            else:
                self._finish(record, snapshot, details)
        except LLMUnavailable:
            self._fail(record, "LLM_UNAVAILABLE")
        except TimeoutError:
            self._fail(record, "ANALYSIS_TIMEOUT")
        except Exception:  # noqa: BLE001 - async job failures are terminal API states
            self._fail(record, "ANALYSIS_FAILED")
        finally:
            if not worker.done():
                worker.cancel()

    async def shutdown(self) -> None:
        running = tuple(self.tasks)
        for task in running:
            task.cancel()
        if running:
            await asyncio.wait(running, timeout=1)
