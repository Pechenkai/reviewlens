import pytest

from experiments.compare_baselines import compare
from experiments.compare_models import SavedExperiment
from experiments.evaluate import Annotations


def artifact(variant, complaints):
    extraction = [
        {"review_id": key, "complaints": [complaint]}
        for key, complaint in zip(("r1", "r2"), complaints, strict=True)
    ]
    match variant:
        case "a1":
            groups = [["p1", "p2"]]
        case "a2":
            groups = [["p1"], ["p2"]]
    return SavedExperiment(
        extraction=extraction,
        issues=[
            {
                "group": {
                    "id": f"i{index}",
                    "title": "Сбой",
                    "description": "Сбой при сохранении.",
                    "complaint_ids": ids,
                },
                "reviews": [],
                "review_count": len(ids),
                "review_share": len(ids) / 2,
                "average_rating": None,
                "priority": "high",
            }
            for index, ids in enumerate(groups, 1)
        ],
        summary={
            "total_reviews": 2,
            "negative_reviews": None,
            "reviews_with_issues": 2,
            "average_rating": None,
            "total_issues": len(groups),
            "duration_seconds": 2,
        },
        usage={"input_tokens": 12, "output_tokens": 4},
        fingerprint=variant,
        model="gemini",
        provider_route="google",
        requests=1,
        original_reviews=[{"id": key, "text": "Save failed"} for key in ("r1", "r2")],
        configuration={"llm": {"model": "gemini"}, "pipeline": {"variant": variant}},
        frozen_extraction_sha256="same-input",
        frozen_extraction_seconds=3,
        stage_seconds={"aggregation": 0.1},
        attempts=[
            {
                "request_number": 1,
                "call_id": 1,
                "attempt_number": 1,
                "schema": "GroupResponse",
                "reason": "success",
                "http_status": 200,
                "duration_seconds": 0.5,
                "pacing_seconds": 1.25,
                "queue_seconds": 0,
            }
        ],
    )


def test_comparison_reports_human_metrics_and_original_elapsed_time():
    complaints = [
        {
            "id": f"p{i}",
            "review_id": f"r{i}",
            "description": "Сбой",
            "evidence": "Save failed",
        }
        for i in (1, 2)
    ]
    annotations = Annotations.model_validate(
        {
            "reviews": [
                {
                    "review_id": f"r{i}",
                    "split": "tuning",
                    "complaints": [
                        {
                            "id": f"gold{i}",
                            "group_id": "save",
                            "description": "Сбой",
                            "evidence": "Save failed",
                        }
                    ],
                }
                for i in (1, 2)
            ]
        }
    )
    a1, a2 = (artifact(variant, complaints) for variant in ("a1", "a2"))
    matches = {"p1": "gold1", "p2": "gold2"}
    unsupported = {"a1": {"i1": 1}, "a2": {"i1": 0, "i2": 0}}
    table = compare(a1, a2, annotations, matches, unsupported)
    assert "| Extraction F1 | 1.000 | 1.000 |" in table
    assert "| Grouping pairwise precision | 1.000 | — |" in table
    assert "| Grouping pairwise recall | 1.000 | 0.000 |" in table
    assert "| Grouping pairwise F1 | 1.000 | 0.000 |" in table
    assert "| Эталонные положительные пары | 1 | 1 |" in table
    assert "| Предсказанные положительные пары | 1 | 0 |" in table
    assert "| Ошибочно разделённые пары | 0 | 1 |" in table
    assert "| Ожидание RPM, сумма с | 1.250 | 1.250 |" in table
    assert "| Неподтверждённые детали | 1 | 0 |" in table
    assert "| Оценка полного времени с общим извлечением, с | 5.000 | 5.000 |" in table
    with pytest.raises(ValueError, match="одинаковое замороженное"):
        compare(
            a1,
            a2.model_copy(update={"frozen_extraction_sha256": "different"}),
            annotations,
            matches,
            unsupported,
        )
