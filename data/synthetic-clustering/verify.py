"""Recalculate the expected grouping metrics on the synthetic reviews."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).parent
TITLES = {
    "G01": "Ошибка входа в аккаунт",
    "G02": "Ошибка восстановления пароля",
    "G03": "Самопроизвольное завершение сессии",
    "G04": "Аварийное закрытие приложения",
    "G05": "Зависание приложения при открытом экране",
    "G06": "Медленная загрузка",
    "G07": "Уведомления не приходят",
    "G08": "Уведомления приходят с задержкой",
    "G09": "Экспорт создаёт пустой чек",
    "G10": "Двойное списание за один заказ",
}


def expected_report():
    source = ROOT / "reviews.csv"
    with source.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    reviews = {row["id"]: row for row in rows}
    labels = json.loads((ROOT / "annotations.json").read_text(encoding="utf-8"))[
        "reviews"
    ]
    if len(reviews) != len(rows) or [item["review_id"] for item in labels] != list(
        reviews
    ):
        raise ValueError(
            "CSV and annotations must have the same unique IDs in CSV order."
        )

    groups = {key: {"complaints": [], "reviews": {}} for key in TITLES}
    seen_ids = set()
    for label in labels:
        review_id = label["review_id"]
        for complaint in label["complaints"]:
            complaint_id = complaint["id"]
            group = groups[complaint["group_id"]]
            if complaint_id in seen_ids:
                raise ValueError(f"Duplicate complaint ID: {complaint_id}")
            if (
                not complaint["evidence"]
                or complaint["evidence"] not in reviews[review_id]["text"]
            ):
                raise ValueError(f"Evidence is not a literal substring: {complaint_id}")
            seen_ids.add(complaint_id)
            group["complaints"].append(complaint_id)
            group["reviews"][review_id] = reviews[review_id]

    issues = []
    for group_id, group in groups.items():
        review_ids = list(group["reviews"])
        share = len(review_ids) / len(reviews)
        ratings = [
            int(row["rating"]) for row in group["reviews"].values() if row["rating"]
        ]
        issues.append(
            {
                "group_id": group_id,
                "title": TITLES[group_id],
                "complaint_ids": group["complaints"],
                "review_ids": review_ids,
                "review_count": len(review_ids),
                "review_share": share,
                "average_rating": mean(ratings) if ratings else None,
                "priority": "high"
                if share >= 0.15
                else "medium"
                if share >= 0.05
                else "low",
            }
        )
    issues.sort(key=lambda issue: (-issue["review_count"], issue["group_id"]))
    return {
        "csv_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "total_reviews": len(reviews),
        "total_complaints": len(seen_ids),
        "reviews_with_issues": sum(bool(label["complaints"]) for label in labels),
        "total_groups": len(issues),
        "issues": issues,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="Update the committed metrics."
    )
    args = parser.parse_args()
    expected = expected_report()
    target = ROOT / "expected.json"
    if args.write:
        target.write_text(
            json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    elif json.loads(target.read_text(encoding="utf-8")) != expected:
        raise SystemExit("Expected metrics differ from the CSV and annotations.")
    print(
        f"{expected['total_reviews']} reviews, {expected['total_complaints']} complaints, {expected['total_groups']} groups"
    )
