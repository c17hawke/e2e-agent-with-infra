from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.provenance import Provenance

ExportFormat = Literal["md", "pdf", "docx"]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(
        default=None, description="Reuse to continue a conversation; omit to start a new one."
    )


class ChatResponse(BaseModel):
    answer: str
    conversation_id: str
    ai_generated: Literal[True] = Field(
        default=True, description="Always true: the answer was written by an AI system."
    )
    provenance: Provenance | None = Field(
        default=None,
        description="The agent's provenance record (hash, signature); null from an older agent.",
    )


class ExportRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=20000)
    provenance: Provenance | None = None
    format: ExportFormat = "md"
    title: str | None = Field(default=None, max_length=200)
