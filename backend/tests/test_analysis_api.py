import asyncio
import json
from contextlib import asynccontextmanager

import anyio
import pytest
from httpx import ASGITransport, AsyncClient

from app.analysis import LLMUnavailable
from app.main import MAX_STORED_DATASETS, create_app
from reviewlens_ml import PipelineConfig, ReviewInput, analyze
from reviewlens_ml.llm.client import LLMCompletion

pytestmark = pytest.mark.anyio
ORIGIN = "http://localhost:5173"
POSITIVE = "text\nWorks well.\n"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeLLM:
    """Produces structured responses using IDs from the uploaded dataset."""

    def __init__(self, *, extraction_started=None, release_extraction=None):
        self.extraction_started = extraction_started
        self.release_extraction = release_extraction
        self.calls = []

    async def complete(self, *, instructions, payload, schema):
        request = json.loads(payload)
        name = schema.__name__
        self.calls.append(name)
        if name == "ExtractionResponse":
            if self.extraction_started is not None:
                self.extraction_started.set()
                await self.release_extraction.wait()
            evidence = ("Login fails.", "Notifications are delayed.")
            answer = {
                "reviews": [
                    {
                        "review_id": row["review_id"],
                        "complaints": [
                            {"description": quote, "evidence": quote}
                            for quote in evidence
                            if quote in row["text"]
                        ],
                    }
                    for row in request["reviews"]
                ]
            }
        elif name == "GroupResponse":
            groups = {}
            for row in request["complaints"]:
                groups.setdefault(row["description"], []).append(row["id"])
            answer = {"groups": [{"complaint_ids": ids} for ids in groups.values()]}
        else:
            assert name == "SummaryResponse"
            answer = {
                "groups": [
                    {
                        "group_id": row["group_id"],
                        "title": f"Problem {index}",
                        "description": "Reported issue.",
                    }
                    for index, row in enumerate(request["groups"], 1)
                ]
            }
        return LLMCompletion(json.dumps(answer))


async def run_pipeline(dataset, on_stage, *, llm=None):
    return await analyze(
        [ReviewInput(**review.model_dump()) for review in dataset.reviews],
        PipelineConfig(),
        client=llm if llm is not None else FakeLLM(),
        on_stage=on_stage,
    )


@asynccontextmanager
async def api(**options):
    application = create_app(**options)
    async with (
        application.app.router.lifespan_context(application.app),
        AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://testserver",
            headers={"Origin": ORIGIN},
        ) as client,
    ):
        yield client


async def upload(client, csv=POSITIVE):
    response = await client.post(
        "/api/reviews/upload", files={"file": ("reviews.csv", csv.encode(), "text/csv")}
    )
    assert response.status_code == 200
    return response.json()


async def start(client, dataset_id):
    return await client.post("/api/analysis", json={"dataset_id": dataset_id})


async def status(client, analysis_id):
    response = await client.get(f"/api/analysis/{analysis_id}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


async def terminal_status(client, analysis_id):
    with anyio.fail_after(3):
        while True:
            result = await status(client, analysis_id)
            if result["status"] in {"completed", "failed"}:
                return result
            await anyio.sleep(0.01)


async def issue_details(client, analysis_id, issue_id):
    return await client.get(f"/api/analysis/{analysis_id}/issues/{issue_id}")


def assert_error(response, http_status, code):
    assert response.status_code == http_status
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]


async def test_upload_to_report_reuses_analysis_and_limits_concurrent_datasets(
    monkeypatch,
):
    monkeypatch.setenv("REVIEWLENS_FRONTEND_ORIGIN", ORIGIN)
    extraction_started = asyncio.Event()
    release = asyncio.Event()
    llm = FakeLLM(extraction_started=extraction_started, release_extraction=release)

    async def runner(dataset, on_stage):
        return await run_pipeline(dataset, on_stage, llm=llm)

    async with api(analysis_runner=runner, analysis_timeout_seconds=5) as client:
        loaded = await upload(
            client,
            "text,rating,date,url\n"
            '"Login fails. Notifications are delayed.",1,2026-12-01,https://example.test/1\n'
            "Login fails.,5,,\n"
            "Works well.,,,\n",
        )
        other = await upload(client)
        first, retry = await asyncio.gather(
            start(client, loaded["dataset_id"]), start(client, loaded["dataset_id"])
        )
        assert first.status_code == retry.status_code == 202
        assert "pending" in {first.json()["status"], retry.json()["status"]}
        analysis_id = first.json()["analysis_id"]
        assert retry.json()["analysis_id"] == analysis_id
        with anyio.fail_after(3):
            await extraction_started.wait()

        assert await status(client, analysis_id) == {
            "analysis_id": analysis_id,
            "status": "processing",
            "stage": "extraction",
            "progress": None,
            "summary": None,
            "issues": [],
        }
        active = await start(client, loaded["dataset_id"])
        assert active.status_code == 202
        assert active.json() == {"analysis_id": analysis_id, "status": "processing"}
        busy = await start(client, other["dataset_id"])
        assert_error(busy, 429, "ANALYSIS_BUSY")
        assert busy.headers["Retry-After"] == "2"
        assert busy.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert "Retry-After" in busy.headers["Access-Control-Expose-Headers"]
        assert_error(
            await issue_details(client, analysis_id, "unknown"),
            409,
            "ANALYSIS_NOT_COMPLETED",
        )

        release.set()
        report = await terminal_status(client, analysis_id)
        assert report["status"] == "completed"
        assert report["progress"] == 100
        assert report["stage"] is None
        assert "error" not in report
        assert report["summary"].pop("duration_seconds") >= 0
        assert report["summary"] == {
            "total_reviews": 3,
            "negative_reviews": 1,
            "reviews_with_issues": 2,
            "average_rating": 3.0,
            "total_issues": 2,
        }
        recurrent, singleton = report["issues"]
        assert [issue["review_count"] for issue in report["issues"]] == [2, 1]
        assert singleton["review_share"] == pytest.approx(1 / 3)
        assert singleton["priority"] == "high"
        assert "reviews" not in recurrent and "reviews" not in singleton

        result = await issue_details(client, analysis_id, recurrent["id"])
        assert result.status_code == 200
        assert result.json() == {
            **recurrent,
            "reviews": [
                {**review, "evidence": ["Login fails."]}
                for review in loaded["preview"][:2]
            ],
        }
        result = await issue_details(client, analysis_id, singleton["id"])
        assert result.status_code == 200
        assert result.json() == {
            **singleton,
            "reviews": [
                {**loaded["preview"][0], "evidence": ["Notifications are delayed."]}
            ],
        }
        assert_error(
            await issue_details(client, analysis_id, "unknown"), 404, "ISSUE_NOT_FOUND"
        )
        reused = await start(client, loaded["dataset_id"])
        assert reused.status_code == 200
        assert reused.json() == {"analysis_id": analysis_id, "status": "completed"}
        assert llm.calls == ["ExtractionResponse", "GroupResponse", "SummaryResponse"]

        new = await start(client, other["dataset_id"])
        assert new.status_code == 202
        assert new.json()["analysis_id"] != analysis_id
        empty = await terminal_status(client, new.json()["analysis_id"])
        assert empty["status"] == "completed"
        assert empty["issues"] == []
        assert empty["summary"]["total_reviews"] == 1
        assert empty["summary"]["total_issues"] == 0
        assert empty["summary"]["reviews_with_issues"] == 0
        assert empty["summary"]["negative_reviews"] is None
        assert empty["summary"]["average_rating"] is None


async def test_timeout_releases_slot_and_ignores_late_success():
    cancelled = asyncio.Event()
    release_late = asyncio.Event()
    late_result = asyncio.Event()

    async def runner(dataset, on_stage):
        if dataset.reviews[0].text != "Late result.":
            return await run_pipeline(dataset, on_stage)
        try:
            on_stage("extraction")
            await asyncio.Future()
        except asyncio.CancelledError:
            cancelled.set()
            await release_late.wait()
            result = await run_pipeline(dataset, on_stage)
            late_result.set()
            return result
        raise AssertionError("The timed-out runner did not receive cancellation.")

    async with api(analysis_runner=runner, analysis_timeout_seconds=0.1) as client:
        try:
            slow = await upload(client, "text\nLate result.\n")
            quick = await upload(client)
            accepted = await start(client, slow["dataset_id"])
            assert accepted.status_code == 202
            slow_id = accepted.json()["analysis_id"]
            timeout = await terminal_status(client, slow_id)
            assert timeout["status"] == "failed"
            assert timeout["error"]["code"] == "ANALYSIS_TIMEOUT"
            assert timeout["stage"] is timeout["progress"] is timeout["summary"] is None
            assert timeout["issues"] == []
            with anyio.fail_after(3):
                await cancelled.wait()

            accepted = await start(client, quick["dataset_id"])
            assert accepted.status_code == 202
            assert (await terminal_status(client, accepted.json()["analysis_id"]))[
                "status"
            ] == "completed"
            release_late.set()
            with anyio.fail_after(3):
                await late_result.wait()
            assert await status(client, slow_id) == timeout
        finally:
            release_late.set()


async def test_retained_analysis_keeps_details_after_dataset_eviction():
    release = asyncio.Event()

    async def runner(dataset, on_stage):
        await release.wait()
        return await run_pipeline(dataset, on_stage)

    async with api(
        analysis_runner=runner, analysis_timeout_seconds=5, analysis_retention=1
    ) as client:
        loaded = await upload(client, "text\nLogin fails.\n")
        accepted = await start(client, loaded["dataset_id"])
        assert accepted.status_code == 202
        analysis_id = accepted.json()["analysis_id"]
        for _ in range(MAX_STORED_DATASETS):
            newest = await upload(client)
        duplicate = await start(client, loaded["dataset_id"])
        assert duplicate.status_code == 202
        assert duplicate.json()["analysis_id"] == analysis_id
        release.set()

        report = await terminal_status(client, analysis_id)
        assert report["status"] == "completed"
        issue = report["issues"][0]
        details = await issue_details(client, analysis_id, issue["id"])
        assert details.status_code == 200
        assert details.json()["reviews"] == [
            {**loaded["preview"][0], "evidence": ["Login fails."]}
        ]
        duplicate = await start(client, loaded["dataset_id"])
        assert duplicate.status_code == 200
        assert duplicate.json()["analysis_id"] == analysis_id

        accepted = await start(client, newest["dataset_id"])
        assert accepted.status_code == 202
        assert (await terminal_status(client, accepted.json()["analysis_id"]))[
            "status"
        ] == "completed"
        assert_error(
            await issue_details(client, analysis_id, issue["id"]),
            404,
            "ANALYSIS_NOT_FOUND",
        )
        assert_error(
            await start(client, loaded["dataset_id"]), 404, "DATASET_NOT_FOUND"
        )


@pytest.mark.parametrize(
    ("exception_type", "code"),
    [(LLMUnavailable, "LLM_UNAVAILABLE"), (RuntimeError, "ANALYSIS_FAILED")],
)
async def test_failed_analysis_can_be_retried_and_obeys_retention(exception_type, code):
    attempts = 0

    async def runner(dataset, on_stage):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise exception_type("private provider details")
        return await run_pipeline(dataset, on_stage)

    async with api(analysis_runner=runner, analysis_retention=2) as client:
        loaded = await upload(client)
        first = await start(client, loaded["dataset_id"])
        assert first.status_code == 202
        failed_id = first.json()["analysis_id"]
        failure = await terminal_status(client, failed_id)
        assert failure["status"] == "failed"
        assert failure["error"]["code"] == code
        assert "private provider details" not in failure["error"]["message"]
        assert_error(
            await issue_details(client, failed_id, "unknown"),
            409,
            "ANALYSIS_NOT_COMPLETED",
        )

        retry = await start(client, loaded["dataset_id"])
        assert retry.status_code == 202
        retry_id = retry.json()["analysis_id"]
        assert retry_id != failed_id
        assert (await terminal_status(client, retry_id))["status"] == "completed"
        assert await status(client, failed_id) == failure
        fresh = await upload(client)
        last = await start(client, fresh["dataset_id"])
        assert last.status_code == 202
        assert (await terminal_status(client, last.json()["analysis_id"]))[
            "status"
        ] == "completed"
        assert_error(
            await client.get(f"/api/analysis/{failed_id}"), 404, "ANALYSIS_NOT_FOUND"
        )
        assert (await status(client, retry_id))["status"] == "completed"


async def test_demo_uploads_new_dataset_and_errors_use_public_contract(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    async with api() as client:
        first = await client.post("/api/reviews/demo")
        second = await client.post("/api/reviews/demo")
        assert first.status_code == second.status_code == 200
        loaded = first.json()
        assert loaded["dataset_id"] != second.json()["dataset_id"]
        assert 100 <= loaded["total_reviews"] <= 300
        assert len(loaded["preview"]) == 10
        assert all("evidence" not in review for review in loaded["preview"])
        assert_error(await start(client, loaded["dataset_id"]), 503, "LLM_UNAVAILABLE")
        assert_error(await start(client, "unknown"), 404, "DATASET_NOT_FOUND")
        assert_error(
            await client.get("/api/analysis/unknown"), 404, "ANALYSIS_NOT_FOUND"
        )
        assert_error(
            await issue_details(client, "unknown", "unknown"), 404, "ANALYSIS_NOT_FOUND"
        )
        assert_error(
            await client.post("/api/analysis", json={}), 422, "VALIDATION_ERROR"
        )
        assert_error(
            await client.post(
                "/api/analysis",
                json={"dataset_id": loaded["dataset_id"], "extra": True},
            ),
            422,
            "VALIDATION_ERROR",
        )


async def test_two_cancelled_workers_bound_retained_datasets():
    release = asyncio.Event()
    cancellation = [asyncio.Event(), asyncio.Event()]
    completed = [asyncio.Event(), asyncio.Event()]

    async def runner(dataset, on_stage):
        text = dataset.reviews[0].text
        if not text.startswith("Slow"):
            return await run_pipeline(dataset, on_stage)
        index = int(text[-1])
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            cancellation[index].set()
            await release.wait()
            result = await run_pipeline(dataset, on_stage)
            completed[index].set()
            return result
        raise AssertionError("Expected a cancellation.")

    async with api(analysis_runner=runner, analysis_timeout_seconds=0.1) as client:
        try:
            for index in range(2):
                slow = await upload(client, f"text\nSlow {index}\n")
                accepted = await start(client, slow["dataset_id"])
                assert accepted.status_code == 202
                timeout = await terminal_status(client, accepted.json()["analysis_id"])
                assert timeout["error"]["code"] == "ANALYSIS_TIMEOUT"
                with anyio.fail_after(3):
                    await cancellation[index].wait()

            quick = await upload(client)
            assert_error(
                await start(client, quick["dataset_id"]), 503, "LLM_UNAVAILABLE"
            )
            release.set()
            with anyio.fail_after(3):
                await asyncio.gather(*(event.wait() for event in completed))
            accept = await start(client, quick["dataset_id"])
            assert accept.status_code == 202
            assert (await terminal_status(client, accept.json()["analysis_id"]))[
                "status"
            ] == "completed"
        finally:
            release.set()
