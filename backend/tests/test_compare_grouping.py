import csv
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from experiments.compare_grouping import (
    MODEL,
    REVISION,
    THRESHOLD_SELECTION,
    THRESHOLDS,
    BenchmarkAnnotations,
    BenchmarkProvenance,
    benchmark,
    compare_saved_llm,
    embed,
    file_sha256,
    freeze,
    measure_groups,
    read_threshold_lock,
    tune,
    validate_splits,
)
from experiments.compare_models import load_frozen_extraction, write_atomically
from experiments.evaluate import scores
from reviewlens_ml.schemas import Complaint, ComplaintGroup, IssueResult


@pytest.fixture
def inputs(tmp_path):
    texts = {
        "t1": "Cannot log in",
        "t2": "Вход завершается ошибкой",
        "t3": "Замедлилась загрузка",
        "e1": "Не могу открыть профиль",
        "e2": "Opening my profile fails",
        "e3": "Пропадает заполненная форма",
    }
    source = tmp_path / "reviews.csv"
    with source.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "text"])
        writer.writerows(texts.items())
    annotations = BenchmarkAnnotations.model_validate(
        {
            "provenance": {"source": "synthetic", "status": "human_reviewed"},
            "reviews": [
                {
                    "review_id": key,
                    "split": "tuning" if key.startswith("t") else "evaluation",
                    "complaints": [
                        {
                            "id": f"c-{key}",
                            "description": text,
                            "evidence": text,
                            "group_id": key[0]
                            + ("-pair" if key[-1] != "3" else "-single"),
                        }
                    ],
                }
                for key, text in texts.items()
            ],
        }
    )
    return source, annotations


def saved_runs(frozen, digest):
    def run(variant, parts):
        return frozen.model_copy(
            update={
                "frozen_extraction_sha256": digest,
                "configuration": {
                    "llm": {"model": "same"},
                    "pipeline": {"variant": variant},
                },
                "issues": [
                    IssueResult(
                        group=ComplaintGroup(
                            id=str(idx),
                            title="Test fixture",
                            description="Test fixture",
                            complaint_ids=items,
                        ),
                        reviews=[],
                        review_count=len(items),
                        review_share=len(items) / 3,
                        average_rating=None,
                        priority="medium",
                    )
                    for idx, items in enumerate(parts)
                ],
            }
        )

    return run("a1", [["c-e1", "c-e2"], ["c-e3"]]), run(
        "a2", [["c-e1", "c-e2", "c-e3"]]
    )


def test_freeze_is_exact_and_does_not_export_labels(inputs):
    source, annotations = inputs
    frozen = freeze(source, annotations, "evaluation")
    assert frozen.issues == [] and frozen.requests == 0
    assert [row.review_id for row in frozen.extraction] == ["e1", "e2", "e3"]
    assert frozen.extraction[1].complaints[0].evidence == "Opening my profile fails"
    assert '"group_id"' not in frozen.model_dump_json()
    annotations.reviews[-1].complaints[0].evidence = "Missing phrase"
    with pytest.raises(ValueError, match="inexact evidence"):
        freeze(source, annotations, "evaluation")


def test_author_provenance_requires_human_review():
    with pytest.raises(ValueError, match="human_reviewed"):
        BenchmarkProvenance(
            source="LLM-assisted synthetic", status="pending_human_review"
        )
    assert (
        BenchmarkProvenance(
            source="LLM-assisted synthetic", status="human_reviewed"
        ).source
        == "LLM-assisted synthetic"
    )


def test_tuning_requires_positive_pairs_and_no_reused_text(inputs):
    source, annotations = inputs
    frozen = freeze(source, annotations, "evaluation")
    annotations.reviews[3].complaints[0].description = (
        annotations.reviews[0].complaints[0].description
    )
    with pytest.raises(ValueError, match="reuse"):
        validate_splits(
            freeze(source, annotations, "tuning"),
            freeze(source, annotations, "evaluation"),
        )
    annotations.reviews[1].complaints[0].group_id = "another-tuning-group"
    with pytest.raises(ValueError, match="positive pair"):
        freeze(source, annotations, "tuning")
    assert frozen.extraction[0].complaints[0].description == "Не могу открыть профиль"


def test_measures_false_splits_and_retained_singletons(inputs):
    source, annotations = inputs
    frozen = freeze(source, annotations, "evaluation")
    scored = measure_groups(
        frozen, annotations, "evaluation", [["c-e1"], ["c-e2"], ["c-e3"]]
    )
    assert scored["pairwise"]["precision"] is None
    assert scored["pairwise"]["recall"] == scored["pairwise"]["f1"] == 0.0
    assert scored["gold_positive_pairs"] == scored["wrong_split_pairs"] == 1
    assert scored["false_split_pairs"] == [["c-e1", "c-e2"]]
    assert scored["false_merge_pairs"] == []
    assert scored["retained_gold_singletons"] == 1
    assert (
        scored["gold_singleton_ids"]
        == scored["retained_gold_singleton_ids"]
        == ["c-e3"]
    )
    assert scored["complaint_id_coverage"] == 1.0 and scored["possible_pairs"] == 3
    with pytest.raises(ValueError, match="точное разбиение"):
        measure_groups(frozen, annotations, "evaluation", [["c-e1"], ["c-e3"]])


def test_rejects_mismatched_frozen_evidence(inputs, tmp_path):
    source, annotations = inputs
    frozen = freeze(source, annotations, "evaluation")
    path = tmp_path / "frozen.json"
    write_atomically(path, frozen)
    _, digest, _, _ = load_frozen_extraction(path, frozen.original_reviews)
    a1, a2 = saved_runs(frozen, digest)
    a2.extraction = deepcopy(a2.extraction)
    a2.extraction[0].complaints[0].evidence = "Different representation"
    with pytest.raises(ValueError, match="exact same frozen"):
        compare_saved_llm(frozen, digest, annotations, a1, a2)


def test_full_mode_rejects_artifacts_without_full_grouping_records(inputs, tmp_path):
    source, annotations = inputs
    frozen = freeze(source, annotations, "evaluation")
    path = tmp_path / "frozen.json"
    write_atomically(path, frozen)
    _, digest, _, _ = load_frozen_extraction(path, frozen.original_reviews)
    a1, a2 = saved_runs(frozen, digest)
    with pytest.raises(ValueError, match="full-records"):
        compare_saved_llm(
            frozen, digest, annotations, a1, a2, full_grouping_records=True
        )


def test_embeddings_use_two_text_fields_and_no_identifiers():
    np = pytest.importorskip("numpy")
    records = [
        Complaint(
            id="opaque_cid",
            review_id="opaque_rid",
            description="Normalized",
            evidence="Verbatim fragment",
        )
    ]

    class Tokenizer:
        def encode_batch(self, texts):
            assert texts == ["query: Normalized\nVerbatim fragment"]
            return [SimpleNamespace(ids=[1, 2], attention_mask=[1, 1])]

    class Session:
        def get_inputs(self):
            return [SimpleNamespace(name="input_ids")]

        def run(self, _outputs, _feed):
            return (np.array([[[1.0, 0.0], [1.0, 0.0]]]),)

    vectors, tokens = embed(records, Tokenizer(), Session(), include_evidence=True)
    assert vectors.tolist() == [[1.0, 0.0]] and tokens == 2


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        ("csv_sha256", "incorrect", "csv_sha256"),
        ("annotations_sha256", "incorrect", "annotations_sha256"),
        ("model_revision", "different", "model_revision"),
        ("full_grouping_records", False, "input mode"),
        ("tuning_thresholds", {}, "threshold grid"),
        ("selected_threshold", 0.15, "selection rule"),
    ],
)
def test_threshold_lock_rejects_mismatches(tmp_path, field, replacement, message):
    csv_path = tmp_path / "reviews.csv"
    csv_path.write_text("id,text\nfixture,My review\n")
    annotations_path = tmp_path / "annotations.json"
    annotations_path.write_text("{}")
    data = {
        "split": "tuning",
        "csv_sha256": file_sha256(csv_path),
        "annotations_sha256": file_sha256(annotations_path),
        "model": MODEL,
        "model_revision": REVISION,
        "full_grouping_records": True,
        "threshold_selection": THRESHOLD_SELECTION,
        "selected_threshold": 0.10,
        # All thresholds tie, so only 0.10 can be selected.
        "tuning_thresholds": {
            str(t): {"pairwise": scores(1, 0, 0)} for t in THRESHOLDS
        },
    }
    lock = tmp_path / "threshold-lock.json"
    lock.write_text(json.dumps({**data, field: replacement}))

    with pytest.raises(ValueError, match=message):
        read_threshold_lock(
            lock, csv_path, annotations_path, full_grouping_records=True
        )


def test_tuned_threshold_is_used_even_if_evaluation_would_choose_another(
    inputs, tmp_path, monkeypatch
):
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    source, annotations = inputs
    frozen = freeze(source, annotations, "evaluation")
    path = tmp_path / "frozen.json"
    write_atomically(path, frozen)
    _, digest, _, _ = load_frozen_extraction(path, frozen.original_reviews)
    a1, a2 = saved_runs(frozen, digest)

    encoded_splits = []

    def fake_embed(complaints, _tokenizer, _session, *, include_evidence):
        assert include_evidence
        tuning = complaints[0].id.startswith("c-t")
        encoded_splits.append("tuning" if tuning else "evaluation")
        cosine = 0.92 if tuning else 0.82
        return np.array(
            [[1.0, 0.0, 0.0], [cosine, (1 - cosine**2) ** 0.5, 0.0], [0.0, 0.0, 1.0]]
        ), 10

    monkeypatch.setattr(
        "experiments.compare_grouping.load_encoder", lambda _: (None, None)
    )
    monkeypatch.setattr("experiments.compare_grouping.embed", fake_embed)
    for name in ("model.onnx", "tokenizer.json"):
        (tmp_path / name).write_bytes(b"fixture")
    tuning_path = tmp_path / "tuning.csv"
    with source.open(newline="", encoding="utf-8") as stream:
        header, *rows = csv.reader(stream)
    with tuning_path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows([header, *rows[:3]])
    with source.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows([header, *rows[3:]])
    tuning_annotations = annotations.model_copy(
        update={
            "reviews": [row for row in annotations.reviews if row.split == "tuning"]
        }
    )
    evaluation_annotations = annotations.model_copy(
        update={
            "reviews": [row for row in annotations.reviews if row.split == "evaluation"]
        }
    )
    a1.full_grouping_records = a2.full_grouping_records = True
    result = benchmark(
        source,
        evaluation_annotations,
        a1,
        a2,
        path,
        tmp_path,
        tuning_path=tuning_path,
        tuning_annotations=tuning_annotations,
        full_grouping_records=True,
    )
    assert result["selected_threshold"] == 0.10
    assert result["evaluation"]["embeddings"]["wrong_split_pairs"] == 1
    assert result["evaluation"]["embeddings"]["llm_requests"] == 0
    assert result["evaluation"]["a1"]["pairwise"]["f1"] == 1
    assert result["evaluation"]["a2"]["wrong_merge_pairs"] == 2
    assert result["evaluation"]["a2"]["false_merge_pairs"] == [
        ["c-e1", "c-e3"],
        ["c-e2", "c-e3"],
    ]
    assert (
        result["evaluation"]["embeddings"]["cold_seconds_after_extraction_estimate"]
        >= (result["evaluation"]["embeddings"]["grouping_seconds"])
    )
    assert encoded_splits == ["tuning", "evaluation"]

    tuning_labels_path = tmp_path / "tuning-labels.json"
    tuning_labels_path.write_text(tuning_annotations.model_dump_json())
    lock = tmp_path / "threshold-lock.json"
    lock.write_text(
        json.dumps(
            tune(
                tuning_path,
                tuning_labels_path,
                tuning_annotations,
                tmp_path,
                full_grouping_records=True,
            )
        )
    )
    assert encoded_splits == ["tuning", "evaluation", "tuning"]
    encoded_splits.clear()
    locked = benchmark(
        source,
        evaluation_annotations,
        a1,
        a2,
        path,
        tmp_path,
        tuning_path=tuning_path,
        tuning_annotations=tuning_annotations,
        tuning_annotations_path=tuning_labels_path,
        threshold_lock=lock,
        full_grouping_records=True,
    )
    assert encoded_splits == ["evaluation"]
    assert locked["selected_threshold"] == result["selected_threshold"]
    assert locked["tuning_thresholds"] == result["tuning_thresholds"]
    assert locked["threshold_lock_sha256"] == file_sha256(lock)
