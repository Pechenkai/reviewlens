from pathlib import Path

import pytest

from experiments.evaluate import load_json, load_review_texts
from experiments.render_review_report import render_report, text_block
from reviewlens_ml.schemas import PipelineResult

DATA = Path(__file__).resolve().parents[1] / "experiments/data"


@pytest.mark.parametrize(
    ("split", "filename", "count"),
    [("tuning", "tuning.md", 10), ("evaluation", "holdout.md", 30)],
)
def test_frozen_worksheet_has_every_selected_original(split, filename, count):
    ids = load_json(DATA / "manifest.json")["review_ids"][split]
    texts = load_review_texts(DATA / "evaluation.csv")
    report = render_report(split, ids, texts)

    assert len(ids) == count
    assert report == (DATA / "qa" / filename).read_text(encoding="utf-8")
    assert report.count("Пропущенная жалоба") == count
    assert report.count("### ") == count
    assert "Результаты модели для этой выборки отсутствуют." in report
    for i, review_id in enumerate(ids, 1):
        assert f"### {i}. `{review_id}`" in report
        assert text_block(texts[review_id]) in report


def test_source_boundaries_are_not_interpreted_as_markdown():
    source = "alpha\n````\n# Heading  \n<em>original</em>"
    assert text_block(source) == f"`````text\n{source}\n`````"


def test_report_includes_predictions_group_metrics_and_explicit_fake_label():
    ids = [f"review-{i}" for i in range(10)]
    texts = {key: "Fails when syncing." for key in ids}
    complaint = {
        "id": "complaint-1",
        "review_id": ids[0],
        "description": "Сбой синхронизации",
        "evidence": "Fails when syncing",
    }
    result = PipelineResult.model_validate(
        {
            "extraction": [
                {"review_id": key, "complaints": [complaint] if i == 0 else []}
                for i, key in enumerate(ids)
            ],
            "issues": [
                {
                    "group": {
                        "id": "issue-1",
                        "title": "Синхронизация",
                        "description": "Ошибка при синхронизации.",
                        "complaint_ids": [complaint["id"]],
                    },
                    "reviews": [
                        {
                            "review": {"id": ids[0], "text": texts[ids[0]]},
                            "evidence": [complaint["evidence"]],
                        }
                    ],
                    "review_count": 1,
                    "review_share": 0.1,
                    "average_rating": None,
                    "priority": "medium",
                }
            ],
            "summary": {
                "total_reviews": 10,
                "negative_reviews": None,
                "reviews_with_issues": 1,
                "average_rating": None,
                "total_issues": 1,
                "duration_seconds": 1.25,
            },
            "usage": {"input_tokens": 25, "output_tokens": 10},
        }
    )
    report = render_report(
        "tuning",
        ids,
        texts,
        result=result,
        result_kind="fake",
        metadata={
            "requests": 3,
            "transport_retries": 1,
            "retry_count": 2,
            "stage_seconds": {"grouping": 0.25},
        },
    )
    assert "Источник предсказаний — локальный FakeLLM." in report
    assert "### Группа `issue-1`" in report
    assert "#### Жалоба `complaint-1`" in report
    assert "Evidence (цитата найдена в оригинале)" in report
    assert "- Токены входа / выхода — 25 / 10" in report
    assert "- Группировка — 0.250 с" in report
    assert "- Сетевых запросов — 3" in report
    assert "- Повторных запросов всего — 2" in report
    assert "- Извлечение жалоб — нет данных" in report
    with pytest.raises(ValueError, match="provider или fake"):
        render_report("tuning", ids, texts, result=result)
    with pytest.raises(ValueError, match="покрывать выбранное разбиение"):
        render_report(
            "tuning",
            ids,
            texts,
            result=result.model_copy(update={"extraction": result.extraction[:-1]}),
            result_kind="fake",
        )
