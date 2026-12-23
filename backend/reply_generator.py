"""Draft three replies, using the user's most similar past replies as style examples."""

from pydantic import BaseModel, Field, field_validator

from backend.context_analyzer import format_thread, run_structured
from backend.errors import MemoryStoreError
from config.prompts import DRAFT_PROMPT

TONES = ("formal", "casual", "direct")


class Drafts(BaseModel):
    formal: str = Field(description="A complete, polite, formal reply")
    casual: str = Field(description="A complete, relaxed reply")
    direct: str = Field(description="A complete, short, to-the-point reply")

    @field_validator(*TONES)
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("draft is empty")
        return value.strip()


class DraftResult(BaseModel):
    drafts: Drafts
    examples: list[dict]
    memory_warning: str = ""


def style_query(thread):
    """Past replies are matched against what is being answered now."""
    latest = thread["messages"][-1]
    return f"{latest['subject']}\n{latest['body']}"


class ReplyGenerator:
    def __init__(self, model, memory):
        self.model = model
        self.memory = memory

    def generate_replies(self, thread, analysis, me) -> DraftResult:
        examples, warning = [], ""
        try:
            examples = self.memory.similar(style_query(thread))
        except MemoryStoreError as exc:
            warning = f"Drafted without your past replies: {exc}"

        shown = "\n\n".join(
            f"[Reply {i}, answering: {e['context_subject']}]\n{e['reply']}"
            for i, e in enumerate(examples, 1)
        )
        drafts = run_structured(self.model, DRAFT_PROMPT, Drafts, {
            "me": me,
            "examples": shown or "(none yet: write in a plain, natural voice)",
            "analysis": analysis.model_dump_json(indent=2),
            "thread": format_thread(thread),
        })
        return DraftResult(drafts=drafts, examples=examples, memory_warning=warning)
