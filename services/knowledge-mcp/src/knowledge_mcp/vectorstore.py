"""pgvector-backed vector store."""

from __future__ import annotations

from langchain_postgres import PGVector

from knowledge_mcp.config import COLLECTION_NAME, get_settings
from knowledge_mcp.embeddings import get_embeddings


def get_vectorstore(*, pre_delete_collection: bool = False) -> PGVector:
    return PGVector(
        embeddings=get_embeddings(),
        connection=get_settings().database_url,
        collection_name=COLLECTION_NAME,
        use_jsonb=True,
        pre_delete_collection=pre_delete_collection,
    )
