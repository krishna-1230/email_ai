"""Turn a thread into a structured analysis."""

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from backend.errors import ModelError
from config.prompts import ANALYSIS_PROMPT


class ThreadAnalysis(BaseModel):
    summary: str = Field(min_length=1, description="Two or three sentences on where the thread stands")
    key_points: list[str] = Field(description="Things the reply has to address")
    sentiment: Literal["positive", "neutral", "negative"]
    tone: str = Field(description="One or two words for the sender's tone")
    urgency: Literal["low", "medium", "high"]
    meeting_requested: bool = Field(description="True if the latest message asks to meet or call")
    requested_date: Optional[date] = Field(
        default=None, description="The day asked for, resolved against today, if one was given"
    )


def format_thread(thread):
    return "\n\n---\n\n".join(
        f"From: {m['sender']}\nDate: {m['date']}\nSubject: {m['subject']}\n\n{m['body']}"
        for m in thread["messages"]
    )


def run_structured(model, prompt, schema, values):
    """Run prompt | model and insist on a complete `schema` instance."""
    try:
        result = (prompt | model.with_structured_output(schema)).invoke(values)
    except Exception as exc:  # network, auth, quota and schema errors share no base class
        raise ModelError(f"The model call failed: {type(exc).__name__}: {exc}") from exc
    if not isinstance(result, schema):
        raise ModelError("The model returned an unusable answer. Try again.")
    return result


class ContextAnalyzer:
    def __init__(self, model, today=date.today):
        self.model = model
        self.today = today

    def analyze_thread(self, thread) -> ThreadAnalysis:
        if not any(m["body"].strip() for m in thread.get("messages", [])):
            raise ModelError("This thread has no readable text to analyse.")
        values = {"today": self.today().strftime("%A %Y-%m-%d"), "thread": format_thread(thread)}
        return run_structured(self.model, ANALYSIS_PROMPT, ThreadAnalysis, values)
