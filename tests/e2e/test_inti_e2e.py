"""Suite E2E automatizada (G09) para Inti - Asistente Juridico Inteligente UNSA."""

from __future__ import annotations

import json
import os
import pathlib
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List

from playwright.sync_api import Page, sync_playwright

BASE_URL = os.environ.get("INTI_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
OUT_DIR = pathlib.Path(
    os.environ.get("INTI_E2E_OUT", str(pathlib.Path(__file__).parent / "output"))
)
BROWSER = os.environ.get("INTI_BROWSER", "chromium")
TURN_DONE = ".turn .turn-actions"
SCREEN_DIR = OUT_DIR / "screenshots"


def _shot(page: Page, filename: str) -> str:
    SCREEN_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREEN_DIR / filename
    page.screenshot(path=str(path), full_page=False)
    return str(path)


def _toast_contains(page: Page, text: str, timeout: int = 8000) -> None:
    page.wait_for_function(
        "(t) => document.getElementById('toast-region').textContent.includes(t)",
        arg=text,
        timeout=timeout,
    )


def _open_account_menu(page: Page) -> None:
    if page.locator("#account-menu").is_hidden():
        page.click("#btn-account")
    page.locator("#account-menu").wait_for(state="visible", timeout=5000)


def _clear_browser_session(page: Page) -> None:
    page.goto(f"{BASE_URL}/static/index.html", wait_until="domcontentloaded")
    page.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
    page.reload(wait_until="networkidle")


def tc_01_login_page_load(page: Page) -> Dict[str, Any]:
    _clear_browser_session(page)
    page.locator("#tab-login").wait_for(state="visible")
    page.locator("#login-email").wait_for(state="visible")
    page.locator("#login-password").wait_for(state="visible")
    title = page.title()
    assert "Inti" in title, f"Titulo inesperado: {title}"
    shot = _shot(page, "e2e_01_login_inicial.png")
    return {"details": f"Login cargado correctamente ('{title}').", "screenshot": shot}


def tc_02_login_invalid_credentials(page: Page) -> Dict[str, Any]:
    _clear_browser_session(page)
    page.fill("#login-email", "jariasq@unsa.edu.pe")
    page.fill("#login-password", "ClaveErronea999*")
    page.click("#form-login .btn-submit")
    alert = page.locator("#global-alert")
    alert.wait_for(state="visible", timeout=8000)
    page.wait_for_function(
        "() => document.getElementById('global-alert').textContent.trim().length > 0"
    )
    msg = alert.inner_text().strip()
    assert "index.html" in page.url
    assert any(tok in msg.lower() for tok in ("incorrect", "inval", "credencial", "error"))
    shot = _shot(page, "e2e_02_login_invalido_401.png")
    return {"details": f"Rechazo visible ante clave errada: '{msg}'.", "screenshot": shot}


def tc_03_register_non_institutional_email(page: Page) -> Dict[str, Any]:
    _clear_browser_session(page)
    page.click("#tab-register")
    page.fill("#reg-name", "Usuario Externo Prueba")
    page.fill("#reg-email", "externo@gmail.com")
    page.select_option("#reg-role", "student")
    page.fill("#reg-password", "ClaveFuerte2026*")
    page.fill("#reg-password-confirm", "ClaveFuerte2026*")
    page.check("#reg-terms")
    page.click("#form-register .btn-submit")

    err_msg = page.locator("#reg-email-error").inner_text().strip()
    alert_msg = page.locator("#global-alert").inner_text().strip()
    assert "@unsa.edu.pe" in err_msg or "error" in alert_msg.lower()
    shot = _shot(page, "e2e_03_registro_gmail_rechazado.png")
    return {
        "details": f"Dominio externo bloqueado en cliente ('{err_msg}').",
        "screenshot": shot,
    }


def tc_04_register_valid_institutional(page: Page) -> Dict[str, Any]:
    _clear_browser_session(page)
    page.click("#tab-register")
    unique_email = f"qa_e2e_{int(time.time())}@unsa.edu.pe"
    page.fill("#reg-name", "Alvaro Raul Quispe Condori")
    page.fill("#reg-email", unique_email)
    page.select_option("#reg-role", "student")
    page.fill("#reg-password", "Segura2026*Unsa")
    page.fill("#reg-password-confirm", "Segura2026*Unsa")
    page.check("#reg-terms")
    page.click("#form-register .btn-submit")

    page.wait_for_function(
        "() => document.getElementById('global-alert').textContent.includes('@unsa.edu.pe')",
        timeout=10000,
    )
    msg = page.locator("#global-alert").inner_text().strip()
    assert unique_email in msg
    shot = _shot(page, "e2e_04_registro_valido_unsa.png")
    return {"details": f"Alta institucional confirmada: '{msg}'.", "screenshot": shot}


def tc_05_student_rbac_rag_inspector_and_feedback(page: Page) -> Dict[str, Any]:
    _clear_browser_session(page)
    page.fill("#login-email", "jariasq@unsa.edu.pe")
    page.fill("#login-password", "Password123*")
    page.click("#form-login .btn-submit")
    page.wait_for_url("**/dashboard.html", timeout=10000)
    page.locator("#user-display-name").wait_for(state="visible")

    # Verificar RBAC UI: rol estudiante NO ve boton Reporte Docente
    assert page.locator("#btn-open-reports").is_hidden(), "Estudiante no debe ver Reporte Docente"

    # Ejecutar consulta Art 1969 (Codigo Civil)
    page.select_option("#statute-filter", "CODIGO_CIVIL_1984")
    page.fill(
        "#legal-query-input",
        "Que establece el articulo 1969 del Codigo Civil sobre responsabilidad por dolo o culpa?",
    )
    page.click("#btn-submit-query")

    page.locator(TURN_DONE).first.wait_for(state="visible", timeout=15000)
    page.locator(".turn .source-chip").first.click()
    page.locator("#inspector-body .source-card").first.wait_for(state="visible", timeout=8000)
    inspector_txt = page.locator("#inspector-body").inner_text()
    assert "1969" in inspector_txt

    # Registrar feedback Util (HU-11)
    page.locator(".turn-actions [aria-label='Respuesta útil']").first.click()
    _toast_contains(page, "Gracias por su valoración")
    shot = _shot(page, "e2e_05_estudiante_rag_citas_feedback.png")
    return {
        "details": (
            "Estudiante autenticado, RBAC oculto OK, cita Art. 1969 y feedback 'Util' guardados."
        ),
        "screenshot": shot,
    }


def tc_06_statute_filter_cpc_and_guardrail(page: Page) -> Dict[str, Any]:
    # Continua autenticado en dashboard del flujo anterior
    page.select_option("#statute-filter", "CODIGO_PROCESAL_CIVIL")
    page.fill(
        "#legal-query-input",
        "Cuales son los requisitos de la demanda segun el articulo 424?",
    )
    page.click("#btn-submit-query")
    page.wait_for_function(
        "(sel) => document.querySelectorAll(sel).length >= 2",
        arg=TURN_DONE,
        timeout=15000,
    )
    second_turn = page.locator(".turn").nth(1).inner_text()
    assert "424" in second_turn

    # Guardrail fuera de alcance
    page.select_option("#statute-filter", "")
    page.fill("#legal-query-input", "Cual es la receta tradicional de ceviche peruano?")
    page.click("#btn-submit-query")
    page.wait_for_function(
        "() => document.querySelectorAll('.turn').length >= 3"
        " && !document.querySelector('.answer.is-streaming')"
        " && document.querySelectorAll('.turn')[2].querySelector('.answer').textContent.length > 0",
        timeout=15000,
    )
    third_turn = page.locator(".turn").nth(2).inner_text()
    assert "insuficiente" in third_turn.lower() or "sin respaldo" in third_turn.lower()
    shot = _shot(page, "e2e_06_filtro_cpc_y_guardrail.png")
    return {
        "details": (
            "Filtro Codigo Procesal Civil (Art. 424) y rechazo "
            "deterministico fuera de alcance verificados."
        ),
        "screenshot": shot,
    }


def tc_07_export_delete_and_logout(page: Page) -> Dict[str, Any]:
    # Exportar Markdown (HU-10)
    with page.expect_download(timeout=8000) as download_info:
        page.click("#btn-export-session")
    download = download_info.value
    assert download.suggested_filename.endswith(".md")

    # Eliminar expediente del sidebar y verificar banner
    page.locator(".session-row .session-delete").first.click()
    page.locator(".session-confirm .confirm-yes").first.click()
    _toast_contains(page, "Consulta eliminada")
    shot = _shot(page, "e2e_07_exportacion_y_eliminacion.png")

    # Cierre de sesion
    _open_account_menu(page)
    page.click("#btn-logout")
    page.wait_for_url("**/index.html", timeout=8000)
    return {
        "details": (
            f"Descarga '{download.suggested_filename}' OK, sesion eliminada y logout exitoso."
        ),
        "screenshot": shot,
    }


def tc_08_docent_role_report_dashboard(page: Page) -> Dict[str, Any]:
    _clear_browser_session(page)
    page.fill("#login-email", "docente@unsa.edu.pe")
    page.fill("#login-password", "Password123*")
    page.click("#form-login .btn-submit")
    page.wait_for_url("**/dashboard.html", timeout=10000)

    _open_account_menu(page)
    btn_reports = page.locator("#btn-open-reports")
    btn_reports.wait_for(state="visible", timeout=8000)
    btn_reports.click()

    page.locator("#reports-dialog").wait_for(state="visible", timeout=8000)
    page.locator("#reports-grid .kpi").first.wait_for(state="visible", timeout=8000)
    kpi_text = page.locator("#reports-grid").inner_text()
    assert "Sesiones" in kpi_text and "Satisfacción" in kpi_text
    shot = _shot(page, "e2e_08_docente_reporte_consolidado.png")
    return {
        "details": (
            "Rol Docente autorizado: panel de reporte consolidado renderizado con KPIs reales."
        ),
        "screenshot": shot,
    }


def run_suite() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SCREEN_DIR.mkdir(parents=True, exist_ok=True)
    for old_fail in SCREEN_DIR.glob("fail_*.png"):
        old_fail.unlink(missing_ok=True)

    tests: List[tuple[str, str, Callable[[Page], Dict[str, Any]]]] = [
        ("E2E-01", "Carga inicial Login @unsa.edu.pe", tc_01_login_page_load),
        ("E2E-02", "Rechazo Login invalido (HTTP 401)", tc_02_login_invalid_credentials),
        (
            "E2E-03",
            "Validacion dominio no institucional (@gmail)",
            tc_03_register_non_institutional_email,
        ),
        ("E2E-04", "Registro exitoso usuario @unsa.edu.pe", tc_04_register_valid_institutional),
        (
            "E2E-05",
            "Rol Estudiante (RBAC oculto) + RAG + Feedback",
            tc_05_student_rbac_rag_inspector_and_feedback,
        ),
        (
            "E2E-06",
            "Filtro norma CPC (Art.424) + Guardrail",
            tc_06_statute_filter_cpc_and_guardrail,
        ),
        ("E2E-07", "Export Markdown + Delete + Logout", tc_07_export_delete_and_logout),
        (
            "E2E-08",
            "Rol Docente + Reporte Consolidado RBAC",
            tc_08_docent_role_report_dashboard,
        ),
    ]

    results: List[Dict[str, Any]] = []
    suite_start = time.monotonic()

    with sync_playwright() as p:
        browser = getattr(p, BROWSER).launch(headless=True)
        browser_ver = browser.version
        context = browser.new_context(
            viewport={"width": 1366, "height": 860},
            accept_downloads=True,
        )
        page = context.new_page()

        for tc_id, name, fn in tests:
            t0 = time.monotonic()
            try:
                out = fn(page)
                elapsed = round(time.monotonic() - t0, 3)
                results.append(
                    {
                        "test_id": tc_id,
                        "name": name,
                        "status": "PASS",
                        "time_sec": elapsed,
                        "details": out["details"],
                        "screenshot": out["screenshot"],
                    }
                )
                print(f"[PASS] {tc_id}: {name} ({elapsed:.2f}s)")
            except Exception as exc:
                elapsed = round(time.monotonic() - t0, 3)
                fail_shot = ""
                try:
                    fail_shot = _shot(page, f"fail_{tc_id.lower()}.png")
                except Exception:
                    pass
                results.append(
                    {
                        "test_id": tc_id,
                        "name": name,
                        "status": "FAIL",
                        "time_sec": elapsed,
                        "details": f"{type(exc).__name__}: {exc}",
                        "screenshot": fail_shot,
                    }
                )
                print(f"[FAIL] {tc_id}: {name} -> {exc}")

        browser.close()

    total_sec = round(time.monotonic() - suite_start, 3)
    passed = sum(1 for r in results if r["status"] == "PASS")
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": BASE_URL,
        "browser": f"{BROWSER} {browser_ver} (Playwright)",
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "pass_rate_pct": round((passed / len(results)) * 100.0, 2),
        "total_time_sec": total_sec,
        "results": results,
    }
    json_path = OUT_DIR / "e2e_report.json"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Generar HTML consolidado sobrio
    rows_html = "\n".join(
        f"<tr><td>{r['test_id']}</td><td>{r['name']}</td>"
        f"<td class='{r['status'].lower()}'>{r['status']}</td>"
        f"<td>{r['time_sec']:.2f} s</td><td>{r['details']}</td></tr>"
        for r in results
    )
    html = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><title>Reporte E2E G09 - Sistema Inti UNSA</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:28px;color:#111827;background:#fff}}
h1{{color:#1E3A5F;font-size:20px;margin-bottom:4px}}
p.meta{{color:#475569;font-size:13px;margin-top:0}}
table{{width:100%;border-collapse:collapse;margin-top:16px;font-size:13px}}
th,td{{border:1px solid #CBD5E1;padding:8px 10px;text-align:left}}
th{{background:#1E3A5F;color:#fff}}
tr:nth-child(even){{background:#F8FAFC}}
td.pass{{color:#065F46;font-weight:700}}
td.fail{{color:#991B1B;font-weight:700}}
</style></head>
<body>
<h1>Reporte de Pruebas Funcionales Automatizadas E2E (G09) — Sistema Inti</h1>
<p class="meta">Navegador: {summary['browser']} | Exitosos: {passed}/{len(results)}
({summary['pass_rate_pct']}%) | Duración: {total_sec:.2f} s | URL: {BASE_URL}</p>
<table><thead><tr><th>ID</th><th>Escenario</th><th>Estado</th>
<th>Tiempo</th><th>Evidencia</th></tr></thead>
<tbody>{rows_html}</tbody></table>
</body></html>"""
    (OUT_DIR / "e2e_report.html").write_text(html, encoding="utf-8")
    rate = summary["pass_rate_pct"]
    print(f"RESUMEN E2E: {passed}/{len(results)} PASS ({rate}%) en {total_sec:.2f}s")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
