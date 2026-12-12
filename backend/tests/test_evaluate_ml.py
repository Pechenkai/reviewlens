import json
from pathlib import Path
from subprocess import run
from sys import executable

import pytest

from experiments.evaluate import Annotations, Predictions, score


@pytest.fixture
def case():
    gold_groups = ["g-alpha"] * 3 + ["g-beta", "g-gamma", "g-delta"]
    annotations = {
        "reviews": [
            {
                "review_id": f"review-{index}",
                "split": "evaluation",
                "complaints": [
                    {
                        "id": f"gold-{index}",
                        "description": "Жалоба",
                        "evidence": "does not work",
                        "group_id": group_id,
                    }
                ],
            }
            for index, group_id in enumerate(gold_groups, start=1)
        ]
        + [{"review_id": "tune", "split": "tuning", "complaints": None}]
    }
    predictions = {
        "extraction": [
            {
                "review_id": f"review-{index}",
                "complaints": [
                    {
                        "id": f"pred-{index}",
                        "review_id": f"review-{index}",
                        "description": "Предсказание",
                        "evidence": "does not work",
                    }
                ],
            }
            for index in range(1, 7)
        ],
        "issues": [
            {"group": {"id": f"p{i}", "complaint_ids": complaint_ids}}
            for i, complaint_ids in enumerate(
                [["pred-1", "pred-2", "pred-4"], ["pred-3"], ["pred-5"], ["pred-6"]]
            )
        ],
    }
    matches = {f"pred-{index}": f"gold-{index}" for index in range(1, 6)}
    texts = {f"review-{index}": "The app does not work today." for index in range(1, 7)}
    return annotations, predictions, matches, texts


def evaluate(case, split="evaluation", unsupported=None):
    annotations, predictions, matches, texts = case
    return score(
        Annotations.model_validate(annotations),
        Predictions.model_validate(predictions),
        matches,
        split,
        texts,
        unsupported,
    )


def test_reports_missed_spurious_merges_splits_and_retained_singletons(case):
    result = evaluate(case)
    assert result["review_count"] == 6
    assert result["evidence_checked_against_csv"]
    assert result["evidence"]["exact_substring_rate"] == 1
    assert result["summaries"] is None
    extraction = result["extraction"]
    assert extraction["precision"] == extraction["recall"] == extraction["f1"] == 5 / 6
    assert extraction["missed_gold_ids"] == ["gold-6"]
    assert extraction["spurious_predicted_ids"] == ["pred-6"]
    grouping = result["grouping"]
    assert grouping["pairwise_on_matched_complaints"]["f1"] == 1 / 3
    assert grouping["matched_complaint_count"] == 5
    assert grouping["gold_positive_pairs"] == grouping["predicted_positive_pairs"] == 3
    assert grouping["wrong_merge_pairs"] == grouping["wrong_split_pairs"] == 2
    assert grouping["retained_gold_singleton_ids"] == ["gold-5"]
    assert grouping["singleton_recall"] == 1 / 3


@pytest.mark.parametrize(
    ("pred_id", "gold_id", "error"),
    [
        ("pred-1", "gold-2", "one-to-one"),
        ("pred-1", "gold-6", "crosses reviews"),
        ("pred-1", "missing", "unknown ID"),
        ("missing", "gold-6", "unknown ID"),
    ],
)
def test_requires_consistent_human_mapping(case, pred_id, gold_id, error):
    case[2][pred_id] = gold_id
    with pytest.raises(ValueError, match=error):
        evaluate(case)


def test_grouping_must_partition_every_prediction(case):
    case[1]["issues"].pop()
    with pytest.raises(ValueError, match="missing from groups"):
        evaluate(case)


@pytest.mark.parametrize("evidence", ["invented", "", "  "])
def test_wrong_predicted_evidence_is_counted_but_cannot_be_matched(case, evidence):
    case[1]["extraction"][0]["complaints"][0]["evidence"] = evidence
    with pytest.raises(ValueError, match="inexact evidence cannot match"):
        evaluate(case)

    del case[2]["pred-1"]
    result = evaluate(case)
    assert result["evidence"] == {
        "prediction_count": 6,
        "exact_substring_count": 5,
        "exact_substring_rate": 5 / 6,
        "invalid_predicted_ids": ["pred-1"],
    }
    assert "pred-1" in result["extraction"]["spurious_predicted_ids"]


def test_wrong_gold_evidence_is_rejected_if_csv_supplied(case):
    case[0]["reviews"][0]["complaints"][0]["evidence"] = "invented"
    with pytest.raises(ValueError, match="Gold evidence absent"):
        evaluate(case)


def test_all_summary_counts_must_be_reviewed(case):
    counts = {"p0": 0, "p1": 1, "p2": 1, "p3": 3}
    assert evaluate(case, unsupported=counts)["summaries"] == {
        "reviewed_group_count": 4,
        "unsupported_detail_count": 5,
    }
    with pytest.raises(ValueError, match="non-negative count"):
        evaluate(case, unsupported={**counts, "p0": -1})
    with pytest.raises(ValueError, match="each selected group"):
        evaluate(
            case,
            unsupported={key: count for key, count in counts.items() if key != "p0"},
        )


def test_unreviewed_reviews_are_rejected_only_in_selected_split(case):
    with pytest.raises(ValueError, match="Unreviewed annotation: tune"):
        evaluate(case, "tuning")


def test_llm_assisted_draft_requires_confirmation(case):
    case[0]["provenance"] = {
        "source": "LLM-assisted",
        "status": "pending_human_review",
    }
    with pytest.raises(ValueError, match="pending human review"):
        evaluate(case)
    case[0]["provenance"]["status"] = "human_reviewed"
    assert evaluate(case)["extraction"]["true_positives"] == 5


def test_all_gold_singletons_distinguish_undefined_from_false_merges(case):
    for row in case[0]["reviews"][:-1]:
        row["complaints"][0]["group_id"] = row["review_id"]

    grouping = evaluate(case)["grouping"]
    assert grouping["gold_positive_pairs"] == 0
    assert grouping["predicted_positive_pairs"] == 3
    pairwise = grouping["pairwise_on_matched_complaints"]
    assert pairwise["precision"] == pairwise["f1"] == 0
    assert pairwise["recall"] is None

    case[1]["issues"] = [
        {"group": {"id": f"p{i}", "complaint_ids": [f"pred-{i}"]}} for i in range(1, 7)
    ]
    grouping = evaluate(case)["grouping"]
    assert grouping["gold_positive_pairs"] == grouping["predicted_positive_pairs"] == 0
    pairwise = grouping["pairwise_on_matched_complaints"]
    assert pairwise["precision"] is pairwise["recall"] is pairwise["f1"] is None


def test_review_with_no_complaints_has_no_defined_precision_or_recall():
    result = score(
        Annotations.model_validate(
            {"reviews": [{"review_id": "r", "split": "evaluation", "complaints": []}]}
        ),
        Predictions.model_validate(
            {"extraction": [{"review_id": "r", "complaints": []}], "issues": []}
        ),
        {},
        "evaluation",
    )
    assert result["evidence"] is None
    assert result["extraction"]["precision"] is None
    assert result["extraction"]["recall"] is None
    assert result["grouping"]["pairwise_on_matched_complaints"]["f1"] is None


def test_cli_accepts_pipeline_export_and_original_review_csv(case, tmp_path):
    annotations, predictions, matches, texts = case
    paths = {}
    for flag, payload in (
        ("annotations", annotations),
        ("predictions", predictions),
        ("matches", matches),
        ("unsupported", {"p0": 0, "p1": 1, "p2": 1, "p3": 3}),
    ):
        path = tmp_path / f"{flag}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        paths[flag] = path

    csv_path = tmp_path / "reviews.csv"
    csv_path.write_text(
        "id,text\n" + "".join(f"{key},{text}\n" for key, text in texts.items()),
        encoding="utf-8",
    )
    cmd = [
        executable,
        "-m",
        "experiments.evaluate",
        "--split",
        "evaluation",
        "--reviews-csv",
        str(csv_path),
    ]
    for flag, path in paths.items():
        cmd.extend([f"--{flag}", str(path)])
    result = run(
        cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True, check=True
    )
    assert json.loads(result.stdout) == evaluate(
        case, unsupported={"p0": 0, "p1": 1, "p2": 1, "p3": 3}
    )

    paths["matches"].write_text(
        '{"pred-1":"gold-1","pred-1":"gold-2"}', encoding="utf-8"
    )
    result = run(
        cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True, check=False
    )
    assert result.returncode == 2
    assert b"Duplicate JSON object key" in result.stderr
