import csv
from copy import deepcopy

import pytest

from experiments.compare_grouping import (
    BenchmarkAnnotations,
    benchmark,
    compare_saved_llm,
    freeze,
    measure_groups,
    validate_splits,
)
from experiments.compare_models import load_frozen_extraction, write_atomically
from reviewlens_ml.schemas import ComplaintGroup, IssueResult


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
    assert scored["retained_gold_singletons"] == 1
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

    def fake_embed(complaints, _tokenizer, _session):
        tuning = complaints[0].id.startswith("c-t")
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
    result = benchmark(source, annotations, a1, a2, path, tmp_path)
    assert result["selected_threshold"] == 0.10
    assert result["evaluation"]["embeddings"]["wrong_split_pairs"] == 1
    assert result["evaluation"]["embeddings"]["llm_requests"] == 0
    assert result["evaluation"]["a1"]["pairwise"]["f1"] == 1
    assert result["evaluation"]["a2"]["wrong_merge_pairs"] == 2
