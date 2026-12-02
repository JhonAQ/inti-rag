"""FastAPI router for query feedback (HU-11) and role-restricted reports (HU-09)."""

from fastapi import APIRouter, Depends, status

from backend.api.dependencies import get_current_user, require_roles
from backend.schemas.auth import UserProfileResponse
from backend.schemas.reports import (
    ConsolidatedReportResponse,
    FeedbackCreateRequest,
    FeedbackResponse,
)
from backend.services.report_service import ReportService, get_report_service

router = APIRouter(tags=["Feedback & Institutional Reports"])


@router.post(
    "/queries/{query_log_id}/feedback",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit relevance feedback for an executed RAG query turn",
)
def submit_query_feedback(
    query_log_id: str,
    payload: FeedbackCreateRequest,
    current_user: UserProfileResponse = Depends(get_current_user),
    service: ReportService = Depends(get_report_service),
) -> FeedbackResponse:
    """Record user qualification ('useful' or 'inaccurate') on an owned query log."""
    return service.submit_feedback(
        user=current_user,
        query_log_id=query_log_id,
        rating=payload.rating,
        comment=payload.comment,
    )


@router.get(
    "/reports/consolidated",
    response_model=ConsolidatedReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve institutional usage and quality metrics (docent/admin only)",
)
def get_consolidated_report(
    _: UserProfileResponse = Depends(require_roles("docent", "admin")),
    service: ReportService = Depends(get_report_service),
) -> ConsolidatedReportResponse:
    """Return aggregated telemetry restricted strictly to academic supervisors."""
    return service.get_consolidated_report()
