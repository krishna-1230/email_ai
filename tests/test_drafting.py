"""The claim: drafts are written from the thread and the user's own sent replies."""

import pytest
from langchain_core.runnables import RunnableLambda

from backend.context_analyzer import ContextAnalyzer, ThreadAnalysis
from backend.errors import MemoryStoreError, ModelError
from backend.reply_generator import Drafts, ReplyGenerator
from backend.style_memory import HashingEmbedder, LocalStore, PineconeStore, StyleMemory

ANALYSIS = ThreadAnalysis(summary="s", key_points=["p"], sentiment="neutral", tone="plain",
                          urgency="low", meeting_requested=False)
THREAD = {"thread_id": "t", "messages": [{
    "sender": "a@example.com", "date": "d", "subject": "Invoice for March",
    "body": "Could you resend the invoice for March? The amount looked wrong."}]}


class Recorder:
    """A model that keeps the prompt it was given and answers with `reply`."""

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.prompts = reply, error, []

    def with_structured_output(self, schema):
        def answer(prompt):
            self.prompts.append(prompt.to_string())
            if self.error:
                raise self.error
            return self.reply

        return RunnableLambda(answer)


def drafts():
    return Drafts(formal="F", casual="C", direct="D")


def memory(path=None):
    return StyleMemory(LocalStore(path), HashingEmbedder())


def test_the_most_similar_sent_reply_reaches_the_drafting_prompt():
    store = memory()
    store.remember("Yo! Lunch at noon it is. -K", "Lunch plans")
    store.remember("Hiya,\nResent the March invoice, amount fixed.\nTa, K", "Invoice amount wrong")
    for n in range(4):
        store.remember(f"Football on Saturday number {n} sounds fun", "Football")
    model = Recorder(drafts())

    result = ReplyGenerator(model, store).generate_replies(THREAD, ANALYSIS, "Kim")

    assert result.examples[0]["context_subject"] == "Invoice amount wrong"
    assert len(result.examples) == 3
    assert "Resent the March invoice, amount fixed." in model.prompts[0]


def test_a_reply_the_user_sends_shapes_the_next_draft(demo):
    thread = demo.mailbox.get_threads()[1]
    analysis = demo.analyzer.analyze_thread(thread)
    latest = thread["messages"][-1]
    demo.memory.remember("Yo Marcus,\n\nChecking payment checkout timeouts, more soon.\n\nLaters,\nS",
                         latest["subject"], latest["body"], origin="edited")

    result = demo.generator.generate_replies(thread, analysis, demo.my_name)

    assert result.examples[0]["origin"] == "edited"
    assert result.drafts.formal.startswith("Yo Marcus,")
    assert result.drafts.formal.endswith("Laters,\nS")


def test_an_edited_reply_outranks_an_equally_similar_one():
    store = memory()
    store.remember("alpha invoice reply one", "Invoice", origin="imported")
    store.remember("alpha invoice reply two", "Invoice", origin="edited")
    assert store.similar("invoice alpha reply")[0]["origin"] == "edited"


def test_memory_persists_and_does_not_duplicate(tmp_path):
    path = tmp_path / "data" / "memory.json"
    for _ in range(2):
        memory(path).remember("Same words", "Subject")
    assert len(memory(path).similar("words subject")) == 1


def test_vectors_from_another_embedding_model_are_ignored(tmp_path):
    memory(tmp_path / "m.json").remember("Hello there", "Hi")
    other = HashingEmbedder()
    other.name = "something-else"
    assert StyleMemory(LocalStore(tmp_path / "m.json"), other).similar("hello") == []


def test_corrupt_memory_file_is_reported(tmp_path):
    (tmp_path / "m.json").write_text("{not json")
    with pytest.raises(MemoryStoreError):
        memory(tmp_path / "m.json")


def test_pinecone_store_upserts_and_queries_one_namespace():
    class Index:
        def upsert(self, vectors, namespace):
            self.saved = (vectors, namespace)

        def query(self, **kwargs):
            self.asked = kwargs
            record = self.saved[0][0]["metadata"]
            return type("R", (), {"matches": [type("M", (), {"score": 0.9, "metadata": record})]})

    index = Index()
    store = StyleMemory(PineconeStore(index), HashingEmbedder())
    store.remember("Sent it over.", "Invoice")
    assert store.similar("invoice")[0]["reply"] == "Sent it over."
    assert index.saved[1] == index.asked["namespace"] == "style"


def test_broken_memory_still_drafts_and_says_why():
    class Down:
        def similar(self, query):
            raise MemoryStoreError("Pinecone is down")

    result = ReplyGenerator(Recorder(drafts()), Down()).generate_replies(THREAD, ANALYSIS, "Kim")
    assert result.drafts.formal == "F" and "Pinecone is down" in result.memory_warning


@pytest.mark.parametrize("model", [Recorder(error=ConnectionError("offline")), Recorder(reply=None)])
def test_model_failure_raises_instead_of_returning_text(model):
    with pytest.raises(ModelError):
        ReplyGenerator(model, memory()).generate_replies(THREAD, ANALYSIS, "Kim")
    with pytest.raises(ModelError):
        ContextAnalyzer(model).analyze_thread(THREAD)


def test_a_blank_draft_is_invalid():
    with pytest.raises(ValueError):
        Drafts(formal="ok", casual="   ", direct="ok")


def test_empty_thread_is_refused_before_calling_the_model():
    model = Recorder()
    with pytest.raises(ModelError):
        ContextAnalyzer(model).analyze_thread({"messages": [{**THREAD["messages"][0], "body": " "}]})
    assert not model.prompts


def test_real_langchain_gemini_model_accepts_both_schemas():
    """Catches a schema LangChain cannot convert; builds the chain without calling it."""
    from backend.llm import chat_model
    from utils.config import load_settings

    model = chat_model(load_settings({"GEMINI_API_KEY": "not-a-real-key"}))
    for schema in (ThreadAnalysis, Drafts):
        model.with_structured_output(schema)


def test_embedder_sends_one_text_with_the_index_dimension():
    from backend.llm import GeminiEmbedder
    from utils.config import load_settings

    class Models:
        def embed_content(self, model, contents, config):
            self.call = (model, contents, config.output_dimensionality)
            return type("R", (), {"embeddings": [type("E", (), {"values": [1.0, 2.0]})]})

    client = type("C", (), {"models": Models()})()
    assert GeminiEmbedder(load_settings({}), client).embed("hi") == [1.0, 2.0]
    assert client.models.call == ("gemini-embedding-2", "hi", 1024)


def test_gemini_through_langchain_returns_parsed_models(monkeypatch):
    """The real ChatGoogleGenerativeAI chain, with only Google's HTTP call replaced."""
    from google.genai import models, types

    from backend.llm import chat_model
    from utils.config import load_settings

    def generate(self, **kwargs):
        text = '{"formal": "Dear A", "casual": "Hey A", "direct": "Yes"}'
        return types.GenerateContentResponse(candidates=[types.Candidate(
            content=types.Content(role="model", parts=[types.Part(text=text)]), finish_reason="STOP")])

    monkeypatch.setattr(models.Models, "generate_content", generate)
    model = chat_model(load_settings({"GEMINI_API_KEY": "not-a-real-key"}))
    result = ReplyGenerator(model, memory()).generate_replies(THREAD, ANALYSIS, "Kim")
    assert result.drafts.casual == "Hey A"
