"""Unit and integration tests for RBAC reporting, TTL cache, feedback, and LOCAL_TEST_MODE."""

from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from backend.core.config import settings
from backend.main import app
from backend.repositories.exceptions import (
    ForbiddenAccessError,
    RepositoryError,
    ResourceNotFoundError,
    StorageUnavailableError,
)
from backend.repositories.legal_chunks_repository import (
    LegalChunksRepository,
    LocalSeedLegalChunksRepository,
)
from backend.repositories.session_repository import InMemorySessionRepository, SessionRepository
from backend.schemas.auth import UserProfileResponse
from backend.schemas.queries import LegalQueryRequest
from backend.services.rag_service import OUT_OF_SCOPE_REFUSAL, RagService, get_rag_service
from backend.services.report_service import ReportService, get_report_service
from backend.services.session_service import SessionService, get_session_service


class _FailingSessionRepository(SessionRepository):
    """Test double raising configurable domain exceptions on every operation."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def resolve_user_id(self, user_id: str, email: str, full_name: str, role: str) -> str:
        if type(self._exc) in (StorageUnavailableError, RepositoryError):
            raise self._exc
        return user_id

    def create_session(self, user_id: str, session_title: str) -> Dict[str, Any]:
        raise self._exc

    def list_sessions(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        raise self._exc

    def get_session(self, session_id: str, user_id: str) -> Dict[str, Any]:
        raise self._exc

    def delete_session(self, session_id: str, user_id: str) -> None:
        raise self._exc

    def create_query_log(self, **kwargs: Any) -> Dict[str, Any]:
        raise self._exc

    def create_citations(self, query_log_id: str, citations: List[Dict[str, Any]]) -> List[dict]:
        raise self._exc

    def record_feedback(
        self,
        *,
        query_log_id: str,
        user_id: str,
        rating: str,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        raise self._exc

    def get_consolidated_metrics(self) -> Dict[str, Any]:
        raise self._exc


def _auth_headers(client: TestClient, email: str) -> Dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123*"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture()
def isolated_reporting_env(monkeypatch: pytest.MonkeyPatch):
    """Configure deterministic in-memory RAG, Session, and Report services."""
    monkeypatch.setattr(settings, "LOCAL_TEST_MODE", True)
    monkeypatch.setattr(settings, "REPORT_CACHE_TTL_SECONDS", 30)

    mem_repo = InMemorySessionRepository()
    sess_svc = SessionService(repository=mem_repo)
    rep_svc = ReportService(sessions=sess_svc)
    rag_svc = RagService(
        chunks_repository=LocalSeedLegalChunksRepository(),
        sessions=sess_svc,
        embed_fn=lambda txt: [0.1] * 16,
        synthesize_fn=lambda sys_p, usr_p: (
            "Conforme al [Código Civil, Art. 1969] y [Código Procesal Civil, Art. 424].",
            50,
            25,
            "local-test-synth",
        ),
    )

    app.dependency_overrides[get_session_service] = lambda: sess_svc
    app.dependency_overrides[get_report_service] = lambda: rep_svc
    app.dependency_overrides[get_rag_service] = lambda: rag_svc
    yield sess_svc, rep_svc
    app.dependency_overrides.clear()


def test_rbac_report_denies_student_and_allows_docent(isolated_reporting_env) -> None:
    """Only docent/admin roles can read GET /api/v1/reports/consolidated."""
    client = TestClient(app)
    student_headers = _auth_headers(client, "jariasq@unsa.edu.pe")
    docent_headers = _auth_headers(client, "docente@unsa.edu.pe")

    denied = client.get("/api/v1/reports/consolidated", headers=student_headers)
    assert denied.status_code == 403
    assert "Acceso denegado" in denied.json()["detail"]

    unauth = client.get("/api/v1/reports/consolidated")
    assert unauth.status_code in (401, 403)

    allowed = client.get("/api/v1/reports/consolidated", headers=docent_headers)
    assert allowed.status_code == 200
    assert allowed.json()["cache_hit"] is False

    cached = client.get("/api/v1/reports/consolidated", headers=docent_headers)
    assert cached.status_code == 200
    assert cached.json()["cache_hit"] is True


def test_feedback_flow_ownership_and_cache_invalidation(isolated_reporting_env) -> None:
    """Verify feedback submission, ownership guardrails, and KPI aggregation."""
    client = TestClient(app)
    student_headers = _auth_headers(client, "jariasq@unsa.edu.pe")
    docent_headers = _auth_headers(client, "docente@unsa.edu.pe")

    q_resp = client.post(
        "/api/v1/queries",
        headers=student_headers,
        json={"query": "Que establece el articulo 1969 sobre dolo o culpa?"},
    )
    assert q_resp.status_code == 200
    query_log_id = q_resp.json()["query_log_id"]

    # Prime report cache
    first_rep = client.get("/api/v1/reports/consolidated", headers=docent_headers)
    assert first_rep.status_code == 200
    assert first_rep.json()["total_feedback"] == 0

    # Forbidden feedback from another user
    other_fb = client.post(
        f"/api/v1/queries/{query_log_id}/feedback",
        headers=docent_headers,
        json={"rating": "useful"},
    )
    assert other_fb.status_code == 403

    # Missing log id returns 404
    missing_fb = client.post(
        "/api/v1/queries/00000000-0000-0000-0000-000000000000/feedback",
        headers=student_headers,
        json={"rating": "useful"},
    )
    assert missing_fb.status_code == 404

    # Invalid rating fails schema validation
    bad_fb = client.post(
        f"/api/v1/queries/{query_log_id}/feedback",
        headers=student_headers,
        json={"rating": "invalid"},
    )
    assert bad_fb.status_code == 422

    # Valid feedback clears cache and increments metrics
    ok_fb = client.post(
        f"/api/v1/queries/{query_log_id}/feedback",
        headers=student_headers,
        json={"rating": "useful", "comment": "Cita exacta."},
    )
    assert ok_fb.status_code == 201
    assert ok_fb.json()["rating"] == "useful"

    updated_rep = client.get("/api/v1/reports/consolidated", headers=docent_headers)
    assert updated_rep.status_code == 200
    body = updated_rep.json()
    assert body["cache_hit"] is False
    assert body["total_queries"] == 1
    assert body["total_feedback"] == 1
    assert body["useful_feedback"] == 1
    assert body["satisfaction_rate_pct"] == 100.0


def test_local_test_mode_filter_and_guardrail(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify statute_code filtering and out-of-scope guardrail using LOCAL_TEST_MODE."""
    monkeypatch.setattr(settings, "LOCAL_TEST_MODE", True)
    app.dependency_overrides.clear()

    client = TestClient(app)
    headers = _auth_headers(client, "jariasq@unsa.edu.pe")

    cpc_resp = client.post(
        "/api/v1/queries",
        headers=headers,
        json={
            "query": "Cuales son los requisitos de la demanda segun articulo 424?",
            "statute_code": "CODIGO_PROCESAL_CIVIL",
        },
    )
    assert cpc_resp.status_code == 200
    cpc_data = cpc_resp.json()
    assert cpc_data["grounded"] is True
    assert any(c["statute_code"] == "CODIGO_PROCESAL_CIVIL" for c in cpc_data["citations"])

    mismatched_filter = client.post(
        "/api/v1/queries",
        headers=headers,
        json={
            "query": "Cuales son los requisitos de la demanda segun articulo 424?",
            "statute_code": "NORMA_INEXISTENTE",
        },
    )
    assert mismatched_filter.status_code == 200
    assert mismatched_filter.json()["out_of_scope"] is True
    assert mismatched_filter.json()["answer"] == OUT_OF_SCOPE_REFUSAL


def test_report_cache_disabled_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify TTL=0 disables caching for JMeter baseline comparisons."""
    monkeypatch.setattr(settings, "REPORT_CACHE_TTL_SECONDS", 0)
    sess_svc = SessionService(repository=InMemorySessionRepository())
    svc = ReportService(sessions=sess_svc)

    rep1 = svc.get_consolidated_report()
    rep2 = svc.get_consolidated_report()
    assert rep1.cache_hit is False
    assert rep2.cache_hit is False
    assert rep1.cache_ttl_seconds == 0


@pytest.mark.parametrize(
    ("exc", "expected_status"),
    [
        (ResourceNotFoundError("no existe"), 404),
        (ForbiddenAccessError("prohibido"), 403),
        (StorageUnavailableError("caido"), 503),
        (RepositoryError("fallo"), 502),
    ],
)
def test_session_service_exception_mapping(exc: Exception, expected_status: int) -> None:
    """Verify HTTP status mapping for domain repository exceptions."""
    svc = SessionService(repository=_FailingSessionRepository(exc))
    user = UserProfileResponse(
        id="u-1", email="jariasq@unsa.edu.pe", full_name="Estudiante", role="student"
    )
    with pytest.raises(Exception) as err_info:
        svc.record_feedback(user=user, query_log_id="q-1", rating="useful")
    assert getattr(err_info.value, "status_code", None) == expected_status


def test_rag_service_chunk_storage_error_translation() -> None:
    """Verify RagService maps chunk repository failures to HTTP 503 / 502."""

    class _ErrChunks(LegalChunksRepository):
        def __init__(self, exc: Exception) -> None:
            self._exc = exc

        def search_hybrid(
            self, query_text: str, query_embedding: List[float], match_count: int = 5
        ) -> List[Dict[str, Any]]:
            raise self._exc

    user = UserProfileResponse(
        id="u-1", email="jariasq@unsa.edu.pe", full_name="Estudiante", role="student"
    )
    sess = SessionService(repository=InMemorySessionRepository())

    svc_503 = RagService(
        chunks_repository=_ErrChunks(StorageUnavailableError("offline")),
        sessions=sess,
        embed_fn=lambda _: [0.0] * 4,
    )
    with pytest.raises(Exception) as err_503:
        svc_503.execute_query(user=user, payload=LegalQueryRequest(query="articulo 1969"))
    assert getattr(err_503.value, "status_code", None) == 503

    svc_502 = RagService(
        chunks_repository=_ErrChunks(RepositoryError("rpc fail")),
        sessions=sess,
        embed_fn=lambda _: [0.0] * 4,
    )
    with pytest.raises(Exception) as err_502:
        svc_502.execute_query(user=user, payload=LegalQueryRequest(query="articulo 1969"))
    assert getattr(err_502.value, "status_code", None) == 502


def test_supabase_repositories_unit_paths() -> None:
    """Verify SupabaseLegalChunksRepository and SupabaseSessionRepository normalization."""
    from backend.repositories.legal_chunks_repository import SupabaseLegalChunksRepository
    from backend.repositories.session_repository import SupabaseSessionRepository

    class _FakeClient:
        def rpc(self, fn: str, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
            return [
                {
                    "id": "c-1",
                    "statute_code": "CODIGO_CIVIL_1984",
                    "statutory_hierarchy": "Libro II",
                    "article_number": 219,
                    "article_number_raw": "219",
                    "raw_content": "El acto juridico es nulo...",
                    "official_spij_url": "https://spij.minjus.gob.pe",
                    "semantic_similarity": 0.91,
                    "combined_score": 0.03,
                    "metadata": {"is_synthetic_template": False},
                }
            ]

        def request(self, method: str, path: str, **kwargs: Any) -> Any:
            if path == "/rest/v1/query_logs":
                return [{"id": "log-1", "session_id": "sess-1", "response_latency_ms": 120.5}]
            if path == "/rest/v1/query_sessions":
                return [
                    {
                        "id": "sess-1",
                        "user_id": "u-1",
                        "session_title": "Nulidad",
                        "started_at": "2026-12-01T00:00:00Z",
                        "last_active_at": "2026-12-01T00:05:00Z",
                    }
                ]
            if path == "/rest/v1/citation_refs":
                return []
            if path == "/rest/v1/query_feedback":
                return [{"rating": "useful"}]
            return []

    chunks_repo = SupabaseLegalChunksRepository(client=_FakeClient())  # type: ignore[arg-type]
    rows = chunks_repo.search_hybrid("nulidad 219", [0.1] * 4, match_count=3)
    assert len(rows) == 1
    assert rows[0]["article_number"] == 219

    sess_repo = SupabaseSessionRepository(client=_FakeClient())  # type: ignore[arg-type]
    fb = sess_repo.record_feedback(
        query_log_id="log-1", user_id="u-1", rating="useful", comment="Claro"
    )
    assert fb["rating"] == "useful"
    metrics = sess_repo.get_consolidated_metrics()
    assert metrics["total_sessions"] == 1
    assert metrics["total_queries"] == 1
    assert metrics["useful_feedback"] == 1


def test_session_service_error_paths_unit() -> None:
    """Cover SessionService error translation across CRUD methods."""
    from backend.schemas.sessions import SessionCreateRequest

    user = UserProfileResponse(
        id="u-1", email="jariasq@unsa.edu.pe", full_name="Estudiante", role="student"
    )
    svc_503 = SessionService(repository=_FailingSessionRepository(StorageUnavailableError("down")))
    for call in (
        lambda: svc_503.list_sessions(user=user),
        lambda: svc_503.create_session(user=user, payload=SessionCreateRequest(session_title="A")),
        lambda: svc_503.get_session(user=user, session_id="s-1"),
        lambda: svc_503.delete_session(user=user, session_id="s-1"),
        lambda: svc_503.get_consolidated_metrics(),
    ):
        with pytest.raises(Exception) as err_info:
            call()
        assert getattr(err_info.value, "status_code", None) == 503

