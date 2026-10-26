from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from ...database import list_concept_topics, list_project_concepts, replace_concept_tree
from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from ..documents.summary_service import check_llm_configured

MAX_DEPTH = 3
MAX_TOPICS = 12
MAX_TOPIC_CHARS = 80
DESCRIPTION_CHARS = 140
CALL_TIMEOUT_SECONDS = 180

SYSTEM_PROMPT = """You organise the concepts of a course into a mind map for a student. Reply with one JSON object only:
{"topics": [{"name": "...", "concepts": [{"id": 12, "children": [{"id": 15, "children": []}]}]}]}

Rules:
- Group the concepts into 3 to 8 topics a student would recognise as the course's main themes. Topic names: at most 80 characters, in the material's language.
- Inside a topic, nest a concept under another one only when it is a part, special case, step or variant of it. Otherwise keep it at the top level of the topic. At most 3 levels of concepts.
- Use every concept id exactly once and only the ids given. Don't invent concepts or topics for a single concept."""


class ConceptTreeError(JsonReplyError):
    pass


class TreeNodeItem(BaseModel):
    id: int
    children: list["TreeNodeItem"] = Field(default_factory=list)


class TopicItem(BaseModel):
    name: str = ""
    concepts: list[TreeNodeItem] = Field(default_factory=list)


class TreeReply(BaseModel):
    topics: list[TopicItem] = Field(default_factory=list)


@dataclass
class TopicPlan:
    name: str
    placements: list[dict] = field(default_factory=list)


def build_prompt(concepts: list[dict]) -> str:
    lines = []
    for concept in concepts:
        description = " ".join((concept.get("description") or "").split())[:DESCRIPTION_CHARS]
        passages = concept.get("chunk_count") or 0
        detail = f" — {description}" if description else ""
        lines.append(f"- {concept['id']}: {concept['name']}{detail} ({passages} passage{'s' if passages != 1 else ''})")
    return "Concepts:\n" + "\n".join(lines)


def parse_reply(reply: str, known: set[int]) -> list[TopicPlan]:
    try:
        parsed = TreeReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise ConceptTreeError(str(exc).splitlines()[0]) from None

    placed: set[int] = set()
    plans: list[TopicPlan] = []
    for topic in parsed.topics:
        name = " ".join(topic.name.split())[:MAX_TOPIC_CHARS].strip()
        if not name:
            continue
        plan = TopicPlan(name=name)
        for node in topic.concepts:
            _place(node, None, 1, known, placed, plan)
        if plan.placements:
            _number(plan.placements)
            plans.append(plan)
        if len(plans) >= MAX_TOPICS:
            break
    return plans


def _place(node: TreeNodeItem, parent_id: int | None, depth: int, known: set[int], placed: set[int], plan: TopicPlan) -> None:
    if node.id not in known or node.id in placed:
        for child in node.children:
            _place(child, parent_id, depth, known, placed, plan)
        return
    placed.add(node.id)
    plan.placements.append({"concept_id": node.id, "parent_id": parent_id})
    next_parent = node.id if depth < MAX_DEPTH else parent_id
    for child in node.children:
        _place(child, next_parent, min(depth + 1, MAX_DEPTH), known, placed, plan)


def _number(placements: list[dict]) -> None:
    siblings: dict[int | None, int] = {}
    for placement in placements:
        placement["position"] = siblings.get(placement["parent_id"], 0)
        siblings[placement["parent_id"]] = placement["position"] + 1


def organise_concepts(project_id: int, user_id: int, user_settings: dict | None, complete=None) -> dict:
    complete = complete or chat_complete
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise ConceptTreeError(problem)
    concepts = list_project_concepts(project_id, user_id)
    if not concepts:
        raise ConceptTreeError("There are no concepts to organise yet. Upload a file and wait for it to finish processing.")

    known = {concept["id"] for concept in concepts}
    try:
        plans = ask_json(
            SYSTEM_PROMPT,
            build_prompt(concepts),
            user_settings,
            lambda reply: parse_reply(reply, known),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=1,
            total=1,
            what="mind map",
        )
    except JsonReplyError as exc:
        raise ConceptTreeError(str(exc)) from None
    if not plans:
        raise ConceptTreeError(
            "The chat model didn't place any of the concepts into topics. Try again, or choose a stronger chat model in Settings."
        )

    replace_concept_tree(project_id, [{"name": plan.name, "placements": plan.placements} for plan in plans])
    return {
        "topics": list_concept_topics(project_id, user_id),
        "concepts": list_project_concepts(project_id, user_id),
    }
