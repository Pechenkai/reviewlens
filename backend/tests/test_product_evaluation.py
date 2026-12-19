import json
from pathlib import Path
from subprocess import run
from sys import executable

import pytest
from pydantic import ValidationError

from experiments.product_evaluation import GoldBatch, ProductRun, score, sha256

GOLD_HASH = "b" * 64


@pytest.fixture
def case():
    gold = {
        "reviews_sha256": "a" * 64,
        "frozen_at": "2026-01-01T10:00:00Z",
        "issues": [
            {"id": "g1", "description": "Сбой при входе", "important": True},
            {"id": "g2", "description": "Ошибка оплаты", "important": True},
            {"id": "g3", "description": "Размер шрифта", "important": False},
        ],
    }
    report = {
        "method": "candidate",
        "started_at": "2026-01-01T10:05:00Z",
        "gold_sha256": GOLD_HASH,
        "processing_seconds": 18.5,
        "manual_review_seconds": 21.5,
        "predicted_issue_ids": ["p1", "p2", "p3"],
        "matches": {"p1": "g1", "p2": "g3"},
    }
    return gold, report


def test_counts_important_misses_and_false_issues(case):
    gold, report = case
    result = score(
        GoldBatch.model_validate(gold), GOLD_HASH, ProductRun.model_validate(report)
    )
    assert result == {
        "method": "candidate",
        "processing_seconds": 18.5,
        "manual_review_seconds": 21.5,
        "total_seconds": 40,
        "important_gold_issue_count": 2,
        "found_important_issue_count": 1,
        "missed_important_issue_count": 1,
        "false_issue_count": 1,
        "important_issue_recall": 0.5,
        "found_important_issue_ids": ["g1"],
        "missed_important_issue_ids": ["g2"],
        "false_issue_ids": ["p3"],
    }


def test_recall_is_undefined_without_important_gold(case):
    gold, report = case
    for issue in gold["issues"]:
        issue["important"] = False
    result = score(
        GoldBatch.model_validate(gold), GOLD_HASH, ProductRun.model_validate(report)
    )
    assert result["important_issue_recall"] is None
    assert result["important_gold_issue_count"] == 0
    assert result["false_issue_count"] == 1


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"started_at": "2026-01-01T13:00:00+03:00"}, "frozen before"),
        ({"gold_sha256": "f" * 64}, "frozen before"),
        ({"predicted_issue_ids": ["p1", "p2", "p2"]}, "duplicate report"),
        ({"matches": {"p1": "g1", "p2": "g1"}}, "one-to-one"),
        ({"matches": {"p5": "g1"}}, "unknown"),
        ({"matches": {"p1": "g5"}}, "unknown"),
    ],
)
def test_rejects_mismatched_gold_and_invalid_report_mapping(case, changes, error):
    gold, report = case
    with pytest.raises(ValueError, match=error):
        score(
            GoldBatch.model_validate(gold),
            GOLD_HASH,
            ProductRun.model_validate({**report, **changes}),
        )


def test_requires_explicit_human_importance_flag(case):
    gold, _ = case
    del gold["issues"][0]["important"]
    with pytest.raises(ValidationError, match="important"):
        GoldBatch.model_validate(gold)


@pytest.mark.parametrize("invalid", [-1, True, float("inf")])
def test_rejects_invalid_duration(case, invalid):
    _, report = case
    with pytest.raises(ValidationError, match="manual_review_seconds"):
        ProductRun.model_validate({**report, "manual_review_seconds": invalid})


def test_cli_compares_original_report_and_manual_baseline_on_same_input(case, tmp_path):
    gold, report = case
    reviews_path = tmp_path / "reviews.csv"
    reviews_path.write_text("id,text\nr1,Sign in fails.\n", encoding="utf-8")
    gold["reviews_sha256"] = sha256(reviews_path)
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(json.dumps(gold), encoding="utf-8")
    report["gold_sha256"] = sha256(gold_path)
    run_path = tmp_path / "candidate.json"
    run_path.write_text(json.dumps(report), encoding="utf-8")
    baseline_path = tmp_path / "manual.json"
    baseline = {
        **report,
        "method": "manual",
        "processing_seconds": 0,
        "manual_review_seconds": 60,
        "predicted_issue_ids": ["m1", "m2"],
        "matches": {"m1": "g1", "m2": "g2"},
    }
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")

    cli = [
        executable,
        "-m",
        "experiments.product_evaluation",
        "--reviews-csv",
        str(reviews_path),
        "--gold",
        str(gold_path),
        "--run",
        str(run_path),
        "--baseline",
        str(baseline_path),
    ]
    backend = Path(__file__).resolve().parents[1]
    result = json.loads(run(cli, cwd=backend, capture_output=True, check=True).stdout)
    assert result["review_count"] == 1
    assert result["seconds_saved_vs_baseline"] == 20
    assert result["fraction_saved_vs_baseline"] == pytest.approx(1 / 3)
    assert result["run"]["important_issue_recall"] == 0.5
    assert result["baseline"]["important_issue_recall"] == 1
    assert result["baseline"]["false_issue_count"] == 0

    reviews_path.write_text("id,text\nr2,Payment fails.\n", encoding="utf-8")
    failure = run(cli, cwd=backend, capture_output=True, check=False)
    assert failure.returncode == 2
    assert b"does not match the frozen gold" in failure.stderr
