"""Run the real ReviewLens HTTP API and pipeline with deterministic synthetic evidence."""

import argparse
import csv
import json
from pathlib import Path

import uvicorn
from app.main import create_app
from reviewlens_ml import PipelineConfig, ReviewInput, analyze
from reviewlens_ml.llm.client import LLMCompletion

FIXTURES = Path(__file__).parent
ANNOTATIONS = json.loads((FIXTURES / "annotations.json").read_text(encoding="utf-8"))
with (FIXTURES / "reviews.csv").open(encoding="utf-8", newline="") as stream:
    EVIDENCE = {
        row["text"]: ANNOTATIONS["reviews"][row["id"]] for row in csv.DictReader(stream)
    }
GROUPS_BY_COMPLAINT = {
    item["complaint"]: item["group"]
    for review in ANNOTATIONS["reviews"].values()
    for item in review
}


class FakeLLM:
    async def complete(self, *, instructions, payload, schema):
        request = json.loads(payload)
        name = schema.__name__

        if name == "ExtractionResponse":
            result = {
                "reviews": [
                    {
                        "review_id": row["review_id"],
                        "complaints": [
                            {
                                "description": item["complaint"],
                                "evidence": item["evidence"],
                            }
                            for item in EVIDENCE.get(row["text"], [])
                        ],
                    }
                    for row in request["reviews"]
                ]
            }
        elif name == "GroupResponse":
            groups = {}
            for row in request["complaints"]:
                groups.setdefault(GROUPS_BY_COMPLAINT[row["description"]], []).append(
                    row["id"]
                )
            result = {"groups": [{"complaint_ids": ids} for ids in groups.values()]}
        elif name == "SummaryResponse":
            result = {"groups": []}
            for row in request["groups"]:
                sample = json.loads(row["examples"])[0]
                group = GROUPS_BY_COMPLAINT[sample["description"]]
                result["groups"].append(
                    {"group_id": row["group_id"], **ANNOTATIONS["groups"][group]}
                )
        else:
            raise ValueError(f"Unexpected FakeLLM schema: {name}")
        return LLMCompletion(json.dumps(result, ensure_ascii=False))


async def run_pipeline(dataset, on_stage):
    return await analyze(
        [ReviewInput(**review.model_dump()) for review in dataset.reviews],
        PipelineConfig(),
        client=FakeLLM(),
        on_stage=on_stage,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(
        create_app(analysis_runner=run_pipeline), host="127.0.0.1", port=args.port
    )
