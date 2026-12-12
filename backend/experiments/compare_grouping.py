"""Compare grouping methods on a manually checked synthetic grouping benchmark.

Run from backend/ with `python -m experiments.compare_grouping --help`.
"""

import argparse
import hashlib
import json
import platform
from collections import Counter, defaultdict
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


class BenchmarkProvenance(BaseModel):
    source: Literal["synthetic"]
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


def embed(complaints: list[Complaint], tokenizer, session):
    import numpy as np

    vectors = []
    token_count = 0
    inputs = {item.name for item in session.get_inputs()}
    for offset in range(0, len(complaints), BATCH_SIZE):
        batch = tokenizer.encode_batch(
            [
                "query: " + complaint.description
                for complaint in complaints[offset : offset + BATCH_SIZE]
            ]
        )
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
    ids = {complaint.id for complaint in complaints_from(frozen)}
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
    return {
        "complaint_count": len(ids),
        "group_count": len(groups),
        "gold_positive_pairs": pairwise["true_positives"] + pairwise["false_negatives"],
        "predicted_positive_pairs": pairwise["true_positives"]
        + pairwise["false_positives"],
        "pairwise": pairwise,
        "wrong_merge_pairs": grouping["wrong_merge_pairs"],
        "wrong_split_pairs": grouping["wrong_split_pairs"],
        "gold_singletons": grouping["gold_singletons"],
        "retained_gold_singletons": grouping["retained_gold_singletons"],
        "singleton_recall": grouping["singleton_recall"],
    }


def compare_saved_llm(
    frozen: SavedExperiment,
    frozen_sha256: str,
    annotations: BenchmarkAnnotations,
    a1: SavedExperiment,
    a2: SavedExperiment,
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
        pipeline = dict(run.configuration["pipeline"])
        if pipeline.pop("variant", None) != variant:
            raise ValueError(f"Expected a saved {variant} run.")
        configurations.append((run.configuration["llm"], pipeline))
        stage = "grouping" if variant == "a1" else "grouping_summarization"
        result = measure_groups(
            frozen,
            annotations,
            "evaluation",
            [issue.group.complaint_ids for issue in run.issues],
        )
        result.update(
            seconds_after_extraction=run.summary.duration_seconds,
            stage_seconds=(run.stage_seconds or {}).get(stage),
            stage=stage,
            llm_requests=run.requests,
            llm_input_tokens=run.usage.input_tokens if run.usage.reported else None,
            llm_output_tokens=run.usage.output_tokens if run.usage.reported else None,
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


def benchmark(
    path: Path,
    annotations: BenchmarkAnnotations,
    a1: SavedExperiment,
    a2: SavedExperiment,
    evaluation_frozen_path: Path,
    model_dir: Path,
) -> dict:
    from scipy.cluster.hierarchy import linkage

    tuning, evaluation = (
        freeze(path, annotations, split) for split in ("tuning", "evaluation")
    )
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
    tuning_complaints = complaints_from(tuning)
    tuning_vectors, _ = embed(tuning_complaints, tokenizer, session)
    tuning_tree = linkage(tuning_vectors, method="average", metric="cosine")
    tuning_ids = [item.id for item in tuning_complaints]
    tuning_scores = {
        threshold: measure_groups(
            tuning, annotations, "tuning", partition(tuning_ids, tuning_tree, threshold)
        )
        for threshold in THRESHOLDS
    }
    threshold = choose_threshold(tuning_scores)
    llm = compare_saved_llm(evaluation, digest, annotations, a1, a2)

    started = perf_counter()
    cpu_started = process_time()
    evaluation_complaints = complaints_from(evaluation)
    vectors, token_count = embed(evaluation_complaints, tokenizer, session)
    tree = linkage(vectors, method="average", metric="cosine")
    groups = partition([item.id for item in evaluation_complaints], tree, threshold)
    seconds_after_extraction = perf_counter() - started
    cpu_seconds = process_time() - cpu_started
    embedding_quality = measure_groups(evaluation, annotations, "evaluation", groups)
    embedding_quality.update(
        seconds_after_extraction=seconds_after_extraction,
        cpu_seconds=cpu_seconds,
        embedding_tokens=token_count,
        llm_requests=0,
        llm_input_tokens=0,
        llm_output_tokens=0,
    )
    return {
        "source": "synthetic",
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
    for command in (freeze_parser, compare_parser):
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
    args = parser.parse_args()
    try:
        labels = BenchmarkAnnotations.model_validate(load_json(args.annotations))
        if args.command == "freeze":
            frozen = freeze(args.input, labels, args.split)
            write_atomically(args.output, frozen)
        else:
            report = benchmark(
                args.input,
                labels,
                SavedExperiment.model_validate_json(args.a1.read_bytes()),
                SavedExperiment.model_validate_json(args.a2.read_bytes()),
                args.evaluation_frozen,
                args.model_dir,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except ModuleNotFoundError as error:
        parser.exit(2, f"{error}. Install the grouping-experiment dependency group.\n")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
