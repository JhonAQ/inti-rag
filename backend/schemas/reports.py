"""Pydantic schemas for query feedback and role-restricted consolidated reports."""

from typing import List, Optional

from pydantic import BaseModel, Field


class FeedbackCreateRequest(BaseModel):
    """Request payload for submitting relevance feedback on a RAG query turn."""

    rating: str = Field(
        ...,
        pattern="^(useful|inaccurate)$",
        description="Calificacion del usuario: 'useful' o 'inaccurate'.",
    )
    comment: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Observacion opcional del investigador sobre la respuesta.",
    )


class FeedbackResponse(BaseModel):
    """Confirmation payload returned after storing query feedback."""

    query_log_id: str
    session_id: str
    rating: str
    comment: Optional[str] = None
    recorded_at: str


class StatuteUsageMetric(BaseModel):
    """Aggregated query volume per statute code."""

    statute_code: str
    query_count: int


class ConsolidatedReportResponse(BaseModel):
    """Institutional usage and quality report restricted to docent/admin roles."""

    total_sessions: int
    total_queries: int
    total_feedback: int
    useful_feedback: int
    inaccurate_feedback: int
    satisfaction_rate_pct: float
    avg_latency_ms: float
    top_statutes: List[StatuteUsageMetric]
    cache_hit: bool
    cache_ttl_seconds: int
    generated_at: str
