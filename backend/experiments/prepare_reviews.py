"""Build ReviewLens samples from the pinned CC BY 4.0 Mendeley CSV."""

import argparse
import csv
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import TypedDict

SOURCE_DOI = "10.17632/dnkdxxdpzk.1"
SOURCE_SHA256 = "9e8db8c3e34472bf105321222c687bc8b819bdf64c3e08b1c65e590db7208c15"
SOURCE_FILE = "reviews_all_GenAI.csv"
APP_PACKAGE = "ai.perplexity.app.android"
SEED = "reviewlens-review-samples-v1"
RATINGS = range(1, 6)
TUNING_PER_RATING = 2
EVALUATION_PER_RATING = 6
DEMO_COUNT = 200
# Entire records omitted after inspecting the text for self-identification.
MANUAL_EXCLUSIONS = frozenset(
    (
        "a626a15e-b26c-41e4-bef1-d539d24a9259",
        "c038cd14-af59-408a-a2da-6fc0725e6c36",
        "f0471a42-0ee0-4ac0-ae7c-1a132b587088",
        "febddbcc-6b68-4ffe-b509-96f5a7ad288b",
    )
)
CONTACT = re.compile(
    r"\b(?:https?://|www\.)\S+|\b[\w.%+-]+@[\w.-]+\.[a-z]{2,}\b|"
    r"(?<!\w)@[\w.]{2,}\b|(?<!\w)(?:\d[\s().-]*){9,}(?!\w)",
    re.IGNORECASE,
)


class ReviewRow(TypedDict):
    id: str
    text: str
    rating: int
    date: str


def read_candidates(source: Path) -> dict[int, list[ReviewRow]]:
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != SOURCE_SHA256:
        raise ValueError(
            f"Expected the published source SHA-256 {SOURCE_SHA256}, got {digest}"
        )

    by_rating: dict[int, list[ReviewRow]] = {rating: [] for rating in RATINGS}
    seen: set[str] = set()
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if (row["package_name"], row["scrape_lang"], row["scrape_country"]) != (
                APP_PACKAGE,
                "en",
                "us",
            ):
                continue
            review_id = row["review_id"]
            text = row["content"]
            if (
                not review_id
                or review_id in MANUAL_EXCLUSIONS
                or not text.strip()
                or CONTACT.search(text)
            ):
                continue
            if review_id in seen:
                raise ValueError(f"Duplicate review identifier: {review_id}")
            seen.add(review_id)
            rating = int(row["score"])
            by_rating[rating].append(
                {
                    "id": review_id,
                    "text": text,
                    "rating": rating,
                    "date": datetime.fromisoformat(row["at_utc"]).date().isoformat(),
                }
            )

    for rows in by_rating.values():
        rows.sort(
            key=lambda row: hashlib.sha256(f"{SEED}:{row['id']}".encode()).digest()
        )
    return by_rating


def sample_reviews(
    by_rating: dict[int, list[ReviewRow]],
) -> tuple[list[ReviewRow], list[ReviewRow], list[ReviewRow]]:
    holdout_start = TUNING_PER_RATING
    demo_start = holdout_start + EVALUATION_PER_RATING
    if any(len(by_rating[rating]) < demo_start for rating in RATINGS):
        raise ValueError(
            "Every rating must have enough records for tuning and evaluation"
        )

    tuning = [row for rating in RATINGS for row in by_rating[rating][:holdout_start]]
    evaluation = [
        row for rating in RATINGS for row in by_rating[rating][holdout_start:demo_start]
    ]
    remaining = {rating: by_rating[rating][demo_start:] for rating in RATINGS}
    total = sum(len(rows) for rows in remaining.values())
    if total < DEMO_COUNT:
        raise ValueError(f"At least {DEMO_COUNT} further records are required for demo")

    # Allocate the fixed total without floating-point ties, then top up by remainder.
    shares = {
        rating: divmod(len(remaining[rating]) * DEMO_COUNT, total) for rating in RATINGS
    }
    top_up_count = DEMO_COUNT - sum(count for count, _ in shares.values())
    top_up = sorted(RATINGS, key=lambda rating: (-shares[rating][1], rating))[
        :top_up_count
    ]
    demo = [
        row
        for rating in RATINGS
        for row in remaining[rating][: shares[rating][0] + (rating in top_up)]
    ]
    return tuning, evaluation, demo


def write_csv(path: Path, rows: list[ReviewRow]) -> None:
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=("id", "text", "rating", "date"),
            quoting=csv.QUOTE_ALL,
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, data: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def generate(source: Path, output: Path) -> None:
    candidates = read_candidates(source)
    tuning, evaluation, demo = sample_reviews(candidates)
    files = ("evaluation.csv", "demo.csv", "annotations.json", "manifest.json")
    for name in files:
        if (output / name).exists():
            raise FileExistsError(output / name)
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "evaluation.csv", tuning + evaluation)
    write_csv(output / "demo.csv", demo)
    write_json(
        output / "annotations.json",
        {
            "reviews": [
                {"review_id": row["id"], "split": split, "complaints": None}
                for split, rows in (("tuning", tuning), ("evaluation", evaluation))
                for row in rows
            ]
        },
    )
    write_json(
        output / "manifest.json",
        {
            "source": {
                "doi": SOURCE_DOI,
                "version": 1,
                "file": SOURCE_FILE,
                "sha256": SOURCE_SHA256,
                "license": "CC BY 4.0",
                "contributors": ["Üstün Özen", "Fatih Demir"],
            },
            "package_name": APP_PACKAGE,
            "scrape_lang": "en",
            "scrape_country": "us",
            "seed": SEED,
            "manual_exclusions": sorted(MANUAL_EXCLUSIONS),
            "eligible_by_rating": {
                rating: len(rows) for rating, rows in candidates.items()
            },
            "review_ids": {
                "tuning": [row["id"] for row in tuning],
                "evaluation": [row["id"] for row in evaluation],
                "demo": [row["id"] for row in demo],
            },
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help=f"Published {SOURCE_FILE} with matching SHA-256"
    )
    parser.add_argument(
        "output", type=Path, help="Directory for the sampled CSV and JSON files"
    )
    args = parser.parse_args()
    try:
        generate(args.source, args.output)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"prepare_reviews: {error}\n")
