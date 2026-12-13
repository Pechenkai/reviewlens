"""Freeze one stratified public-review fixture for all product comparison arms."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "backend/experiments/data"
TARGETS = {"1": 12, "2": 4, "3": 6, "4": 8, "5": 30}
SEED = "reviewlens-product-validation-v1:"
APP = "ai.perplexity.app.android"


def read_rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def order(row):
    return hashlib.sha256((SEED + row["id"]).encode()).digest()


def make_input():
    source = (SOURCE / "demo.csv").read_bytes()
    evaluation = (SOURCE / "evaluation.csv").read_bytes()
    excluded = {item["id"] for item in read_rows(evaluation)}
    candidates = [row for row in read_rows(source) if row["id"] not in excluded]
    if len({row["id"] for row in candidates}) != len(candidates):
        raise ValueError("Duplicate review IDs in the source.")
    rows = []
    for rating, count in TARGETS.items():
        bucket = [row for row in candidates if row["rating"] == rating]
        if len(bucket) < count:
            raise ValueError(f"Not enough reviews for rating {rating}: {len(bucket)}")
        rows.extend(sorted(bucket, key=order)[:count])
    rows.sort(key=order)

    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output, fieldnames=["id", "text", "rating", "date"], lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    frozen = output.getvalue().encode()
    manifest = {
        "dataset": "reviewlens-product-validation-v1",
        "app": APP,
        "source": "Mendeley Data, DOI 10.17632/dnkdxxdpzk.1, CC BY 4.0",
        "source_csv_sha256": hashlib.sha256(source).hexdigest(),
        "excluded_evaluation_csv_sha256": hashlib.sha256(evaluation).hexdigest(),
        "csv_sha256": hashlib.sha256(frozen).hexdigest(),
        "review_count": len(rows),
        "ratings": dict(sorted(Counter(row["rating"] for row in rows).items())),
        "review_ids": [row["id"] for row in rows],
    }
    return frozen, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="Local output directory outside the repository."
    )
    dest = parser.parse_args().output
    dest.mkdir(parents=True, exist_ok=True)
    frozen, manifest = make_input()
    files = {
        "reviews.csv": frozen,
        "manifest.json": (
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        ).encode(),
    }
    for name, data in files.items():
        path = dest / name
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"Existing frozen file differs: {path}")
    for name, data in files.items():
        (dest / name).write_bytes(data)
    print(f"{manifest['review_count']} reviews · SHA-256 {manifest['csv_sha256']}")


if __name__ == "__main__":
    main()
