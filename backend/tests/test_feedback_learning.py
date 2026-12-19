import json
from uuid import uuid4

import pytest

from experiments.feedback_learning import (
    CONTEXT_PROMPT,
    DEMO_APP,
    FIRST,
    SECOND,
    SECOND_GOLD,
    Correction,
    ScriptedDemoLLM,
    delete_correction,
    demo_complaints,
    group_with_feedback,
    load_corrections,
    measure_partition,
    run_demo,
    save_correction,
)
from reviewlens_ml.config import PipelineConfig
from reviewlens_ml.llm.client import LLMCompletion, LLMError
from reviewlens_ml.schemas import LLMUsage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def correction(**updates):
    return Correction(
        **{
            "app_id": DEMO_APP,
            "source_groups": ("Ошибка входа", "Возврат к форме"),
            "target_group": "Возврат к форме после входа",
            "examples": FIRST,
            "consent": True,
            **updates,
        }
    )


def test_opt_in_persists_reloads_and_deletes_only_for_the_app(tmp_path):
    store = tmp_path / "feedback"
    no_consent = correction(consent=False)
    assert not save_correction(store, no_consent)
    assert not store.exists()

    own = correction()
    other = correction(app_id="other-app")
    assert save_correction(store, own)
    assert save_correction(store, other)
    assert load_corrections(store, DEMO_APP) == [own]
    assert load_corrections(store, "other-app") == [other]
    assert not delete_correction(store, "other-app", own.correction_id)
    assert not delete_correction(store, DEMO_APP, uuid4())
    assert delete_correction(store, DEMO_APP, own.correction_id)
    assert load_corrections(store, DEMO_APP) == []
    assert load_corrections(store, "other-app") == [other]


def test_duplicate_id_cannot_replace_the_confirmed_record(tmp_path):
    own = correction()
    save_correction(tmp_path, own)
    changed = own.model_copy(update={"target_group": "Заменённая группа"})
    with pytest.raises(FileExistsError):
        save_correction(tmp_path, changed)
    assert load_corrections(tmp_path, DEMO_APP) == [own]


class RecordingLLM:
    def __init__(self, *, drop_complaint=False):
        self.requests = []
        self.drop_complaint = drop_complaint

    async def complete(self, *, instructions, payload, schema):
        data = json.loads(payload)
        self.requests.append((instructions, data))
        ids = [row["id"] for row in data["complaints"]]
        groups = SECOND_GOLD[:-1] if self.drop_complaint else [[key] for key in ids]
        content = json.dumps({"groups": [{"complaint_ids": group} for group in groups]})
        return LLMCompletion(content, LLMUsage(reported=False))


async def test_context_is_explicit_and_app_scoped_and_evidence_is_unchanged():
    client = RecordingLLM()
    complaints = demo_complaints("second", SECOND)
    snapshot = [row.model_dump() for row in complaints]
    own = correction()
    await group_with_feedback(
        complaints,
        client,
        PipelineConfig(),
        app_id=DEMO_APP,
        corrections=[own, correction(app_id="other-app"), correction(consent=False)],
    )
    [(instructions, data)] = client.requests
    assert instructions == CONTEXT_PROMPT
    assert data["reviewed_examples"] == [
        {"examples": list(own.examples), "group": own.target_group}
    ]
    assert [row["id"] for row in data["complaints"]] == [row.id for row in complaints]
    assert all(set(row) == {"id", "description"} for row in data["complaints"])
    assert [row.model_dump() for row in complaints] == snapshot


async def test_invalid_partition_is_rejected_after_structured_retry():
    client = RecordingLLM(drop_complaint=True)
    with pytest.raises(LLMError, match="дважды"):
        await group_with_feedback(
            demo_complaints("second", SECOND),
            client,
            PipelineConfig(),
            app_id=DEMO_APP,
            corrections=[],
        )
    assert len(client.requests) == 2


async def test_demo_runs_both_arms_without_network(tmp_path):
    demo = await run_demo(tmp_path / "saved", ScriptedDemoLLM(), consent=True)
    assert demo["mode"] == "scripted_fixture"
    assert demo["correction_origin"] == "scripted_split"
    assert demo["correction_saved"]
    assert demo["before"]["f1"] == pytest.approx(2 / 3)
    assert demo["before"]["wrong_split_pairs"] == 2
    assert demo["after"]["f1"] == 1
    assert demo["after"]["wrong_merge_pairs"] == 0
    assert demo["after"]["preserved_complaints"] == 6
    assert demo["after"]["complaints_and_evidence_unchanged"]
    assert demo["after_minus_before"]["input_tokens"] is None

    reused = await run_demo(
        tmp_path / "saved",
        ScriptedDemoLLM(),
        consent=False,
        reuse_id=load_corrections(tmp_path / "saved", DEMO_APP)[0].correction_id,
    )
    assert reused["first_result"] is None
    assert reused["correction_origin"] == "loaded_record"
    assert not reused["correction_saved"]
    assert reused["correction"] == demo["correction"]
    assert reused["after"]["groups"] == demo["after"]["groups"]
    assert len(list((tmp_path / "saved").glob("*.json"))) == 1

    refused = await run_demo(tmp_path / "refused", ScriptedDemoLLM(), consent=False)
    assert not refused["correction_saved"]
    assert refused["after"] is None
    assert not (tmp_path / "refused").exists()


def test_pairwise_rates_stay_null_without_positive_pairs():
    parts = [["a"], ["b"]]
    result = measure_partition(parts, parts)
    assert result["gold_positive_pairs"] == 0
    assert result["precision"] is result["recall"] is result["f1"] is None
