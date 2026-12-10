"""Ingest the made-up Nimbus Robotics corpus (data/*.md) into pgvector.

Run with ``uv run ingest`` or ``docker compose run --rm ingest``.
Re-running recreates the collection.
"""

from __future__ import annotations

from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from knowledge_mcp.config import DATA_DIR
from knowledge_mcp.vectorstore import get_vectorstore


def load_chunks() -> list[Document]:
    header_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "title"), ("##", "section")], strip_headers=False
    )
    size_splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)

    chunks: list[Document] = []
    for path in sorted(DATA_DIR.glob("*.md")):
        sections = header_splitter.split_text(path.read_text(encoding="utf-8"))
        for doc in size_splitter.split_documents(sections):
            doc.metadata["source"] = path.name
            chunks.append(doc)
    return chunks


def main() -> None:
    chunks = load_chunks()
    if not chunks:
        raise SystemExit(f"No markdown files found in {DATA_DIR}")
    store = get_vectorstore(pre_delete_collection=True)
    ids = [f"{c.metadata['source']}::{i}" for i, c in enumerate(chunks)]
    store.add_documents(chunks, ids=ids)
    files = sorted({c.metadata["source"] for c in chunks})
    print(f"Ingested {len(chunks)} chunks from {len(files)} files: {', '.join(files)}")


if __name__ == "__main__":
    main()
