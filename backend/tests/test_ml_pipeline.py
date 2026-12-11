import json
from time import perf_counter

import pytest

from reviewlens_ml import PipelineConfig, ReviewInput, analyze
from reviewlens_ml.aggregation import aggregate
from reviewlens_ml.extraction import extract_complaints
from reviewlens_ml.grouping import group_complaints
from reviewlens_ml.llm.client import LLMCompletion, LLMError
from reviewlens_ml.schemas import Complaint, ComplaintGroup, LLMUsage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeLLM:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    async def complete(self, *, instructions, payload, schema):
        self.calls.append((instructions, json.loads(payload), schema.__name__))
        answer = self.answers.pop(0)
        content = answer if isinstance(answer, str) else json.dumps(answer)
        return LLMCompletion(content, LLMUsage(input_tokens=20, output_tokens=10))


@pytest.fixture
def reviews():
    return [
        ReviewInput(id="a", text="Login fails. Notifications are delayed.", rating=5),
        ReviewInput(id="b", text="Login fails.", rating=1),
        ReviewInput(id="c", text="Works great."),
    ]


def extraction_response():
    return {
        "reviews": [
            {
                "review_id": "a",
                "complaints": [
                    {"description": "Ошибка входа", "evidence": "Login fails."},
                    {
                        "description": "Задержка уведомлений",
                        "evidence": "Notifications are delayed.",
                    },
                ],
            },
            {
                "review_id": "b",
                "complaints": [
                    {"description": "Ошибка входа", "evidence": "Login fails."}
                ],
            },
            {"review_id": "c", "complaints": []},
        ]
    }


async def test_baseline_a_retains_singleton_originals_overlap_and_usage(reviews):
    client = FakeLLM(
        extraction_response(),
        {"groups": [{"complaint_ids": ["b:1", "a:1"]}, {"complaint_ids": ["a:2"]}]},
        {
            "groups": [
                {
                    "group_id": "issue_0001",
                    "title": "Вход",
                    "description": "Вход завершается ошибкой.",
                },
                {
                    "group_id": "issue_0002",
                    "title": "Уведомления",
                    "description": "Уведомления приходят с задержкой.",
                },
            ]
        },
    )
    result = await analyze(reviews, PipelineConfig(), client=client)
    assert [len(row.complaints) for row in result.extraction] == [2, 1, 0]
    assert [issue.review_count for issue in result.issues] == [2, 1]
    assert result.issues[0].review_share == pytest.approx(2 / 3)
    assert result.issues[0].average_rating == 3
    assert result.issues[1].reviews[0].review == reviews[0]
    assert result.issues[1].reviews[0].evidence == ["Notifications are delayed."]
    assert result.summary.reviews_with_issues == 2
    assert result.summary.negative_reviews == 1
    assert result.summary.average_rating == 3
    assert result.summary.total_issues == 2
    assert result.usage == LLMUsage(input_tokens=60, output_tokens=30)
    assert len(client.calls) == 3
    assert client.calls[0][1]["reviews"][0] == {
        "review_id": "a",
        "text": reviews[0].text,
    }


@pytest.mark.parametrize(
    "invalid",
    [
        '{"reviews":null}',
        {"reviews": [{"review_id": "a", "complaints": []}]},
        {
            "reviews": [
                {"review_id": "unknown", "complaints": []},
                {"review_id": "b", "complaints": []},
            ]
        },
        {"reviews": [{"review_id": "a", "complaints": []}] * 2},
        {
            "reviews": [
                {
                    "review_id": "a",
                    "complaints": [
                        {"description": "Ошибка", "evidence": "Выдуманная цитата"}
                    ],
                },
                {"review_id": "b", "complaints": []},
            ]
        },
        {
            "reviews": [
                {
                    "review_id": "a",
                    "complaints": [{"description": "Ошибка", "evidence": " "}],
                },
                {"review_id": "b", "complaints": []},
            ]
        },
    ],
)
async def test_extraction_rejects_bad_schema_ids_or_evidence(reviews, invalid):
    client = FakeLLM(invalid, invalid)
    with pytest.raises(LLMError, match="дважды"):
        await extract_complaints(reviews[:2], client, PipelineConfig())
    assert len(client.calls) == 2
    assert "Предыдущий ответ" in client.calls[1][0]


async def test_one_correction_recovers_and_preserves_input_order(reviews):
    valid = extraction_response()
    valid["reviews"].reverse()
    client = FakeLLM("Bad JSON", valid)
    result = await extract_complaints(reviews, client, PipelineConfig())
    assert [row.review_id for row in result] == ["a", "b", "c"]
    assert [c.id for c in result[0].complaints] == ["a:1", "a:2"]


@pytest.mark.parametrize(
    "groups",
    [
        [{"complaint_ids": ["a"]}],
        [{"complaint_ids": ["a", "b"]}, {"complaint_ids": ["a"]}],
        [{"complaint_ids": ["a", "unknown"]}],
        [{"complaint_ids": ["a", "b"]}, {"complaint_ids": []}],
    ],
)
async def test_grouping_rejects_non_partitions(groups):
    complaints = [
        Complaint(id=key, review_id=key, description="Ошибка", evidence="точный текст")
        for key in ("a", "b")
    ]
    reply = {"groups": groups}
    with pytest.raises(LLMError):
        await group_complaints(complaints, FakeLLM(reply, reply), PipelineConfig())


async def test_grouping_over_context_merges_blocks_with_every_id_retained():
    complaints = [
        Complaint(
            id=str(index),
            review_id=str(index),
            description=("Вход" if index % 2 else "Оплата") + "А" * 250,
            evidence="точный текст",
        )
        for index in range(12)
    ]

    class SemanticFake:
        calls = 0

        async def complete(self, *, instructions, payload, schema):
            self.calls += 1
            by_topic = {}
            for row in json.loads(payload)["complaints"]:
                by_topic.setdefault(row["description"][:2], []).append(row["id"])
            return LLMCompletion(
                json.dumps(
                    {"groups": [{"complaint_ids": ids} for ids in by_topic.values()]}
                )
            )

    client = SemanticFake()
    groups = await group_complaints(
        complaints, client, PipelineConfig(max_input_bytes=4100)
    )
    assert client.calls > 1
    assert {frozenset(group) for group in groups} == {
        frozenset(str(i) for i in range(0, 12, 2)),
        frozenset(str(i) for i in range(1, 12, 2)),
    }


async def test_positive_without_ratings_and_empty_input_do_not_trigger_further_calls():
    review = ReviewInput(id="a", text="Works well.")
    client = FakeLLM({"reviews": [{"review_id": "a", "complaints": []}]})
    result = await analyze([review], PipelineConfig(), client=client)
    assert len(client.calls) == 1
    assert result.issues == []
    assert result.summary.negative_reviews is None
    assert result.summary.average_rating is None
    assert result.summary.total_reviews == 1
    result = await analyze([], PipelineConfig(), client=FakeLLM())
    assert result.issues == []
    assert result.summary.total_reviews == 0


async def test_extractor_rejects_unfit_review_before_any_request():
    with pytest.raises(LLMError, match="лимит контекста"):
        await extract_complaints(
            [ReviewInput(id="a", text="а" * 5000)],
            FakeLLM(),
            PipelineConfig(max_input_bytes=2500),
        )


async def test_extractor_batches_twenty_and_preserves_every_review():
    items = [ReviewInput(id=str(i), text="OK") for i in range(21)]
    client = FakeLLM(
        {"reviews": [{"review_id": str(i), "complaints": []} for i in range(20)]},
        {"reviews": [{"review_id": "20", "complaints": []}]},
    )
    result = await extract_complaints(items, client, PipelineConfig(max_concurrency=1))
    assert [len(call[1]["reviews"]) for call in client.calls] == [20, 1]
    assert [row.review_id for row in result] == [review.id for review in items]


def test_statistics_count_unique_reviews_and_exact_priority_thresholds():
    reviews = [ReviewInput(id=str(i), text="abc") for i in range(20)]
    complaints = {
        str(i): Complaint(
            id=str(i), review_id=str(i), description="Ошибка", evidence="a"
        )
        for i in range(3)
    }
    complaints["repeat"] = Complaint(
        id="repeat", review_id="0", description="Ошибка", evidence="b"
    )
    groups = [
        ComplaintGroup(
            id="a", title="Ошибка", description="Ошибка", complaint_ids=["0"]
        ),
        ComplaintGroup(
            id="b",
            title="Ошибка",
            description="Ошибка",
            complaint_ids=["0", "1", "2", "repeat"],
        ),
        ComplaintGroup(
            id="c", title="Ошибка", description="Ошибка", complaint_ids=["1"]
        ),
    ]
    issues, summary = aggregate(reviews, groups, complaints, started=perf_counter())
    assert [(issue.group.id, issue.priority) for issue in issues] == [
        ("b", "high"),
        ("a", "medium"),
        ("c", "medium"),
    ]
    assert [issue.review_count for issue in issues] == [3, 1, 1]
    assert issues[0].reviews[0].evidence == ["a", "b"]
    assert summary.reviews_with_issues == 3
    assert summary.average_rating is None


def test_priority_below_five_percent_is_low():
    reviews = [ReviewInput(id=str(i), text="abc") for i in range(21)]
    complaint = Complaint(id="one", review_id="0", description="Ошибка", evidence="a")
    group = ComplaintGroup(
        id="a", title="Ошибка", description="Ошибка", complaint_ids=["one"]
    )
    issues, _ = aggregate(reviews, [group], {"one": complaint}, started=perf_counter())
    assert issues[0].priority == "low"


async def test_a2_uses_one_combined_request_with_exact_frozen_evidence(reviews):
    extraction = await extract_complaints(
        reviews, FakeLLM(extraction_response()), PipelineConfig()
    )

    async def frozen(items, client, config):
        assert items == reviews
        return extraction

    client = FakeLLM(
        {
            "groups": [
                {
                    "complaint_ids": ["a:2"],
                    "title": "Уведомления",
                    "description": "Уведомления запаздывают.",
                },
                {
                    "complaint_ids": ["b:1", "a:1"],
                    "title": "Вход",
                    "description": "Не удаётся войти.",
                },
            ]
        }
    )
    result = await analyze(
        reviews,
        PipelineConfig(variant="a2", prompt_version="v2"),
        client=client,
        extractor=frozen,
    )
    assert result.extraction == extraction
    assert [issue.review_count for issue in result.issues] == [2, 1]
    assert [issue.group.id for issue in result.issues] == ["issue_0001", "issue_0002"]
    assert result.issues[1].reviews[0].review == reviews[0]
    assert result.issues[1].reviews[0].evidence == ["Notifications are delayed."]
    assert len(client.calls) == 1
    _, payload, schema = client.calls[0]
    assert schema == "CombinedGroupResponse"
    assert payload["complaints"][1]["evidence"] == "Notifications are delayed."


@pytest.mark.parametrize(
    "groups",
    [
        [{"complaint_ids": ["one"], "title": "Название", "description": "Описание"}],
        [
            {
                "complaint_ids": ["one", "two", "one"],
                "title": "Название",
                "description": "Описание",
            }
        ],
        [
            {
                "complaint_ids": ["one", "invented"],
                "title": "Название",
                "description": "Описание",
            }
        ],
        [{"complaint_ids": ["one", "two"], "title": " ", "description": "Описание"}],
        [
            {
                "complaint_ids": ["one", "two"],
                "title": "Название",
                "description": "Описание",
            },
            {"complaint_ids": [], "title": "Название", "description": "Описание"},
        ],
    ],
)
async def test_a2_rejects_bad_partitions_and_blank_summaries(groups):
    from reviewlens_ml.combined_grouping import group_and_summarize

    complaints = [
        Complaint(id=key, review_id=key, description="Ошибка", evidence="точный текст")
        for key in ("one", "two")
    ]
    reply = {"groups": groups}
    client = FakeLLM(reply, reply)
    with pytest.raises(LLMError):
        await group_and_summarize(complaints, client, PipelineConfig(variant="a2"))
    assert len(client.calls) == 2


async def test_a2_checks_context_before_sending_request():
    from reviewlens_ml.combined_grouping import group_and_summarize

    complaint = Complaint(
        id="one", review_id="one", description="Ошибка", evidence="а" * 3000
    )
    client = FakeLLM()
    with pytest.raises(LLMError, match="лимит контекста"):
        await group_and_summarize(
            [complaint], client, PipelineConfig(variant="a2", max_input_bytes=2000)
        )
    assert not client.calls
