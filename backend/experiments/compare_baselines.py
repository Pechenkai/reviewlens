"""Compare complete A1/A2 artifacts with human-labelled tuning data."""

import argparse
from pathlib import Path

from pydantic import StrictInt, TypeAdapter

from .compare_models import SavedExperiment
from .evaluate import Annotations, Predictions, load_json, score


def performance(run: SavedExperiment) -> dict[str, float | int | None]:
    candidates = run.attempts
    return {
        "wall": run.summary.duration_seconds,
        "estimated_full": run.summary.duration_seconds + run.frozen_extraction_seconds
        if run.frozen_extraction_seconds is not None
        else None,
        "success_http": sum(
            a.duration_seconds for a in candidates if a.reason == "success"
        )
        if candidates is not None
        else None,
        "failed_http": sum(
            a.duration_seconds for a in candidates if a.reason != "success"
        )
        if candidates is not None
        else None,
        "retry_http": sum(
            a.duration_seconds for a in candidates if a.attempt_number > 1
        )
        if candidates is not None
        else None,
        "pacing": sum(a.pacing_seconds for a in candidates)
        if candidates is not None
        else None,
        "backoff": sum(a.backoff_seconds for a in candidates)
        if candidates is not None
        else None,
        "requests": run.requests,
        "input_tokens": run.usage.input_tokens if run.usage.reported else None,
        "output_tokens": run.usage.output_tokens if run.usage.reported else None,
        "reasoning_tokens": run.usage.reasoning_tokens,
    }


def compare(
    a1: SavedExperiment,
    a2: SavedExperiment,
    annotations: Annotations,
    matches: dict[str, str],
    unsupported: dict[str, dict[str, int]],
) -> str:
    if (
        not a1.frozen_extraction_sha256
        or a1.frozen_extraction_sha256 != a2.frozen_extraction_sha256
        or a1.frozen_extraction_seconds != a2.frozen_extraction_seconds
        or a1.extraction != a2.extraction
        or a1.original_reviews is None
        or a1.original_reviews != a2.original_reviews
    ):
        raise ValueError(
            "Артефакты должны использовать одинаковое замороженное извлечение и оригиналы."
        )
    if {r.id for r in a1.original_reviews} != {
        item.review_id for item in annotations.reviews if item.split == "tuning"
    }:
        raise ValueError("Для сравнения нужны ровно оригиналы tuning.")
    if a1.configuration is None or a2.configuration is None:
        raise ValueError("В артефактах отсутствует конфигурация.")
    if a1.configuration["llm"] != a2.configuration["llm"]:
        raise ValueError("Для сравнения нужна одинаковая конфигурация провайдера.")
    first_config = {**a1.configuration["pipeline"]}
    second_config = {**a2.configuration["pipeline"]}
    if (
        first_config.pop("variant", None) != "a1"
        or second_config.pop("variant", None) != "a2"
    ):
        raise ValueError("Ожидаются артефакты A1 и A2 в указанном порядке.")
    if first_config != second_config:
        raise ValueError("Варианты должны отличаться только способом группировки.")
    texts = {review.id: review.text for review in a1.original_reviews}
    records = []
    for name, run in (("a1", a1), ("a2", a2)):
        quality = score(
            annotations,
            Predictions.model_validate(run.model_dump()),
            matches,
            "tuning",
            texts,
            unsupported[name],
        )
        perf = performance(run)
        perf.update(
            {
                f"extraction_{metric}": quality["extraction"][metric]
                for metric in ("precision", "recall", "f1")
            }
        )
        pairwise = quality["grouping"]["pairwise_on_matched_complaints"]
        perf.update(
            {
                f"grouping_{metric}": pairwise[metric]
                for metric in ("precision", "recall", "f1")
            }
        )
        for field in (
            "matched_complaint_count",
            "gold_positive_pairs",
            "predicted_positive_pairs",
            "wrong_merge_pairs",
            "wrong_split_pairs",
        ):
            perf[field] = quality["grouping"][field]
        perf["exact_evidence_rate"] = quality["evidence"]["exact_substring_rate"]
        perf["unsupported"] = quality["summaries"]["unsupported_detail_count"]
        records.append(perf)

    def format_value(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value:.3f}" if isinstance(value, float) else str(value)

    rows = ["| Метрика | A1 | A2 |", "| --- | ---: | ---: |"]
    for field, title in (
        ("wall", "Время прогона с готовым извлечением, с"),
        ("estimated_full", "Оценка полного времени с общим извлечением, с"),
        ("success_http", "Успешные HTTP-попытки, сумма с"),
        ("failed_http", "Неуспешные HTTP-попытки, сумма с"),
        ("retry_http", "Попытки №2 и выше, сумма с (включая успешные)"),
        ("pacing", "Ожидание RPM, сумма с"),
        ("backoff", "Retry backoff, сумма с"),
        ("requests", "HTTP-попытки"),
        ("input_tokens", "Входные токены"),
        ("output_tokens", "Выходные токены"),
        ("reasoning_tokens", "Reasoning tokens"),
        ("extraction_precision", "Extraction precision"),
        ("extraction_recall", "Extraction recall"),
        ("extraction_f1", "Extraction F1"),
        ("grouping_precision", "Grouping pairwise precision"),
        ("grouping_recall", "Grouping pairwise recall"),
        ("grouping_f1", "Grouping pairwise F1"),
        ("matched_complaint_count", "Сопоставленные жалобы"),
        ("gold_positive_pairs", "Эталонные положительные пары"),
        ("predicted_positive_pairs", "Предсказанные положительные пары"),
        ("wrong_merge_pairs", "Ошибочно объединённые пары"),
        ("wrong_split_pairs", "Ошибочно разделённые пары"),
        ("exact_evidence_rate", "Доля точных цитат"),
        ("unsupported", "Неподтверждённые детали"),
    ):
        rows.append(
            f"| {title} | {format_value(records[0][field])} | {format_value(records[1][field])} |"
        )
    for stage in dict.fromkeys(
        stage for run in (a1, a2) for stage in run.stage_seconds or {}
    ):
        values = [
            format_value((run.stage_seconds or {}).get(stage)) for run in (a1, a2)
        ]
        rows.append(f"| Стадия `{stage}`, с | {values[0]} | {values[1]} |")
    rows.append(
        "\nПары считаются среди сопоставленных жалоб. "
        "Прочерк в метрике означает отсутствие знаменателя."
    )
    return "\n".join(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("a1", "a2", "annotations", "matches", "unsupported"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    try:
        table = compare(
            SavedExperiment.model_validate_json(args.a1.read_bytes()),
            SavedExperiment.model_validate_json(args.a2.read_bytes()),
            Annotations.model_validate(load_json(args.annotations)),
            TypeAdapter(dict[str, str]).validate_python(load_json(args.matches)),
            TypeAdapter(dict[str, dict[str, StrictInt]]).validate_python(
                load_json(args.unsupported)
            ),
        )
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(2, f"Сравнение остановлено: {exc}\n")
    print(table)


if __name__ == "__main__":
    main()
