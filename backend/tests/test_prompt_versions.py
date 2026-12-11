import json
from hashlib import sha256

import pytest

from reviewlens_ml import PipelineConfig, ReviewInput
from reviewlens_ml.extraction import (
    EXTRACTION_PROMPT,
    extract_complaints,
    extraction_prompt,
)
from reviewlens_ml.llm.client import LLMCompletion
from reviewlens_ml.summarization import SUMMARY_PROMPT, summarize_groups, summary_prompt


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_v1_prompt_hashes_match_the_original_tuning_run():
    assert sha256(EXTRACTION_PROMPT.encode()).hexdigest() == (
        "b2b62b6b45a0d7bb1c9ed0bbd1c4e6b6127edcd7c7c96a0837f301045ecfdf50"
    )
    assert sha256(SUMMARY_PROMPT.encode()).hexdigest() == (
        "5861611f0d796ca8f5750e0ee0a7f6d56dd61ac06a042f1f7a707140743f220a"
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "config_kwargs,version", [({}, "v1"), ({"prompt_version": "v2"}, "v2")]
)
async def test_extraction_and_summary_use_the_selected_version(config_kwargs, version):
    class FakeLLM:
        def __init__(self):
            self.instructions = []

        async def complete(self, *, instructions, payload, schema):
            self.instructions.append(instructions)
            if schema.__name__ == "ExtractionResponse":
                answer = {
                    "reviews": [
                        {
                            "review_id": "r1",
                            "complaints": [
                                {
                                    "description": "Сбой входа",
                                    "evidence": "Login fails.",
                                }
                            ],
                        }
                    ]
                }
            else:
                answer = {
                    "groups": [
                        {
                            "group_id": "issue_0001",
                            "title": "Сбой входа",
                            "description": "Пользователь не может войти.",
                        }
                    ]
                }
            return LLMCompletion(json.dumps(answer))

    client = FakeLLM()
    config = PipelineConfig(**config_kwargs)
    extracted = await extract_complaints(
        [ReviewInput(id="r1", text="Login fails.")], client, config
    )
    complaint = extracted[0].complaints[0]
    await summarize_groups([[complaint.id]], {complaint.id: complaint}, client, config)
    assert client.instructions == [extraction_prompt(version), summary_prompt(version)]
    if version == "v2":
        assert client.instructions[0] != EXTRACTION_PROMPT
        assert client.instructions[1] != SUMMARY_PROMPT
    assert complaint.evidence == "Login fails."
