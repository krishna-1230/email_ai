"""Replies the user really sent, searched by similarity.

Only sent text is stored. Raw model drafts are not: feeding them back would teach
the model its own voice instead of the user's.
"""

import hashlib
import json
import math
import os
import re
import zlib
from pathlib import Path

from backend.errors import MemoryStoreError

# An edited reply is the strongest evidence of how the user writes.
ORIGIN_BONUS = {"edited": 0.05, "sent": 0.0, "imported": 0.0}
NAMESPACE = "style"


class HashingEmbedder:
    """Local bag-of-words vectors: no network, so demo mode and tests can rank replies."""

    name = "local-hashing-512"

    def embed(self, text):
        vector = [0.0] * 512
        for word in re.findall(r"[a-z0-9']{3,}", text.lower()):
            vector[zlib.crc32(word.encode()) % 512] += 1.0
        return vector


def cosine(a, b):
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0


class LocalStore:
    """A list of records, optionally kept in a JSON file."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.records = {}
        if self.path and self.path.exists():
            try:
                self.records = json.loads(self.path.read_text(encoding="utf-8"))
                assert isinstance(self.records, dict)
            except (OSError, ValueError, AssertionError) as exc:
                raise MemoryStoreError(f"Cannot read {self.path.name}: {exc}") from exc

    def add(self, key, vector, record):
        self.records[key] = {**record, "vector": vector}
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.records), encoding="utf-8")
        os.replace(temp, self.path)

    def search(self, vector, embedder_name, k):
        scored = [
            (cosine(vector, r["vector"]), r)
            for r in self.records.values()
            # Vectors from different embedding models cannot be compared.
            if r["embedder"] == embedder_name
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [(score, {f: v for f, v in r.items() if f != "vector"}) for score, r in scored[:k]]


class PineconeStore:
    def __init__(self, index):
        self.index = index

    @classmethod
    def connect(cls, api_key, index_name):
        from pinecone import Pinecone

        return cls(Pinecone(api_key=api_key).Index(index_name))

    def add(self, key, vector, record):
        self.index.upsert(vectors=[{"id": key, "values": vector, "metadata": record}], namespace=NAMESPACE)

    def search(self, vector, embedder_name, k):
        result = self.index.query(
            vector=vector,
            top_k=k,
            namespace=NAMESPACE,
            include_metadata=True,
            filter={"embedder": {"$eq": embedder_name}},
        )
        return [(match.score, dict(match.metadata)) for match in result.matches]


class StyleMemory:
    def __init__(self, store, embedder):
        self.store = store
        self.embedder = embedder

    def remember(self, reply, context_subject, context_body="", origin="sent"):
        reply = reply.strip()
        if not reply:
            return
        record = {
            "reply": reply[:4000],
            "context_subject": context_subject[:200],
            "origin": origin,
            "embedder": self.embedder.name,
        }
        # Content hash: sending or importing the same text twice keeps one copy.
        key = hashlib.sha256(reply.encode()).hexdigest()[:32]
        try:
            vector = self.embedder.embed(f"{context_subject}\n{context_body[:2000]}\n{reply[:4000]}")
            self.store.add(key, vector, record)
        except Exception as exc:  # embedding and Pinecone errors share no base class
            raise MemoryStoreError(f"Could not save to style memory: {exc}") from exc

    def similar(self, query, k=3):
        if not query.strip():
            return []
        try:
            # Over-fetch so the origin bonus can reorder near ties.
            found = self.store.search(self.embedder.embed(query[:4000]), self.embedder.name, k * 3)
        except Exception as exc:
            raise MemoryStoreError(f"Style memory search failed: {exc}") from exc
        found.sort(key=lambda p: p[0] + ORIGIN_BONUS.get(p[1].get("origin"), 0.0), reverse=True)
        return [record for _, record in found[:k]]
