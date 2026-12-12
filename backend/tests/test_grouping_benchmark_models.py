import argparse
import json

import httpx
import pytest

from experiments import compare_models as runner
from reviewlens_ml.schemas import AnalysisSummary, Complaint, ExtractionResult, LLMUsage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    profiles = tmp_path / "profiles.json"
    profiles.write_text(
        json.dumps(
            [
                {
                    "name": "gemini",
                    "api_key_env": "TEST_ML_API_KEY",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                    "model": "gemini-3.1-flash-lite",
                    "requests_per_minute": 600_000,
                }
            ]
        )
    )
    monkeypatch.setenv("TEST_ML_API_KEY", "local-test-key")
    source = tmp_path / "source.csv"
    source.write_text("id,text\nreview-z,First then second\nreview-a,Third\n")
    complaints = [
        Complaint(id="z", review_id="review-z", description="One", evidence="First"),
        Complaint(id="b", review_id="review-z", description="Two", evidence="second"),
        Complaint(id="a", review_id="review-a", description="Three", evidence="Third"),
    ]
    frozen = runner.SavedExperiment(
        extraction=[
            ExtractionResult(review_id="review-z", complaints=complaints[:2]),
            ExtractionResult(review_id="review-a", complaints=complaints[2:]),
        ],
        issues=[],
        summary=AnalysisSummary(
            total_reviews=2,
            negative_reviews=None,
            reviews_with_issues=2,
            average_rating=None,
            total_issues=0,
            duration_seconds=0,
        ),
        usage=LLMUsage(),
        fingerprint="frozen-fixture",
        model="fixture",
        provider_route="local",
        requests=0,
        original_reviews=runner.load_reviews(source, 2),
    )
    frozen_path = tmp_path / "frozen.json"
    runner.write_atomically(frozen_path, frozen)
    args = argparse.Namespace(
        profiles=profiles,
        input=source,
        count=2,
        cache_dir=tmp_path / "cache",
        split=None,
        confirm_free_network=True,
        variant="a1",
        prompt_version="v1",
        frozen_extraction=frozen_path,
        full_grouping_records=True,
        run_id=None,
    )
    return args, complaints


async def test_two_llm_variants_send_identical_ordered_records(experiment, monkeypatch):
    args, complaints = experiment
    requests = []

    def handler(request):
        body = json.loads(request.content)
        name = body["response_format"]["json_schema"]["name"]
        request_data = json.loads(body["messages"][1]["content"])
        requests.append((name, request_data))
        if name == "GroupResponse":
            groups = [{"complaint_ids": ["a", "z", "b"]}]
        elif name == "CombinedGroupResponse":
            groups = [
                {
                    "complaint_ids": ["a", "z", "b"],
                    "title": "Mock title",
                    "description": "Mock description",
                }
            ]
        else:
            assert name == "SummaryResponse"
            groups = [
                {
                    "group_id": request_data["groups"][0]["group_id"],
                    "title": "Mock title",
                    "description": "Mock description",
                }
            ]
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": json.dumps({"groups": groups})},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 15, "completion_tokens": 10},
            },
        )

    http_client = httpx.AsyncClient
    monkeypatch.setattr(
        runner.httpx,
        "AsyncClient",
        lambda **kw: http_client(transport=httpx.MockTransport(handler), **kw),
    )
    await runner.compare(args)
    args.variant = "a2"
    await runner.compare(args)

    full_payload = {"complaints": [complaint.model_dump() for complaint in complaints]}
    assert requests[0] == ("GroupResponse", full_payload)
    assert requests[1][0] == "SummaryResponse"
    assert requests[2] == ("CombinedGroupResponse", full_payload)
    saved = [
        runner.SavedExperiment.model_validate_json(path.read_bytes())
        for path in args.cache_dir.glob("*.json")
    ]
    assert len(saved) == 2
    assert len({item.frozen_extraction_sha256 for item in saved}) == 1
    assert all(
        item.full_grouping_records and item.local_cpu_seconds >= 0 for item in saved
    )

    # Legacy mode uses the original projection and a separate cache entry.
    args.variant = "a1"
    args.full_grouping_records = False
    await runner.compare(args)
    assert len(list(args.cache_dir.glob("*.json"))) == 3
    assert requests[3] == (
        "GroupResponse",
        {
            "complaints": [
                {"id": complaint.id, "description": complaint.description}
                for complaint in complaints
            ]
        },
    )


async def test_full_records_require_frozen_extraction(experiment):
    args, _ = experiment
    args.frozen_extraction = None
    with pytest.raises(ValueError, match="full-grouping-records.*frozen-extraction"):
        await runner.compare(args)
    assert not args.cache_dir.exists()
