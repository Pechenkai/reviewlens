"""Compare product reports on one agreed, separately annotated review batch.

Run from backend/ with python -m experiments.product_evaluation --help.
Freeze a gold JSON before either run. Use the SHA-256 of the agreed id,text CSV
as reviews_sha256, an ISO 8601 timestamp with timezone as frozen_at, and an
issues array with id, description, and a human-assigned boolean important.

For each method, capture started_at and gold_sha256 from that frozen file.
Measure processing_seconds from receiving the input to the first ready report.
Measure manual_review_seconds separately until a decision-ready report. For a
fully manual method, set processing_seconds to zero and include all work in
manual_review_seconds. The two phases must not overlap.

List IDs from the original output as predicted_issue_ids, before manual fixes.
Review each output against the same gold and record a one-to-one JSON matches
object from report issue ID to gold issue ID. Count unsupported and redundant
issues as false. Credit a report entry only when it identifies a distinct gold
problem clearly enough for a product manager to act.
"""

import argparse
import csv
import json
from hashlib import file_digest
from math import isfinite
from pathlib import Path
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from .evaluate import NonBlank, load_json, load_review_texts, unique_by_id

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Seconds = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class GoldIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonBlank
    description: NonBlank
    important: StrictBool


class GoldBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviews_sha256: Digest
    frozen_at: AwareDatetime
    issues: list[GoldIssue]


class ProductRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: NonBlank
    started_at: AwareDatetime
    gold_sha256: Digest
    processing_seconds: Seconds
    manual_review_seconds: Seconds
    predicted_issue_ids: list[NonBlank]
    matches: dict[NonBlank, NonBlank]


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def score(gold: GoldBatch, gold_sha256: str, run: ProductRun) -> dict:
    if run.gold_sha256 != gold_sha256 or run.started_at <= gold.frozen_at:
        raise ValueError(
            f"{run.method}: run must reference gold frozen before it began."
        )

    gold_issues = unique_by_id(gold.issues, "id", "gold issue")
    predicted_ids = set(run.predicted_issue_ids)
    if len(predicted_ids) != len(run.predicted_issue_ids):
        raise ValueError(f"{run.method}: duplicate report issue ID.")
    matched_ids = set(run.matches.values())
    if len(matched_ids) != len(run.matches):
        raise ValueError(f"{run.method}: matches must be one-to-one.")
    if run.matches.keys() - predicted_ids or matched_ids - gold_issues.keys():
        raise ValueError(f"{run.method}: matches reference unknown report or gold IDs.")

    important_ids = {issue.id for issue in gold.issues if issue.important}
    found = important_ids & matched_ids
    missed = important_ids - matched_ids
    false_ids = predicted_ids - run.matches.keys()
    total = run.processing_seconds + run.manual_review_seconds
    if not isfinite(total):
        raise ValueError(f"{run.method}: total time must be finite.")
    return {
        "method": run.method,
        "processing_seconds": run.processing_seconds,
        "manual_review_seconds": run.manual_review_seconds,
        "total_seconds": total,
        "important_gold_issue_count": len(important_ids),
        "found_important_issue_count": len(found),
        "missed_important_issue_count": len(missed),
        "false_issue_count": len(false_ids),
        "important_issue_recall": len(found) / len(important_ids)
        if important_ids
        else None,
        "found_important_issue_ids": sorted(found),
        "missed_important_issue_ids": sorted(missed),
        "false_issue_ids": sorted(false_ids),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--reviews-csv", type=Path, required=True, help="Agreed CSV.")
    parser.add_argument("--gold", type=Path, required=True, help="Frozen gold JSON.")
    parser.add_argument("--run", type=Path, required=True, help="Scored method JSON.")
    parser.add_argument(
        "--baseline", type=Path, help="Optional comparator method JSON."
    )
    args = parser.parse_args()
    try:
        gold = GoldBatch.model_validate(load_json(args.gold))
        gold_digest = sha256(args.gold)
        if sha256(args.reviews_csv) != gold.reviews_sha256:
            raise ValueError("Provided review CSV does not match the frozen gold.")
        reviews = load_review_texts(args.reviews_csv)
        if not reviews:
            raise ValueError("The review CSV is empty.")
        candidate = score(
            gold, gold_digest, ProductRun.model_validate(load_json(args.run))
        )
        result = {
            "review_count": len(reviews),
            "reviews_sha256": gold.reviews_sha256,
            "gold_sha256": gold_digest,
            "run": candidate,
        }
        if args.baseline:
            baseline = score(
                gold, gold_digest, ProductRun.model_validate(load_json(args.baseline))
            )
            total = baseline["total_seconds"]
            saved = total - candidate["total_seconds"]
            fraction = saved / total if total else None
            result.update(
                baseline=baseline,
                seconds_saved_vs_baseline=saved,
                fraction_saved_vs_baseline=fraction
                if fraction is not None and isfinite(fraction)
                else None,
            )
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(2, f"Product evaluation failed: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
