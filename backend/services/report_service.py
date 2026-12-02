"""Institutional reporting and feedback service with thread-safe TTL cache."""

import threading
import time
from datetime import datetime, timezone
from typing import Optional

from backend.core.config import settings
from backend.schemas.auth import UserProfileResponse
from backend.schemas.reports import (
    ConsolidatedReportResponse,
    FeedbackResponse,
    StatuteUsageMetric,
)
from backend.services.session_service import SessionService, get_session_service


class ReportService:
    """Computes aggregated metrics with configurable TTL caching and stores feedback."""

    def __init__(self, sessions: Optional[SessionService] = None) -> None:
        self._sessions_override = sessions
        self._lock = threading.Lock()
        self._cached_report: Optional[ConsolidatedReportResponse] = None
        self._cache_expires_at: float = 0.0

    def _get_sessions(self) -> SessionService:
        return self._sessions_override or get_session_service()

    def invalidate_cache(self) -> None:
        """Clear any cached consolidated report snapshot."""
        with self._lock:
            self._cached_report = None
            self._cache_expires_at = 0.0

    def submit_feedback(
        self,
        *,
        user: UserProfileResponse,
        query_log_id: str,
        rating: str,
        comment: Optional[str] = None,
    ) -> FeedbackResponse:
        """Persist query feedback and invalidate cached summary metrics."""
        result = self._get_sessions().record_feedback(
            user=user,
            query_log_id=query_log_id,
            rating=rating,
            comment=comment,
        )
        self.invalidate_cache()
        return result

    def get_consolidated_report(self) -> ConsolidatedReportResponse:
        """Return aggregated system metrics using TTL cache when REPORT_CACHE_TTL_SECONDS > 0."""
        ttl = max(0, int(settings.REPORT_CACHE_TTL_SECONDS))
        now = time.monotonic()

        if ttl > 0:
            with self._lock:
                if self._cached_report is not None and now < self._cache_expires_at:
                    return self._cached_report.model_copy(update={"cache_hit": True})

        metrics = self._get_sessions().get_consolidated_metrics()
        total_feedback = int(metrics.get("total_feedback", 0))
        useful = int(metrics.get("useful_feedback", 0))
        inaccurate = int(metrics.get("inaccurate_feedback", 0))
        satisfaction = round((useful / total_feedback) * 100.0, 2) if total_feedback > 0 else 0.0

        statute_counts = metrics.get("statute_counts") or {}
        top_statutes = sorted(
            [
                StatuteUsageMetric(statute_code=str(code), query_count=int(count))
                for code, count in statute_counts.items()
            ],
            key=lambda item: item.query_count,
            reverse=True,
        )

        report = ConsolidatedReportResponse(
            total_sessions=int(metrics.get("total_sessions", 0)),
            total_queries=int(metrics.get("total_queries", 0)),
            total_feedback=total_feedback,
            useful_feedback=useful,
            inaccurate_feedback=inaccurate,
            satisfaction_rate_pct=satisfaction,
            avg_latency_ms=float(metrics.get("avg_latency_ms", 0.0)),
            top_statutes=top_statutes,
            cache_hit=False,
            cache_ttl_seconds=ttl,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

        if ttl > 0:
            with self._lock:
                self._cached_report = report
                self._cache_expires_at = time.monotonic() + ttl

        return report


report_service = ReportService()


def get_report_service() -> ReportService:
    """FastAPI dependency provider for ReportService."""
    return report_service
