from .config import PipelineConfig
from .grouping import validate_partition
from .llm.client import LLMClient
from .llm.structured import StructuredResult, payload_json, validated_call
from .schemas import Complaint, ComplaintGroup
from .summarization import summary_grounding_prompt

COMBINED_GROUP_PROMPT = """Сгруппируй атомарные жалобы об одной конкретной проблеме.
Одна функция приложения может иметь несколько разных проблем.
Сохраняй единичные группы. Каждый complaint_id должен встретиться ровно один раз.
Для каждой группы верни complaint_ids, короткие title и description на русском.
Обосновывай их только description и дословными evidence участников данной группы."""


class CombinedGroupDraft(StructuredResult):
    complaint_ids: list[str]
    title: str
    description: str


class CombinedGroupResponse(StructuredResult):
    groups: list[CombinedGroupDraft]


def combined_prompt(version: str) -> str:
    return COMBINED_GROUP_PROMPT + "\n" + summary_grounding_prompt(version)


async def group_and_summarize(
    complaints: list[Complaint], client: LLMClient, config: PipelineConfig
) -> list[ComplaintGroup]:
    if not complaints:
        return []
    expected = {item.id for item in complaints}
    if len(expected) != len(complaints):
        raise ValueError("ID жалоб должны быть уникальны.")

    def validate(answer: CombinedGroupResponse) -> list[ComplaintGroup]:
        validate_partition([part.complaint_ids for part in answer.groups], expected)
        ordered = sorted(answer.groups, key=lambda group: sorted(group.complaint_ids))
        result = []
        for i, group in enumerate(ordered, 1):
            title, description = group.title.strip(), group.description.strip()
            if not title or not description:
                raise ValueError("Название и описание группы не могут быть пустыми.")
            result.append(
                ComplaintGroup(
                    id=f"issue_{i:04d}",
                    title=title,
                    description=description,
                    complaint_ids=sorted(group.complaint_ids),
                )
            )
        return result

    return await validated_call(
        client,
        config,
        instructions=combined_prompt(config.prompt_version),
        payload=payload_json(
            "complaints",
            [
                {
                    "id": item.id,
                    "description": item.description,
                    "evidence": item.evidence,
                }
                for item in complaints
            ],
        ),
        schema=CombinedGroupResponse,
        validate=validate,
    )
