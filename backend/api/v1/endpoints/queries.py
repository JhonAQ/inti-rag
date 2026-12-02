"""FastAPI router for grounded legal queries (HU-01)."""

import json
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from backend.api.dependencies import get_current_user
from backend.schemas.auth import UserProfileResponse
from backend.schemas.queries import LegalQueryRequest, LegalQueryResponse
from backend.services.rag_service import RagService, get_rag_service

router = APIRouter(prefix="/queries", tags=["Legal Queries"])


@router.post(
    "",
    response_model=LegalQueryResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute a hybrid RAG legal query and persist it to session history",
)
def execute_legal_query(
    payload: LegalQueryRequest,
    current_user: UserProfileResponse = Depends(get_current_user),
    service: RagService = Depends(get_rag_service),
) -> LegalQueryResponse:
    """Run hybrid statutory retrieval, grounded synthesis, and persist the turn."""
    return service.execute_query(user=current_user, payload=payload)


def _sse(event: dict) -> str:
    if event["type"] == "final":
        event = {"type": "final", "data": event["data"].model_dump(mode="json")}
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post(
    "/stream",
    summary="Execute a legal query streaming progress stages and answer tokens (SSE)",
)
def stream_legal_query(
    payload: LegalQueryRequest,
    current_user: UserProfileResponse = Depends(get_current_user),
    service: RagService = Depends(get_rag_service),
) -> StreamingResponse:
    """Stream status, token and final events as Server-Sent Events."""

    def events() -> Iterator[str]:
        try:
            for event in service.stream_query(user=current_user, payload=payload):
                yield _sse(event)
        except HTTPException as exc:
            yield _sse({"type": "error", "status": exc.status_code, "detail": exc.detail})
        except Exception:  # surface a clean error to the client instead of a broken stream
            yield _sse({"type": "error", "status": 500, "detail": "Error interno del asistente."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
