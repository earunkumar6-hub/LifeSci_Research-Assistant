"""ChromaDB store. Uses OpenAI embeddings when available, otherwise Chroma's built-in local ONNX model.

Two collections are kept because the two embedding spaces have different dimensions.
"""
import logging
from functools import lru_cache

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

from backend.config import get_settings
from backend.services import llm

log = logging.getLogger(__name__)


@lru_cache
def _client():
    return chromadb.PersistentClient(path=get_settings().CHROMA_PERSIST_DIRECTORY)


@lru_cache
def _local_ef():
    return DefaultEmbeddingFunction()


def mode() -> str:
    return "openai" if llm.status()["llm_enabled"] else "local"


def _collection(m: str):
    return _client().get_or_create_collection(f"papers_{m}", metadata={"hnsw:space": "cosine"})


def embed(texts: list[str], project_id: str | None = None) -> tuple[str, list[list[float]]]:
    if mode() == "openai":
        vecs = llm.embed(texts, project_id=project_id)
        if vecs is not None:
            return "openai", vecs
    return "local", [list(map(float, v)) for v in _local_ef()(texts)]


def add_chunks(chunks: list[dict], project_id: str | None = None) -> str:
    """chunks: [{id, text, paper_id, project_id, section, page, kind}] -> returns embedding mode used."""
    chunks = [c for c in chunks if (c.get("text") or "").strip()]
    if not chunks:
        return mode()
    m, vecs = embed([c["text"] for c in chunks], project_id)
    _collection(m).upsert(
        ids=[c["id"] for c in chunks],
        embeddings=vecs,
        documents=[c["text"] for c in chunks],
        metadatas=[{"paper_id": c["paper_id"], "project_id": c.get("project_id") or "", "section": c.get("section") or "",
                    "page": int(c.get("page") or 0), "chunk_id": c["id"], "kind": c.get("kind") or "section"} for c in chunks],
    )
    return m


def query(text: str, n: int = 20, where: dict | None = None, project_id: str | None = None) -> list[dict]:
    m, vecs = embed([text], project_id)
    col = _collection(m)
    if col.count() == 0:
        return []
    res = col.query(query_embeddings=vecs, n_results=min(n, col.count()), where=where)
    return [{"id": i, "text": d, "meta": md, "score": round(1 - dist, 4)}
            for i, d, md, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0])]


def has_paper(paper_id: str) -> bool:
    return bool(_collection(mode()).get(where={"paper_id": paper_id}, limit=1)["ids"])


def delete(where: dict) -> None:
    for m in ("openai", "local"):
        try:
            _collection(m).delete(where=where)
        except Exception as e:  # noqa: BLE001
            log.warning("Vector delete failed: %s", e)
