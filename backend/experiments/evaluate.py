"""Score a fixed split against human annotations and one-to-one semantic matches.

Run from backend/ with `python -m experiments.evaluate --help`. The annotations
are the dataset template with complaints filled in by a human. Save
PipelineResult.model_dump(mode="json") as the predictions JSON. Review the
original texts and map each semantically matched predicted complaint ID to one
gold complaint ID in a separate JSON object, for example {"pred_01": "gold_01"}.
Omit unmatched IDs. Provide the original CSV to measure exact evidence. An
optional separate JSON object maps each predicted group ID to its manually
verified count of unsupported details. Run the pipeline separately on tuning
and evaluation inputs and keep the scoring inputs with the experiment report.
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt, StringConstraints, TypeAdapter

Split = Literal["tuning", "evaluation"]
NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]


class Complaint(BaseModel):
    id: NonBlank
    description: NonBlank
    evidence: NonBlank


class GoldComplaint(Complaint):
    group_id: NonBlank


class PredictionComplaint(Complaint):
    review_id: NonBlank
    evidence: str


class AnnotatedReview(BaseModel):
    review_id: NonBlank
    split: Split
    complaints: list[GoldComplaint] | None


class AnnotationProvenance(BaseModel):
    source: Literal["LLM-assisted"]
    status: Literal["pending_human_review", "human_reviewed"]


class Annotations(BaseModel):
    reviews: list[AnnotatedReview]
    provenance: AnnotationProvenance | None = None

    def require_reviewed(self) -> None:
        if self.provenance and self.provenance.status == "pending_human_review":
            raise ValueError("LLM-assisted annotations are pending human review.")


class PredictedReview(BaseModel):
    review_id: NonBlank
    complaints: list[PredictionComplaint]


class PredictedGroup(BaseModel):
    id: NonBlank
    complaint_ids: Annotated[list[NonBlank], Field(min_length=1)]


class IssueResult(BaseModel):
    group: PredictedGroup


class Predictions(BaseModel):
    extraction: list[PredictedReview]
    issues: list[IssueResult]


def scores(tp: int, fp: int, fn: int) -> dict:
    return {
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
    }


def pairs(counts: Counter) -> int:
    return sum(count * (count - 1) // 2 for count in counts.values())


def unique_by_id(rows: list, attr: str, kind: str) -> dict:
    indexed = {getattr(row, attr): row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f"Duplicate {kind} ID.")
    return indexed


def score(
    annotations: Annotations,
    predictions: Predictions,
    matches: dict[str, str],
    split: Split,
    texts: dict[str, str] | None = None,
    unsupported: dict[str, int] | None = None,
) -> dict:
    annotations.require_reviewed()
    annotated_reviews = unique_by_id(
        annotations.reviews, "review_id", "annotated review"
    )
    predicted_reviews = unique_by_id(
        predictions.extraction, "review_id", "predicted review"
    )

    selected = {
        review_id for review_id, row in annotated_reviews.items() if row.split == split
    }
    if not selected:
        raise ValueError(f"No reviews in split {split}.")
    for review_id in sorted(selected):
        if annotated_reviews[review_id].complaints is None:
            raise ValueError(f"Unreviewed annotation: {review_id}.")
        if review_id not in predicted_reviews:
            raise ValueError(f"Missing extraction result: {review_id}.")
        if texts is not None and review_id not in texts:
            raise ValueError(f"Missing original review: {review_id}.")

    gold = {}
    predicted = {}
    for review_id, row in annotated_reviews.items():
        for complaint in row.complaints or []:
            if complaint.id in gold:
                raise ValueError(f"Duplicate gold complaint ID: {complaint.id}.")
            gold[complaint.id] = (review_id, complaint)
    for review_id, row in predicted_reviews.items():
        for complaint in row.complaints:
            if complaint.id in predicted:
                raise ValueError(f"Duplicate predicted complaint ID: {complaint.id}.")
            if complaint.review_id != review_id:
                raise ValueError(
                    f"Wrong review ID for predicted complaint: {complaint.id}."
                )
            predicted[complaint.id] = (review_id, complaint)

    if texts is not None:
        for review_id, complaint in gold.values():
            if review_id in selected and complaint.evidence not in texts[review_id]:
                raise ValueError(
                    f"Gold evidence absent from original review: {complaint.id}."
                )

    groups = unique_by_id([issue.group for issue in predictions.issues], "id", "group")
    predicted_groups = {}
    for group in groups.values():
        for complaint_id in group.complaint_ids:
            if complaint_id not in predicted or complaint_id in predicted_groups:
                raise ValueError(
                    f"Unknown or repeated complaint in groups: {complaint_id}."
                )
            predicted_groups[complaint_id] = group.id
    if missing := sorted(predicted.keys() - predicted_groups.keys()):
        raise ValueError(f"Complaints missing from groups: {', '.join(missing)}.")

    if len(set(matches.values())) != len(matches):
        raise ValueError("Semantic matches must be one-to-one.")
    for pred_id, gold_id in sorted(matches.items()):
        if pred_id not in predicted or gold_id not in gold:
            raise ValueError(
                f"Semantic match references an unknown ID: {pred_id} -> {gold_id}."
            )
        if predicted[pred_id][0] != gold[gold_id][0]:
            raise ValueError(f"Semantic match crosses reviews: {pred_id} -> {gold_id}.")

    selected_gold = {
        key for key, (review_id, _) in gold.items() if review_id in selected
    }
    selected_predicted = {
        key for key, (review_id, _) in predicted.items() if review_id in selected
    }
    selected_matches = {
        key: value for key, value in matches.items() if key in selected_predicted
    }
    evidence = None
    if texts is not None:
        invalid = []
        for key in sorted(selected_predicted):
            review_id, complaint = predicted[key]
            if (
                not complaint.evidence.strip()
                or complaint.evidence not in texts[review_id]
            ):
                invalid.append(key)
        if set(invalid) & selected_matches.keys():
            raise ValueError(
                "A prediction with inexact evidence cannot match a gold complaint."
            )
        total = len(selected_predicted)
        valid = total - len(invalid)
        evidence = {
            "prediction_count": total,
            "exact_substring_count": valid,
            "exact_substring_rate": valid / total if total else None,
            "invalid_predicted_ids": invalid,
        }

    summaries = None
    if unsupported is not None:
        selected_groups = {predicted_groups[key] for key in selected_predicted}
        if set(unsupported) != selected_groups or any(
            type(count) is not int or count < 0 for count in unsupported.values()
        ):
            raise ValueError(
                "Provide a reviewed, non-negative count for each selected group."
            )
        summaries = {
            "reviewed_group_count": len(unsupported),
            "unsupported_detail_count": sum(unsupported.values()),
        }

    missed = sorted(selected_gold.difference(selected_matches.values()))
    spurious = sorted(selected_predicted - selected_matches.keys())

    # Restrict pairwise scoring to the human-matched set to isolate grouping quality.
    intersections = Counter(
        (gold[gold_id][1].group_id, predicted_groups[pred_id])
        for pred_id, gold_id in selected_matches.items()
    )
    matched_gold_groups = Counter(
        gold[gold_id][1].group_id for gold_id in selected_matches.values()
    )
    matched_predicted_groups = Counter(
        predicted_groups[pred_id] for pred_id in selected_matches
    )
    true_pairs = pairs(intersections)
    predicted_pairs = pairs(matched_predicted_groups)
    gold_pairs = pairs(matched_gold_groups)
    wrong_merges = predicted_pairs - true_pairs
    wrong_splits = gold_pairs - true_pairs

    # Use all complaints in the split here: an unmatched attachment breaks a singleton.
    gold_group_sizes = Counter(gold[key][1].group_id for key in selected_gold)
    predicted_group_sizes = Counter(predicted_groups[key] for key in selected_predicted)
    gold_singletons = {
        key for key in selected_gold if gold_group_sizes[gold[key][1].group_id] == 1
    }
    retained = sorted(
        gold_id
        for pred_id, gold_id in selected_matches.items()
        if gold_id in gold_singletons
        and predicted_group_sizes[predicted_groups[pred_id]] == 1
    )

    return {
        "split": split,
        "review_count": len(selected),
        "evidence_checked_against_csv": texts is not None,
        "evidence": evidence,
        "summaries": summaries,
        "extraction": {
            **scores(len(selected_matches), len(spurious), len(missed)),
            "missed_gold_ids": missed,
            "spurious_predicted_ids": spurious,
        },
        "grouping": {
            "pairwise_on_matched_complaints": scores(
                true_pairs, wrong_merges, wrong_splits
            ),
            "matched_complaint_count": len(selected_matches),
            "gold_positive_pairs": gold_pairs,
            "predicted_positive_pairs": predicted_pairs,
            "wrong_merge_pairs": wrong_merges,
            "wrong_split_pairs": wrong_splits,
            "gold_singletons": len(gold_singletons),
            "retained_gold_singletons": len(retained),
            "retained_gold_singleton_ids": retained,
            "singleton_recall": len(retained) / len(gold_singletons)
            if gold_singletons
            else None,
        },
    }


def load_json(path: Path):
    def as_object(entries: list[tuple]) -> dict:
        value = dict(entries)
        if len(entries) != len(value):
            raise ValueError(f"Duplicate JSON object key in {path}.")
        return value

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=as_object)


def load_review_texts(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file, strict=True)
        if not {"id", "text"}.issubset(reader.fieldnames or ()):
            raise ValueError("Review CSV must contain id and text columns.")
        texts = {}
        for row in reader:
            if not row["id"] or row["text"] is None or row["id"] in texts:
                raise ValueError(
                    f"Missing or duplicate review data at CSV line {reader.line_num}."
                )
            texts[row["id"]] = row["text"]
        return texts


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compute extraction and grouping metrics from human semantic matches.",
        epilog="Supply a JSON object mapping predicted IDs to gold IDs. Omit unmatched complaints.",
    )
    parser.add_argument(
        "--annotations", type=Path, required=True, help="Reviewed annotations JSON."
    )
    parser.add_argument(
        "--predictions", type=Path, required=True, help="PipelineResult JSON."
    )
    parser.add_argument(
        "--matches", type=Path, required=True, help="Manual semantic matches JSON."
    )
    parser.add_argument("--split", choices=("tuning", "evaluation"), required=True)
    parser.add_argument(
        "--reviews-csv", type=Path, help="Original id,text CSV for evidence checks."
    )
    parser.add_argument(
        "--unsupported",
        type=Path,
        help="Manual JSON counts per predicted group, including explicit zeros.",
    )
    args = parser.parse_args()
    try:
        result = score(
            Annotations.model_validate(load_json(args.annotations)),
            Predictions.model_validate(load_json(args.predictions)),
            TypeAdapter(dict[NonBlank, NonBlank]).validate_python(
                load_json(args.matches)
            ),
            args.split,
            load_review_texts(args.reviews_csv) if args.reviews_csv else None,
            TypeAdapter(dict[NonBlank, StrictInt]).validate_python(
                load_json(args.unsupported)
            )
            if args.unsupported
            else None,
        )
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(2, f"Evaluation failed: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
