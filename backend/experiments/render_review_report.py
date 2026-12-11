"""Generate an editable Markdown worksheet for one frozen corpus split.

Run from backend/ with `python -m experiments.render_review_report --help`.
Without --result the file is a blank human worksheet. With --result, supply one
complete PipelineResult JSON for the same split and declare its source. Write a
fresh file for each run, so an existing human worksheet is never overwritten.
"""

import argparse
import re
from math import isfinite
from pathlib import Path
from typing import Literal

from reviewlens_ml.schemas import PipelineResult

from .evaluate import load_json, load_review_texts

Split = Literal["tuning", "evaluation"]
ResultKind = Literal["provider", "fake"]
SPLIT_COUNTS = {"tuning": 10, "evaluation": 30}
STAGES = {
    "preprocessing": "Подготовка",
    "extraction": "Извлечение жалоб",
    "clustering": "Группировка",
    "summarization": "Создание сводок",
    "aggregation": "Агрегация",
}


def text_block(value: str) -> str:
    """Preserve original line breaks and keep review text out of Markdown markup."""
    longest = max((len(ticks) for ticks in re.findall(r"`+", value)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{value}\n{fence}"


def format_value(value: object) -> str:
    return "нет данных" if value is None else str(value)


def metadata_lines(result: PipelineResult, metadata: dict) -> list[str]:
    summary = result.summary
    lines = [
        f"- Исходных отзывов — {summary.total_reviews}",
        f"- Отзывов с жалобами — {summary.reviews_with_issues}",
        f"- Отзывов с оценкой 1–2 — {format_value(summary.negative_reviews)}",
        f"- Средняя оценка — {format_value(summary.average_rating)}",
        f"- Опубликованных проблем — {summary.total_issues}",
        f"- Полное время прогона — {summary.duration_seconds:.3f} с",
    ]
    if result.usage.reported:
        lines.append(
            f"- Токены входа / выхода — {result.usage.input_tokens} / {result.usage.output_tokens}"
        )
    else:
        lines.append(
            "- Токены входа / выхода — учёт неполный "
            f"({result.usage.input_tokens} / {result.usage.output_tokens} сообщено)"
        )
    if isinstance(model := metadata.get("model"), str) and re.fullmatch(
        r"[a-zA-Z0-9._:/-]+", model
    ):
        lines.append(f"- Модель — `{model}`")
    for field, label in (
        ("requests", "Сетевых запросов"),
        ("generation_calls", "Обращений из пайплайна к адаптеру"),
        ("transport_retries", "Повторов на уровне HTTP"),
        ("retry_count", "Повторных запросов всего"),
    ):
        count = metadata.get(field)
        lines.append(
            f"- {label} — {count if type(count) is int and count >= 0 else 'нет данных'}"
        )
    times = metadata.get("stage_seconds")
    lines.extend(["", "Длительность этапов", ""])
    for key, label in STAGES.items():
        seconds = times.get(key) if isinstance(times, dict) else None
        if key == "clustering" and seconds is None and isinstance(times, dict):
            seconds = times.get("grouping")
        value = (
            f"{seconds:.3f} с"
            if type(seconds) in (float, int) and isfinite(seconds) and seconds >= 0
            else "нет данных"
        )
        lines.append(f"- {label} — {value}")
    return lines


def render_report(
    split: Split,
    review_ids: list[str],
    texts: dict[str, str],
    *,
    result: PipelineResult | None = None,
    result_kind: ResultKind | None = None,
    metadata: dict | None = None,
) -> str:
    expected = SPLIT_COUNTS[split]
    if len(review_ids) != expected or len(set(review_ids)) != expected:
        raise ValueError(f"{split} должен содержать ровно {expected} уникальных ID.")
    if not set(review_ids) <= texts.keys():
        raise ValueError(f"В CSV отсутствуют отзывы для разбиения {split}.")
    if (result is None) != (result_kind is None):
        raise ValueError(
            "Для результата необходимо указать, получен ли он от provider или fake."
        )

    extracted = {}
    groups_by_complaint = {}
    if result is not None:
        extracted = {entry.review_id: entry.complaints for entry in result.extraction}
        if (
            len(extracted) != len(result.extraction)
            or set(extracted) != set(review_ids)
            or result.summary.total_reviews != expected
        ):
            raise ValueError(
                "Результат должен покрывать выбранное разбиение целиком и без примесей."
            )
        complaint_ids = set()
        for review_id, complaints in extracted.items():
            for complaint in complaints:
                if complaint.review_id != review_id or complaint.id in complaint_ids:
                    raise ValueError(
                        "В результате найден повторный или неверно связанный ID жалобы."
                    )
                complaint_ids.add(complaint.id)
        group_ids = set()
        for issue in result.issues:
            if issue.group.id in group_ids or not issue.group.complaint_ids:
                raise ValueError("В результате найдена повторная или пустая группа.")
            group_ids.add(issue.group.id)
            for complaint_id in issue.group.complaint_ids:
                if complaint_id in groups_by_complaint:
                    raise ValueError("Жалоба отнесена к нескольким группам.")
                groups_by_complaint[complaint_id] = issue.group.id
        if complaint_ids != groups_by_complaint.keys():
            raise ValueError("Группы должны покрывать все предсказанные жалобы.")

    split_name = (
        "Настроечная выборка (tuning)"
        if split == "tuning"
        else "Отложенная выборка (holdout)"
    )
    lines = [
        f"# {split_name} — {expected} отзывов",
        "",
        (
            "Отмечайте решение рядом с каждой жалобой. Если нашли пропуск, запишите конкретную "
            "проблему, дословную цитату и эталонную группу. Скопируйте блок пропущенной жалобы "
            "для каждой дополнительной записи."
        ),
        "",
        (
            "Эталонные группы назначает человек. Один и тот же ID группы используйте "
            "для жалоб об одной конкретной проблеме, включая жалобы в разных отзывах."
        ),
        "",
    ]
    if split == "evaluation":
        lines.extend(["Используйте эту выборку только для итоговой проверки.", ""])
    if result is None:
        lines.extend(["**Результаты модели для этой выборки отсутствуют.**", ""])
    else:
        label = (
            "вызов настроенного провайдера"
            if result_kind == "provider"
            else "локальный FakeLLM"
        )
        lines.extend([f"Источник предсказаний — {label}.", "", "## Итог прогона", ""])
        lines.extend(metadata_lines(result, metadata or {}))
        lines.extend(["", "## Группы для ручной проверки", ""])
        if not result.issues:
            lines.extend(["Модель не сформировала групп.", ""])
        for issue in result.issues:
            group = issue.group
            lines.extend(
                [
                    f"### Группа `{group.id}`",
                    "",
                    text_block(f"{group.title}\n{group.description}"),
                    "",
                    f"- Объём — {issue.review_count} отзывов ({issue.review_share:.1%})",
                    f"- Средняя оценка — {format_value(issue.average_rating)}",
                    f"- Приоритет — `{issue.priority}`",
                    "- ID жалоб — "
                    + ", ".join(f"`{key}`" for key in group.complaint_ids),
                    "- Вердикт по группе (оставить / разделить / объединить) — ",
                    "- Эталонная группа и замечания — ",
                    "",
                ]
            )

    lines.extend(["## Отзывы", ""])
    for index, review_id in enumerate(review_ids, 1):
        text = texts[review_id]
        lines.extend(
            [f"### {index}. `{review_id}`", "", "Оригинал", "", text_block(text), ""]
        )
        if result is None:
            lines.append("- Предсказанные жалобы и evidence — ожидают прогона")
            lines.append(
                "- Решение по жалобе после прогона (подтвердить / отклонить) — "
            )
            lines.append("- Эталонная группа для подтверждённой жалобы — ")
        elif not extracted[review_id]:
            lines.extend(
                [
                    "- Модель вернула пустой список жалоб",
                    "- Согласны с отсутствием жалоб (да / нет) — ",
                ]
            )
        else:
            for complaint in extracted[review_id]:
                flag = (
                    "цитата найдена в оригинале"
                    if complaint.evidence.strip() and complaint.evidence in text
                    else "цитата отсутствует в оригинале"
                )
                lines.extend(
                    [
                        f"#### Жалоба `{complaint.id}`",
                        "",
                        text_block(complaint.description),
                        "",
                        f"Evidence ({flag})",
                        "",
                        text_block(complaint.evidence),
                        "",
                        f"- Группа модели — `{groups_by_complaint[complaint.id]}`",
                        "- Решение (подтвердить / отклонить) — ",
                        "- Эталонная группа и замечания — ",
                        "",
                    ]
                )
        lines.extend(
            [
                "- Пропущенная жалоба — ",
                "- Дословный фрагмент для пропуска — ",
                "- Эталонная группа для пропуска — ",
                "",
            ]
        )

    lines.extend(
        [
            "## Источник",
            "",
            (
                "Üstün Özen и Fatih Demir, версия 1. ReviewLens отобрал один пакет приложения "
                "из корпуса и сохранил оригиналы выбранных отзывов. "
                "[Источник](https://data.mendeley.com/datasets/dnkdxxdpzk/1) "
                "· [Лицензия CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)"
            ),
            "",
        ]
    )
    return "\n".join(line.rstrip() for line in lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=tuple(SPLIT_COUNTS), required=True)
    parser.add_argument(
        "--reviews", type=Path, default=Path("experiments/data/evaluation.csv")
    )
    parser.add_argument(
        "--manifest", type=Path, default=Path("experiments/data/manifest.json")
    )
    parser.add_argument(
        "--result", type=Path, help="Local PipelineResult or SavedExperiment JSON."
    )
    parser.add_argument("--result-kind", choices=("provider", "fake"))
    parser.add_argument("--output", type=Path, required=True, help="New Markdown file.")
    args = parser.parse_args()
    try:
        manifest = load_json(args.manifest)
        split_ids = manifest["review_ids"][args.split]
        metadata = load_json(args.result) if args.result else None
        report = render_report(
            args.split,
            split_ids,
            load_review_texts(args.reviews),
            result=PipelineResult.model_validate(metadata) if args.result else None,
            result_kind=args.result_kind,
            metadata=metadata,
        )
        with args.output.open("x", encoding="utf-8", newline="\n") as file:
            file.write(report)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"Отчёт не создан: {error}\n")


if __name__ == "__main__":
    main()
