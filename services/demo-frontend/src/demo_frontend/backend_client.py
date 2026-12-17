"""HTTP client for the backend: `GET /health`, `POST /chat`, `POST /chat/stream` (SSE) and
`POST /export` (the answer as a Markdown, PDF or DOCX file labelled AI-generated).

The frontend talks to the agent only through the backend, which owns the A2A connection. The
caller's identity travels as the `X-Tenant-Id` / `X-User-Id` headers the backend trusts.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass(frozen=True)
class Identity:
    tenant_id: str
    user_id: str

    @property
    def key(self) -> str:
        return f"{self.tenant_id}/{self.user_id}"

    def headers(self) -> dict[str, str]:
        # Blank values are left out, so the backend applies DEFAULT_TENANT_ID / DEFAULT_USER_ID.
        out = {}
        if self.tenant_id.strip():
            out["X-Tenant-Id"] = self.tenant_id.strip()
        if self.user_id.strip():
            out["X-User-Id"] = self.user_id.strip()
        return out


# Backend error code for a request a gateway guardrail declined (HTTP 422 / SSE error event).
POLICY_BLOCKED = "policy_blocked"


class BackendError(Exception):
    """A non-2xx answer from the backend (or a failure to reach it)."""

    def __init__(self, status: int | None, detail: str, code: str | None = None) -> None:
        super().__init__(f"{status or 'network'}: {detail}")
        self.status = status
        self.detail = detail
        self.code = code

    @property
    def blocked(self) -> bool:
        """True when a guardrail declined the request (not a failure)."""
        return self.code == POLICY_BLOCKED


EXPORT_FORMATS: dict[str, tuple[str, str]] = {
    # format -> (label, MIME type)
    "md": ("Markdown", "text/markdown"),
    "pdf": ("PDF", "application/pdf"),
    "docx": ("DOCX", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
}


@dataclass(frozen=True)
class ChatResult:
    answer: str
    conversation_id: str
    ai_generated: bool = True
    # The agent's provenance record (id, sha256, signature, ...); None from an older backend.
    provenance: dict[str, Any] | None = None


def export_filename(provenance: dict[str, Any] | None, fmt: str) -> str:
    """The file name the backend gives an export (``nimbus-answer-<id8>.<ext>``)."""
    pid = re.sub(r"[^A-Za-z0-9_-]", "", str((provenance or {}).get("id") or ""))[:8]
    return f"nimbus-answer-{pid or 'export'}.{fmt}"


def _filename_from(response: httpx.Response, fallback: str) -> str:
    match = re.search(r'filename="?([^";]+)"?', response.headers.get("content-disposition", ""))
    return match.group(1) if match else fallback


@dataclass(frozen=True)
class StreamEvent:
    """One SSE event from `/chat/stream`: `status`, `answer`, `done` or `error`."""

    event: str
    data: dict[str, Any] = field(default_factory=dict)


def _make_event(event: str, data: list[str]) -> StreamEvent:
    payload = "\n".join(data)
    try:
        parsed = json.loads(payload)
    except ValueError:
        parsed = {"text": payload}
    return StreamEvent(event, parsed if isinstance(parsed, dict) else {"value": parsed})


def parse_sse(lines: Iterable[str]) -> Iterator[StreamEvent]:
    """Parse `event:` / `data:` lines into events; a blank line ends each event."""
    event, data = "message", []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            if data:
                yield _make_event(event, data)
            event, data = "message", []
        elif line.startswith(":"):
            continue  # SSE comment / keep-alive
        elif line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data.append(line[len("data:") :].lstrip())
    if data:  # the stream ended without a trailing blank line
        yield _make_event(event, data)


def _error_code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None


def _error(response: httpx.Response) -> BackendError:
    return BackendError(response.status_code, _error_detail(response), _error_code(response))


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text or response.reason_phrase
    detail = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(detail, list):  # FastAPI validation errors
        return "; ".join(
            f"{'.'.join(str(p) for p in d.get('loc', []))}: {d.get('msg', d)}"
            if isinstance(d, dict)
            else str(d)
            for d in detail
        )
    return str(detail)


class BackendClient:
    """Synchronous client (Streamlit scripts are synchronous). `transport` is for tests."""

    def __init__(
        self,
        base_url: str,
        timeout: float = 150.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url, timeout=self._timeout, transport=self._transport
        )

    @staticmethod
    def _body(message: str, conversation_id: str | None) -> dict[str, Any]:
        body: dict[str, Any] = {"message": message}
        if conversation_id:
            body["conversation_id"] = conversation_id
        return body

    def health(self) -> dict[str, Any]:
        try:
            with self._client() as http:
                response = http.get("/health", timeout=5.0)
        except httpx.HTTPError as exc:
            raise BackendError(None, str(exc) or type(exc).__name__) from exc
        if response.status_code != 200:
            raise BackendError(response.status_code, _error_detail(response))
        return response.json()

    def chat(
        self, message: str, identity: Identity, conversation_id: str | None = None
    ) -> ChatResult:
        try:
            with self._client() as http:
                response = http.post(
                    "/chat",
                    json=self._body(message, conversation_id),
                    headers=identity.headers(),
                )
        except httpx.HTTPError as exc:
            raise BackendError(None, str(exc) or type(exc).__name__) from exc
        if response.status_code != 200:
            raise _error(response)
        data = response.json()
        return ChatResult(
            answer=data["answer"],
            conversation_id=data["conversation_id"],
            ai_generated=bool(data.get("ai_generated", True)),
            provenance=data.get("provenance"),
        )

    def stream_chat(
        self, message: str, identity: Identity, conversation_id: str | None = None
    ) -> Iterator[StreamEvent]:
        """Yield the SSE events. Agent failures arrive as an `error` event (HTTP 200)."""
        try:
            with self._client() as http:
                with http.stream(
                    "POST",
                    "/chat/stream",
                    json=self._body(message, conversation_id),
                    headers={**identity.headers(), "Accept": "text/event-stream"},
                ) as response:
                    if response.status_code != 200:
                        response.read()
                        raise _error(response)
                    yield from parse_sse(response.iter_lines())
        except httpx.HTTPError as exc:
            raise BackendError(None, str(exc) or type(exc).__name__) from exc

    def export(
        self,
        answer: str,
        provenance: dict[str, Any] | None,
        fmt: str,
        identity: Identity | None = None,
        title: str | None = None,
    ) -> tuple[bytes, str, str]:
        """`POST /export`: returns (file bytes, file name, MIME type).

        The backend checks the provenance against the answer first; a mismatch is a
        `BackendError` with status 400 and code `provenance_invalid`.
        """
        if fmt not in EXPORT_FORMATS:
            raise ValueError(f"Unsupported export format: {fmt}")
        body: dict[str, Any] = {"answer": answer, "provenance": provenance, "format": fmt}
        if title:
            body["title"] = title
        try:
            with self._client() as http:
                response = http.post(
                    "/export", json=body, headers=identity.headers() if identity else {}
                )
        except httpx.HTTPError as exc:
            raise BackendError(None, str(exc) or type(exc).__name__) from exc
        if response.status_code != 200:
            raise _error(response)
        mime = response.headers.get("content-type", EXPORT_FORMATS[fmt][1]).split(";")[0]
        filename = _filename_from(response, export_filename(provenance, fmt))
        return response.content, filename, mime
