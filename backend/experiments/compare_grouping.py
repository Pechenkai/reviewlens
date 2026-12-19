"""Compare grouping methods on a manually checked synthetic grouping benchmark.

Run from backend/ with `python -m experiments.compare_grouping --help`.
"""

import argparse
import hashlib
import json
import platform
from collections import Counter, defaultdict
from itertools import combinations
from math import comb
from pathlib import Path
from time import perf_counter, process_time
from typing import Literal

from pydantic import BaseModel

from reviewlens_ml.grouping import validate_partition
from reviewlens_ml.schemas import AnalysisSummary, Complaint, ExtractionResult, LLMUsage

from .compare_models import (
    SavedExperiment,
    load_frozen_extraction,
    load_reviews,
    write_atomically,
)
from .evaluate import (
    Annotations,
    Predictions,
    Split,
    load_json,
    pairs,
    score,
    scores,
    unique_by_id,
)

MODEL = "intfloat/multilingual-e5-small"
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
MODEL_FILES = {
    "model.onnx": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}
THRESHOLDS = (0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40)
BATCH_SIZE = 8
THRESHOLD_SELECTION = "highest tuning pairwise F1; ties use the smaller threshold"


class BenchmarkProvenance(BaseModel):
    source: Literal["synthetic", "LLM-assisted synthetic"]
    status: Literal["human_reviewed"]


class BenchmarkAnnotations(Annotations):
    provenance: BenchmarkProvenance


def freeze(
    path: Path, annotations: BenchmarkAnnotations, split: Split
) -> SavedExperiment:
    indexed = unique_by_id(annotations.reviews, "review_id", "benchmark review")
    selected = {key: row for key, row in indexed.items() if row.split == split}
    if not selected or any(row.complaints is None for row in selected.values()):
        raise ValueError(f"{split} must contain reviewed benchmark annotations.")
    reviews = load_reviews(path, len(selected), set(selected))
    extraction = []
    gold_groups = Counter()
    seen = set()
    for review in reviews:
        complaints = []
        for gold in selected[review.id].complaints or []:
            if gold.id in seen or gold.evidence not in review.text:
                raise ValueError(
                    f"Duplicate complaint ID or inexact evidence: {gold.id}."
                )
            seen.add(gold.id)
            gold_groups[gold.group_id] += 1
            complaints.append(
                Complaint(
                    id=gold.id,
                    review_id=review.id,
                    description=gold.description,
                    evidence=gold.evidence,
                )
            )
        extraction.append(ExtractionResult(review_id=review.id, complaints=complaints))
    if not pairs(gold_groups):
        raise ValueError(f"{split} needs at least one annotated positive pair.")
    return SavedExperiment(
        fingerprint=f"reviewed-synthetic-{split}",
        model="human-reviewed-synthetic",
        provider_route="local",
        requests=0,
        original_reviews=reviews,
        extraction=extraction,
        issues=[],
        summary=AnalysisSummary(
            total_reviews=len(reviews),
            negative_reviews=None,
            reviews_with_issues=sum(bool(row.complaints) for row in extraction),
            average_rating=None,
            total_issues=0,
            duration_seconds=0,
        ),
        usage=LLMUsage(),
    )


def complaints_from(artifact: SavedExperiment) -> list[Complaint]:
    return [complaint for row in artifact.extraction for complaint in row.complaints]


def load_encoder(model_dir: Path):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    for name, expected in MODEL_FILES.items():
        with (model_dir / name).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"{name} does not match the pinned {MODEL} revision.")
    tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    pad_id = tokenizer.token_to_id("<pad>")
    if pad_id is None:
        raise ValueError("The pinned tokenizer does not define its padding token.")
    tokenizer.enable_padding(pad_id=pad_id, pad_token="<pad>")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(model_dir / "model.onnx"),
        options,
        providers=["CPUExecutionProvider"],
    )
    return tokenizer, session


def embed(
    complaints: list[Complaint], tokenizer, session, *, include_evidence: bool = False
):
    import numpy as np

    vectors = []
    token_count = 0
    inputs = {item.name for item in session.get_inputs()}
    # Keep identifiers as metadata; the encoder sees the two textual fields.
    texts = [
        "query: "
        + complaint.description
        + ("\n" + complaint.evidence if include_evidence else "")
        for complaint in complaints
    ]
    for offset in range(0, len(complaints), BATCH_SIZE):
        batch = tokenizer.encode_batch(texts[offset : offset + BATCH_SIZE])
        mask = np.array([item.attention_mask for item in batch], dtype=np.int64)
        feed = {
            "input_ids": np.array([item.ids for item in batch], dtype=np.int64),
            "attention_mask": mask,
        }
        if "token_type_ids" in inputs:
            feed["token_type_ids"] = np.array(
                [item.type_ids for item in batch], dtype=np.int64
            )
        (hidden,) = session.run(["last_hidden_state"], feed)
        count = mask.sum(axis=1, keepdims=True)
        token_count += int(count.sum())
        pooled = np.where(mask[:, :, None], hidden, 0).sum(axis=1) / count.astype(
            hidden.dtype
        )
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        if not np.all(np.isfinite(norms) & (norms > 0)):
            raise ValueError("Encoder produced a non-finite or zero-length embedding.")
        vectors.extend(pooled / norms)
    return np.array(vectors), token_count


def partition(ids: list[str], tree, threshold: float) -> list[list[str]]:
    from scipy.cluster.hierarchy import fcluster

    groups = defaultdict(list)
    for complaint_id, label in zip(
        ids, fcluster(tree, threshold, criterion="distance"), strict=True
    ):
        groups[label].append(complaint_id)
    return list(groups.values())


def measure_groups(
    frozen: SavedExperiment,
    annotations: BenchmarkAnnotations,
    split: Split,
    groups: list[list[str]],
) -> dict:
    ordered_ids = [complaint.id for complaint in complaints_from(frozen)]
    ids = set(ordered_ids)
    validate_partition(groups, ids)
    predictions = Predictions.model_validate(
        {
            "extraction": frozen.extraction,
            "issues": [
                {"group": {"id": str(index), "complaint_ids": members}}
                for index, members in enumerate(groups, 1)
            ],
        },
        from_attributes=True,
    )
    grouping = score(annotations, predictions, {key: key for key in ids}, split)[
        "grouping"
    ]
    pairwise = grouping["pairwise_on_matched_complaints"]
    gold_by_id = {
        complaint.id: complaint.group_id
        for review in annotations.reviews
        if review.split == split
        for complaint in review.complaints or []
    }
    gold_sizes = Counter(gold_by_id.values())
    pred_by_id = {
        complaint_id: index
        for index, group in enumerate(groups)
        for complaint_id in group
    }
    false_merges, false_splits = [], []
    for left, right in combinations(ordered_ids, 2):
        same_gold = gold_by_id[left] == gold_by_id[right]
        same_pred = pred_by_id[left] == pred_by_id[right]
        if same_pred and not same_gold:
            false_merges.append([left, right])
        elif same_gold and not same_pred:
            false_splits.append([left, right])
    return {
        "complaint_count": len(ids),
        "complaint_id_coverage": len(pred_by_id) / len(ids) if ids else None,
        "group_count": len(groups),
        "predicted_groups": groups,
        "possible_pairs": comb(len(ids), 2),
        "gold_positive_pairs": pairwise["true_positives"] + pairwise["false_negatives"],
        "predicted_positive_pairs": pairwise["true_positives"]
        + pairwise["false_positives"],
        "pairwise": pairwise,
        "wrong_merge_pairs": grouping["wrong_merge_pairs"],
        "wrong_split_pairs": grouping["wrong_split_pairs"],
        "false_merge_pairs": false_merges,
        "false_split_pairs": false_splits,
        "gold_singletons": grouping["gold_singletons"],
        "gold_singleton_ids": [
            complaint_id
            for complaint_id in ordered_ids
            if gold_sizes[gold_by_id[complaint_id]] == 1
        ],
        "retained_gold_singletons": grouping["retained_gold_singletons"],
        "retained_gold_singleton_ids": grouping["retained_gold_singleton_ids"],
        "singleton_recall": grouping["singleton_recall"],
    }


def compare_saved_llm(
    frozen: SavedExperiment,
    frozen_sha256: str,
    annotations: BenchmarkAnnotations,
    a1: SavedExperiment,
    a2: SavedExperiment,
    *,
    full_grouping_records: bool = False,
) -> dict:
    configurations = []
    results = {}
    for variant, run in (("a1", a1), ("a2", a2)):
        if (
            run.original_reviews != frozen.original_reviews
            or run.extraction != frozen.extraction
            or run.frozen_extraction_sha256 != frozen_sha256
            or run.configuration is None
        ):
            raise ValueError(
                "A1 and A2 must use the exact same frozen evaluation complaints."
            )
        if run.full_grouping_records != full_grouping_records:
            raise ValueError(
                "A1/A2 artifacts must match the requested full-records grouping mode."
            )
        pipeline = dict(run.configuration["pipeline"])
        if pipeline.pop("variant", None) != variant:
            raise ValueError(f"Expected a saved {variant} run.")
        configurations.append((run.configuration["llm"], pipeline))
        stage = "grouping" if variant == "a1" else "grouping_summarization"
        durations = run.stage_seconds or {}
        result = measure_groups(
            frozen,
            annotations,
            "evaluation",
            [issue.group.complaint_ids for issue in run.issues],
        )
        result.update(
            seconds_after_extraction=run.summary.duration_seconds,
            stage_seconds=durations.get(stage),
            stage=stage,
            grouping_seconds=durations.get("grouping"),
            summarization_seconds=durations.get("summarization"),
            grouping_summarization_seconds=durations.get("grouping_summarization"),
            local_cpu_seconds=run.local_cpu_seconds,
            llm_requests=run.requests,
            llm_input_tokens=run.usage.input_tokens if run.usage.reported else None,
            llm_output_tokens=run.usage.output_tokens if run.usage.reported else None,
            llm_reasoning_tokens=run.usage.reasoning_tokens,
        )
        results[variant] = result
    if configurations[0] != configurations[1]:
        raise ValueError("A1 and A2 must share the same profile and prompt version.")
    return results


def validate_splits(tuning: SavedExperiment, evaluation: SavedExperiment) -> None:
    def normalized(text: str) -> str:
        return " ".join(text.casefold().split())

    def identities(items: SavedExperiment) -> tuple[set[str], ...]:
        reviews = items.original_reviews or []
        complaints = complaints_from(items)
        return (
            {r.id for r in reviews},
            {normalized(r.text) for r in reviews},
            {c.id for c in complaints},
            {normalized(c.description) for c in complaints},
        )

    if any(
        left & right
        for left, right in zip(identities(tuning), identities(evaluation), strict=True)
    ):
        raise ValueError(
            "Tuning and evaluation must not reuse IDs or texts of reviews and complaints."
        )


def choose_threshold(tuning_scores: dict[float, dict]) -> float:
    return max(
        tuning_scores,
        key=lambda threshold: (tuning_scores[threshold]["pairwise"]["f1"], -threshold),
    )


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def score_thresholds(
    tuning: SavedExperiment,
    annotations: BenchmarkAnnotations,
    tokenizer,
    session,
    *,
    full_grouping_records: bool,
) -> tuple[dict[float, dict], int]:
    from scipy.cluster.hierarchy import linkage

    complaints = complaints_from(tuning)
    vectors, token_count = embed(
        complaints, tokenizer, session, include_evidence=full_grouping_records
    )
    tree = linkage(vectors, method="average", metric="cosine")
    ids = [item.id for item in complaints]
    return {
        threshold: measure_groups(
            tuning, annotations, "tuning", partition(ids, tree, threshold)
        )
        for threshold in THRESHOLDS
    }, token_count


def read_threshold_lock(
    path: Path,
    tuning_csv: Path,
    tuning_labels: Path,
    *,
    full_grouping_records: bool,
) -> tuple[float, dict[float, dict]]:
    lock = load_json(path)
    metadata = {
        "split": "tuning",
        "csv_sha256": file_sha256(tuning_csv),
        "annotations_sha256": file_sha256(tuning_labels),
        "model": MODEL,
        "model_revision": REVISION,
        "threshold_selection": THRESHOLD_SELECTION,
    }
    if not isinstance(lock, dict):
        raise TypeError("The threshold lock must be a JSON object.")
    for key, value in metadata.items():
        if lock.get(key) != value:
            raise ValueError(f"Threshold lock has a mismatched {key}.")
    if lock.get("full_grouping_records") is not full_grouping_records:
        raise ValueError("Threshold lock does not match the grouping input mode.")
    entries = lock.get("tuning_thresholds")
    if not isinstance(entries, dict) or set(entries) != {str(t) for t in THRESHOLDS}:
        raise ValueError("Threshold lock does not match the tuning threshold grid.")
    tuning_scores = {threshold: entries[str(threshold)] for threshold in THRESHOLDS}
    for entry in tuning_scores.values():
        metrics = entry.get("pairwise") if isinstance(entry, dict) else None
        if not isinstance(metrics, dict):
            raise TypeError("Threshold lock is missing pairwise tuning metrics.")
        tp, fp, fn = (
            metrics.get(key)
            for key in ("true_positives", "false_positives", "false_negatives")
        )
        if (
            any(type(value) is not int or value < 0 for value in (tp, fp, fn))
            or tp + fn == 0
            or metrics != scores(tp, fp, fn)
        ):
            raise ValueError("Threshold lock has inconsistent pairwise tuning metrics.")
    threshold = choose_threshold(tuning_scores)
    if lock.get("selected_threshold") != threshold:
        raise ValueError("Threshold lock does not follow the tuning selection rule.")
    return threshold, tuning_scores


def tune(
    path: Path,
    labels_path: Path,
    annotations: BenchmarkAnnotations,
    model_dir: Path,
    *,
    full_grouping_records: bool,
) -> dict:
    tuning = freeze(path, annotations, "tuning")
    load_started = perf_counter()
    tokenizer, session = load_encoder(model_dir)
    load_wall_seconds = perf_counter() - load_started
    started = perf_counter()
    cpu_started = process_time()
    tuning_scores, token_count = score_thresholds(
        tuning,
        annotations,
        tokenizer,
        session,
        full_grouping_records=full_grouping_records,
    )
    return {
        "source": "human-reviewed LLM-assisted synthetic annotation"
        if annotations.provenance.source == "LLM-assisted synthetic"
        else "human-reviewed synthetic annotation",
        "split": "tuning",
        "csv_sha256": file_sha256(path),
        "annotations_sha256": file_sha256(labels_path),
        "model": MODEL,
        "model_revision": REVISION,
        "full_grouping_records": full_grouping_records,
        "threshold_selection": THRESHOLD_SELECTION,
        "selected_threshold": choose_threshold(tuning_scores),
        "model_load_seconds": load_wall_seconds,
        "tuning_wall_seconds": perf_counter() - started,
        "tuning_cpu_seconds": process_time() - cpu_started,
        "embedding_tokens": token_count,
        "tuning_thresholds": tuning_scores,
    }


def benchmark(
    path: Path,
    annotations: BenchmarkAnnotations,
    a1: SavedExperiment,
    a2: SavedExperiment,
    evaluation_frozen_path: Path,
    model_dir: Path,
    *,
    tuning_path: Path | None = None,
    tuning_annotations: BenchmarkAnnotations | None = None,
    tuning_annotations_path: Path | None = None,
    threshold_lock: Path | None = None,
    full_grouping_records: bool = False,
) -> dict:
    from scipy.cluster.hierarchy import linkage

    if (tuning_path is None) != (tuning_annotations is None):
        raise ValueError("Provide both a separate tuning CSV and its annotations.")
    if tuning_path is None:
        tuning_path, tuning_annotations = path, annotations
    tuning = freeze(tuning_path, tuning_annotations, "tuning")
    locked_tuning = None
    if threshold_lock is not None:
        if tuning_annotations_path is None or (
            BenchmarkAnnotations.model_validate(load_json(tuning_annotations_path))
            != tuning_annotations
        ):
            raise ValueError(
                "Threshold lock requires the exact tuning annotation file."
            )
        locked_tuning = read_threshold_lock(
            threshold_lock,
            tuning_path,
            tuning_annotations_path,
            full_grouping_records=full_grouping_records,
        )
    evaluation = freeze(path, annotations, "evaluation")
    validate_splits(tuning, evaluation)
    frozen_extraction, digest, _, _ = load_frozen_extraction(
        evaluation_frozen_path, evaluation.original_reviews
    )
    if frozen_extraction != evaluation.extraction:
        raise ValueError(
            "The evaluation artifact no longer matches the reviewed benchmark."
        )
    load_started = perf_counter()
    tokenizer, session = load_encoder(model_dir)
    load_wall_seconds = perf_counter() - load_started
    if locked_tuning is None:
        tuning_scores, _ = score_thresholds(
            tuning,
            tuning_annotations,
            tokenizer,
            session,
            full_grouping_records=full_grouping_records,
        )
        threshold = choose_threshold(tuning_scores)
    else:
        threshold, tuning_scores = locked_tuning
    llm = compare_saved_llm(
        evaluation,
        digest,
        annotations,
        a1,
        a2,
        full_grouping_records=full_grouping_records,
    )
    started = perf_counter()
    cpu_started = process_time()
    evaluation_complaints = complaints_from(evaluation)
    vectors, token_count = embed(
        evaluation_complaints,
        tokenizer,
        session,
        include_evidence=full_grouping_records,
    )
    tree = linkage(vectors, method="average", metric="cosine")
    groups = partition([item.id for item in evaluation_complaints], tree, threshold)
    seconds_after_extraction = perf_counter() - started
    cpu_seconds = process_time() - cpu_started
    embedding_quality = measure_groups(evaluation, annotations, "evaluation", groups)
    embedding_quality.update(
        seconds_after_extraction=seconds_after_extraction,
        grouping_seconds=seconds_after_extraction,
        cold_seconds_after_extraction_estimate=load_wall_seconds
        + seconds_after_extraction,
        cpu_seconds=cpu_seconds,
        local_cpu_seconds=cpu_seconds,
        embedding_tokens=token_count,
        llm_requests=0,
        llm_input_tokens=0,
        llm_output_tokens=0,
        llm_reasoning_tokens=0,
    )
    return {
        "source": "synthetic",
        "full_grouping_records": full_grouping_records,
        "model": MODEL,
        "revision": REVISION,
        "frozen_evaluation_sha256": digest,
        "device": "CPU",
        "machine": platform.machine(),
        "max_encoder_threads": 1,
        "model_load_seconds": load_wall_seconds,
        "model_files_bytes": sum(
            (model_dir / name).stat().st_size for name in MODEL_FILES
        ),
        "selected_threshold": threshold,
        "threshold_lock_sha256": file_sha256(threshold_lock)
        if threshold_lock
        else None,
        "tuning_thresholds": tuning_scores,
        "evaluation": {**llm, "embeddings": embedding_quality},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze_parser = commands.add_parser(
        "freeze", help="Export synthetic complaints without group labels."
    )
    compare_parser = commands.add_parser(
        "compare", help="Tune locally, then compare on the disjoint split."
    )
    tune_parser = commands.add_parser(
        "tune", help="Export threshold-lock JSON from reviewed tuning data only."
    )
    for command in (freeze_parser, compare_parser, tune_parser):
        command.add_argument(
            "--input", type=Path, required=True, help="Reviewed synthetic CSV."
        )
        command.add_argument("--annotations", type=Path, required=True)
    freeze_parser.add_argument(
        "--split", choices=("tuning", "evaluation"), required=True
    )
    freeze_parser.add_argument("--output", type=Path, required=True)
    for name in ("evaluation-frozen", "model-dir", "a1", "a2"):
        compare_parser.add_argument(f"--{name}", type=Path, required=True)
    compare_parser.add_argument("--tuning-input", type=Path)
    compare_parser.add_argument("--tuning-annotations", type=Path)
    compare_parser.add_argument("--threshold-lock", type=Path)
    tune_parser.add_argument("--model-dir", type=Path, required=True)
    tune_parser.add_argument(
        "--full-grouping-records",
        action="store_true",
        help="Encode description and evidence.",
    )
    compare_parser.add_argument(
        "--full-grouping-records",
        action="store_true",
        help="Require full-records LLM runs and encode both description and evidence.",
    )
    args = parser.parse_args()
    try:
        labels = BenchmarkAnnotations.model_validate(load_json(args.annotations))
        if args.command == "freeze":
            frozen = freeze(args.input, labels, args.split)
            write_atomically(args.output, frozen)
        elif args.command == "tune":
            report = tune(
                args.input,
                args.annotations,
                labels,
                args.model_dir,
                full_grouping_records=args.full_grouping_records,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            report = benchmark(
                args.input,
                labels,
                SavedExperiment.model_validate_json(args.a1.read_bytes()),
                SavedExperiment.model_validate_json(args.a2.read_bytes()),
                args.evaluation_frozen,
                args.model_dir,
                tuning_path=args.tuning_input,
                tuning_annotations=(
                    BenchmarkAnnotations.model_validate(
                        load_json(args.tuning_annotations)
                    )
                    if args.tuning_annotations is not None
                    else None
                ),
                tuning_annotations_path=args.tuning_annotations or args.annotations,
                threshold_lock=args.threshold_lock,
                full_grouping_records=args.full_grouping_records,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except ModuleNotFoundError as error:
        parser.exit(2, f"{error}. Install the grouping-experiment dependency group.\n")
    except (ValueError, TypeError, KeyError, OSError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
