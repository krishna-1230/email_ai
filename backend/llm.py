"""Gemini through LangChain. The rest of the backend only sees `model` and `embedder`."""

from langchain_google_genai import ChatGoogleGenerativeAI


def chat_model(settings):
    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        timeout=60,
        max_retries=2,
    )


class GeminiEmbedder:
    """One text per call: gemini-embedding-2 merges a list into a single vector."""

    def __init__(self, settings, client=None):
        if client is None:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
        self.client = client
        self.name = f"{settings.embedding_model}:{settings.pinecone_dimensions}"
        self.model = settings.embedding_model
        self.dimensions = settings.pinecone_dimensions

    def embed(self, text):
        from google.genai import types

        result = self.client.models.embed_content(
            model=self.model,
            contents=text,
            config=types.EmbedContentConfig(output_dimensionality=self.dimensions),
        )
        return list(result.embeddings[0].values)
