/**
 * Inti legal workspace controller.
 * Conversation UI with streamed answers (SSE), reasoning steps, grouped history,
 * sources panel, feedback (HU-11), Markdown export (HU-10) and statute filter (HU-12).
 */
import { ApiClient, ApiError } from './api-client.js';
import { AuthSession } from './auth-session.js';
import { renderAnswerWithCitations } from './citation-renderer.js';
import { Icons } from './icons.js';

const STATUTE_LABELS = {
  CODIGO_CIVIL_1984: 'Código Civil',
  CODIGO_PENAL_1991: 'Código Penal',
  CONSTITUCION_1993: 'Constitución',
  CODIGO_PROCESAL_CIVIL: 'Código Procesal Civil'
};

const SUGGESTIONS = [
  { tag: 'Código Civil', text: '¿Qué puedo hacer si mi vecino construyó sobre mi terreno?' },
  { tag: 'Código Civil', text: '¿Cuánto tiempo se necesita para adquirir un inmueble por prescripción?' },
  { tag: 'Código Penal', text: '¿Qué pena corresponde al delito de estafa agravada?' },
  { tag: 'Constitución', text: '¿Qué derechos fundamentales reconoce la Constitución a toda persona?' }
];

const ROLE_LABELS = {
  student: 'Estudiante',
  docent: 'Docente',
  faculty: 'Personal académico',
  admin: 'Administrador'
};

const MOBILE_BREAKPOINT = 860;

const state = {
  user: null,
  token: null,
  sessions: [],
  activeSessionId: null,
  activeLogs: [],
  isSubmitting: false,
  search: '',
  pendingDeleteId: null
};

const $ = (id) => document.getElementById(id);
const dom = {
  sidebar: $('sidebar'),
  backdrop: $('backdrop'),
  sessionsList: $('sessions-list'),
  sessionSearch: $('session-search'),
  btnNewSession: $('btn-new-session'),
  btnOpenSidebar: $('btn-open-sidebar'),
  btnCloseSidebar: $('btn-close-sidebar'),
  btnAccount: $('btn-account'),
  accountMenu: $('account-menu'),
  userAvatar: $('user-avatar'),
  userName: $('user-display-name'),
  userRole: $('user-display-role'),
  userEmail: $('sidebar-user-email'),
  btnOpenReports: $('btn-open-reports'),
  btnLogout: $('btn-logout'),
  title: $('research-title'),
  btnExport: $('btn-export-session'),
  btnToggleSources: $('btn-toggle-sources'),
  thread: $('conversation-thread'),
  form: $('query-form'),
  input: $('legal-query-input'),
  statute: $('statute-filter'),
  btnSend: $('btn-submit-query'),
  sources: $('sources-panel'),
  sourcesBody: $('inspector-body'),
  btnCloseSources: $('btn-close-sources'),
  reportsDialog: $('reports-dialog'),
  reportsGrid: $('reports-grid'),
  btnCloseReports: $('btn-close-reports'),
  toasts: $('toast-region')
};

/* ------------------------------------------------------------------------ */
/* Helpers                                                                   */
/* ------------------------------------------------------------------------ */

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const span = el('span');
  span.setAttribute('aria-hidden', 'true');
  span.innerHTML = Icons[name] || '';
  return span;
}

function iconButton(name, label, onClick) {
  const btn = el('button', 'icon-btn');
  btn.type = 'button';
  btn.setAttribute('aria-label', label);
  btn.dataset.tooltip = label;
  btn.appendChild(icon(name));
  if (onClick) btn.addEventListener('click', onClick);
  return btn;
}

function hydrateIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach((node) => {
    const key = node.getAttribute('data-icon');
    if (Icons[key] && !node.firstElementChild) node.innerHTML = Icons[key];
  });
}

function toast(message, type = 'info') {
  const node = el('div', `toast${type === 'error' ? ' is-error' : ''}`, message);
  dom.toasts.appendChild(node);
  setTimeout(() => node.remove(), 3200);
}

function statuteLabel(code) {
  return STATUTE_LABELS[code] || 'Código Civil';
}

function citationLabel(cit) {
  return `${statuteLabel(cit.statute_code)}, Art. ${cit.article_number_raw || cit.article_number}`;
}

function isMobile() {
  return window.innerWidth <= MOBILE_BREAKPOINT;
}

function nearBottom() {
  const t = dom.thread;
  return t.scrollHeight - t.scrollTop - t.clientHeight < 140;
}

function scrollToBottom(force = false) {
  if (force || nearBottom()) dom.thread.scrollTop = dom.thread.scrollHeight;
}

function handleAuthError(err) {
  if (err instanceof ApiError && err.status === 401) {
    AuthSession.clearSession();
    window.location.replace('index.html');
    return true;
  }
  return false;
}

/* ------------------------------------------------------------------------ */
/* Sidebar and history                                                       */
/* ------------------------------------------------------------------------ */

function groupLabel(iso) {
  if (!iso) return 'Anteriores';
  const date = new Date(iso);
  const today = new Date();
  const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diffDays = Math.round((startOfDay(today) - startOfDay(date)) / 86400000);
  if (diffDays <= 0) return 'Hoy';
  if (diffDays === 1) return 'Ayer';
  if (diffDays < 7) return 'Últimos 7 días';
  if (diffDays < 30) return 'Últimos 30 días';
  return 'Anteriores';
}

function renderSessions() {
  const list = dom.sessionsList;
  list.textContent = '';
  const query = state.search.trim().toLowerCase();
  const sessions = state.sessions.filter((s) =>
    !query || String(s.session_title || '').toLowerCase().includes(query)
  );

  if (!sessions.length) {
    list.appendChild(
      el('p', 'sessions-empty', query ? 'Sin resultados para su búsqueda.' : 'Sus consultas aparecerán aquí.')
    );
    return;
  }

  let currentGroup = null;
  for (const session of sessions) {
    const group = groupLabel(session.last_active_at || session.created_at);
    if (group !== currentGroup) {
      list.appendChild(el('div', 'session-group-label', group));
      currentGroup = group;
    }

    const row = el('div', `session-row${session.id === state.activeSessionId ? ' is-active' : ''}`);

    if (state.pendingDeleteId === session.id) {
      const confirm = el('div', 'session-confirm');
      confirm.appendChild(el('span', '', '¿Eliminar esta consulta?'));
      const yes = el('button', 'confirm-yes', 'Eliminar');
      yes.type = 'button';
      yes.addEventListener('click', () => deleteSession(session.id));
      const no = el('button', 'confirm-no', 'Cancelar');
      no.type = 'button';
      no.addEventListener('click', () => {
        state.pendingDeleteId = null;
        renderSessions();
      });
      confirm.append(yes, no);
      row.appendChild(confirm);
      list.appendChild(row);
      continue;
    }

    const item = el('button', 'session-item', session.session_title || 'Consulta sin título');
    item.type = 'button';
    item.title = session.session_title || '';
    item.setAttribute('aria-current', session.id === state.activeSessionId ? 'page' : 'false');
    item.addEventListener('click', () => {
      selectSession(session.id);
      if (isMobile()) closeSidebar();
    });

    const del = iconButton('trash', 'Eliminar consulta', (event) => {
      event.stopPropagation();
      state.pendingDeleteId = session.id;
      renderSessions();
    });
    del.classList.add('session-delete');
    delete del.dataset.tooltip;

    row.append(item, del);
    list.appendChild(row);
  }
}

function renderSessionsSkeleton() {
  dom.sessionsList.textContent = '';
  for (let i = 0; i < 6; i += 1) dom.sessionsList.appendChild(el('div', 'skeleton'));
}

async function loadSessions({ silent = false } = {}) {
  if (!silent) renderSessionsSkeleton();
  try {
    state.sessions = await ApiClient.listSessions(state.token);
    renderSessions();
  } catch (err) {
    if (handleAuthError(err)) return;
    dom.sessionsList.textContent = '';
    dom.sessionsList.appendChild(el('p', 'sessions-empty', 'No se pudo cargar el historial.'));
  }
}

async function deleteSession(sessionId) {
  state.pendingDeleteId = null;
  try {
    await ApiClient.deleteSession(state.token, sessionId);
    if (state.activeSessionId === sessionId) startNewSession();
    state.sessions = state.sessions.filter((s) => s.id !== sessionId);
    renderSessions();
    toast('Consulta eliminada');
  } catch (err) {
    if (handleAuthError(err)) return;
    toast(err.message || 'No se pudo eliminar la consulta', 'error');
    renderSessions();
  }
}

function openSidebar() {
  dom.sidebar.classList.add('is-open');
  dom.backdrop.hidden = false;
  dom.btnOpenSidebar.setAttribute('aria-expanded', 'true');
}

function closeSidebar() {
  dom.sidebar.classList.remove('is-open');
  if (dom.sources.hidden || !isMobile()) dom.backdrop.hidden = true;
  dom.btnOpenSidebar.setAttribute('aria-expanded', 'false');
}

/* ------------------------------------------------------------------------ */
/* Sources panel                                                             */
/* ------------------------------------------------------------------------ */

let currentSources = [];

function renderSources(citations, highlightId = null) {
  currentSources = citations || [];
  dom.sourcesBody.textContent = '';

  if (!currentSources.length) {
    dom.sourcesBody.appendChild(
      el('p', 'sources-empty', 'Las fuentes de cada respuesta aparecerán aquí. Pulse una cita para ver el texto del artículo.')
    );
    return;
  }

  for (const cit of currentSources) {
    const card = el('article', 'source-card');
    card.dataset.chunkId = cit.chunk_id;
    if (highlightId && cit.chunk_id === highlightId) card.classList.add('is-highlighted');

    const head = el('div', 'source-card-head');
    head.appendChild(el('span', 'source-card-title', citationLabel(cit)));
    const score = typeof cit.semantic_similarity === 'number' ? cit.semantic_similarity : cit.similarity_score;
    if (typeof score === 'number' && score > 0) {
      head.appendChild(el('span', 'source-card-score', `${Math.round(score * 100)}% similitud`));
    }
    card.appendChild(head);

    if (cit.statutory_hierarchy) card.appendChild(el('div', 'source-card-path', cit.statutory_hierarchy));
    if (cit.raw_content) card.appendChild(el('p', 'source-card-text', cit.raw_content));

    if (cit.official_spij_url) {
      const link = el('a', 'source-card-link');
      link.href = cit.official_spij_url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.append('Ver en el SPIJ', icon('external'));
      card.appendChild(link);
    }
    dom.sourcesBody.appendChild(card);
  }

  if (highlightId) {
    const target = dom.sourcesBody.querySelector(`[data-chunk-id="${highlightId}"]`);
    target?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
}

function openSources(citations, highlightId = null) {
  if (citations) renderSources(citations, highlightId);
  dom.sources.hidden = false;
  dom.btnToggleSources.classList.add('is-active');
  dom.btnToggleSources.setAttribute('aria-expanded', 'true');
  if (window.innerWidth <= 1180) dom.backdrop.hidden = false;
}

function closeSources() {
  dom.sources.hidden = true;
  dom.btnToggleSources.classList.remove('is-active');
  dom.btnToggleSources.setAttribute('aria-expanded', 'false');
  if (!dom.sidebar.classList.contains('is-open')) dom.backdrop.hidden = true;
}

/* ------------------------------------------------------------------------ */
/* Conversation rendering                                                    */
/* ------------------------------------------------------------------------ */

function greeting() {
  const hour = new Date().getHours();
  const base = hour < 12 ? 'Buenos días' : hour < 19 ? 'Buenas tardes' : 'Buenas noches';
  const first = (state.user?.full_name || '').split(' ')[0];
  return first ? `${base}, ${first}` : base;
}

function renderWelcome() {
  dom.thread.textContent = '';
  const wrap = el('section', 'welcome');
  wrap.appendChild(el('h2', 'welcome-title', greeting()));
  wrap.appendChild(
    el('p', 'welcome-sub', 'Formule su consulta en lenguaje natural. Inti responde con los artículos que la respaldan.')
  );
  const grid = el('div', 'suggestions');
  for (const s of SUGGESTIONS) {
    const btn = el('button', 'suggestion');
    btn.type = 'button';
    btn.append(el('span', 'suggestion-tag', s.tag), el('span', 'suggestion-text', s.text));
    btn.addEventListener('click', () => {
      dom.input.value = s.text;
      autosize();
      submitQuery();
    });
    grid.appendChild(btn);
  }
  wrap.appendChild(grid);
  dom.thread.appendChild(wrap);
}

function isGroundedTurn(turn) {
  return turn.model_used !== 'smalltalk-guardrail' && Boolean(turn.citations && turn.citations.length);
}

function buildAnswer(container, text, citations) {
  container.textContent = '';
  renderAnswerWithCitations(container, text, citations, (cit) =>
    openSources(citations, cit.chunk_id)
  );
}

function buildTurnFooter(body, turn) {
  const citations = turn.citations || [];

  if (citations.length) {
    const row = el('div', 'sources-row');
    for (const cit of citations) {
      const chip = el('button', 'source-chip');
      chip.type = 'button';
      chip.append(icon('book'), citationLabel(cit));
      chip.addEventListener('click', () => openSources(citations, cit.chunk_id));
      row.appendChild(chip);
    }
    body.appendChild(row);
  }

  const actions = el('div', 'turn-actions');
  actions.appendChild(
    iconButton('copy', 'Copiar respuesta', async () => {
      try {
        await navigator.clipboard.writeText(turn.assistant_response || '');
        toast('Respuesta copiada');
      } catch {
        toast('No se pudo copiar', 'error');
      }
    })
  );

  if (turn.id && turn.model_used !== 'smalltalk-guardrail') {
    const up = iconButton('thumbsUp', 'Respuesta útil');
    const down = iconButton('thumbsDown', 'Respuesta inexacta');
    up.addEventListener('click', () => sendFeedback(turn.id, 'useful', up, down));
    down.addEventListener('click', () => sendFeedback(turn.id, 'inaccurate', down, up));
    actions.append(up, down);
  }

  if (turn.response_latency_ms) {
    actions.appendChild(el('span', 'turn-meta', `${(turn.response_latency_ms / 1000).toFixed(1)} s`));
  }

  if (turn.model_used !== 'smalltalk-guardrail') {
    const grounded = isGroundedTurn(turn);
    const pill = el('span', `status-pill ${grounded ? 'is-grounded' : 'is-refusal'}`);
    if (grounded) pill.appendChild(icon('checkCircle'));
    pill.append(grounded ? 'Respaldado por el corpus' : 'Sin respaldo suficiente');
    actions.appendChild(pill);
  }

  body.appendChild(actions);
}

function buildTurn(turn) {
  const wrap = el('article', 'turn');
  wrap.appendChild(el('div', 'msg-user', turn.user_query));

  const assistant = el('div', 'msg-assistant');
  const mark = el('span', 'assistant-mark');
  mark.appendChild(icon('scale'));
  const body = el('div', 'assistant-body');
  const answer = el('div', 'answer');
  buildAnswer(answer, turn.assistant_response || '', turn.citations || []);
  body.appendChild(answer);
  buildTurnFooter(body, turn);

  assistant.append(mark, body);
  wrap.appendChild(assistant);
  return wrap;
}

function renderThread() {
  if (!state.activeLogs.length) {
    renderWelcome();
    return;
  }
  dom.thread.textContent = '';
  for (const turn of state.activeLogs) dom.thread.appendChild(buildTurn(turn));
  scrollToBottom(true);
}

/* Thinking block ---------------------------------------------------------- */

function createThinking() {
  const details = el('details', 'thinking');
  details.open = true;
  const summary = el('summary', 'thinking-summary');
  const label = el('span', 'shimmer-text', 'Pensando…');
  const chev = el('span', 'chev');
  chev.appendChild(icon('chevronDown'));
  summary.append(label, chev);
  const steps = el('ol', 'thinking-steps');
  details.append(summary, steps);

  const started = performance.now();
  let active = null;

  function completeActive() {
    if (!active) return;
    active.classList.remove('is-active');
    active.querySelector('.step-dot').innerHTML = Icons.check || '';
    active = null;
  }

  return {
    node: details,
    step(event) {
      completeActive();
      const li = el('li', 'thinking-step is-active');
      const dot = el('span', 'step-dot');
      const text = el('div', '', event.label);
      if (event.detail) text.appendChild(el('span', 'step-detail', event.detail));
      if (event.articles && event.articles.length) {
        const chips = el('div', 'step-chips');
        for (const a of event.articles.slice(0, 12)) chips.appendChild(el('span', 'step-chip', a));
        text.appendChild(chips);
      }
      li.append(dot, text);
      steps.appendChild(li);
      active = event.stage === 'retrieved' ? null : li;
      if (event.stage === 'retrieved') {
        li.classList.remove('is-active');
        dot.innerHTML = Icons.check || '';
      }
    },
    finish() {
      completeActive();
      const seconds = ((performance.now() - started) / 1000).toFixed(1);
      const count = steps.children.length;
      label.className = '';
      label.textContent = `Razonamiento · ${count} ${count === 1 ? 'paso' : 'pasos'} · ${seconds} s`;
      details.open = false;
    }
  };
}

/* ------------------------------------------------------------------------ */
/* Query submission (streaming)                                              */
/* ------------------------------------------------------------------------ */

function setBusy(busy) {
  state.isSubmitting = busy;
  dom.btnSend.classList.toggle('is-busy', busy);
  updateSendState();
}

function updateSendState() {
  dom.btnSend.disabled = state.isSubmitting || dom.input.value.trim().length < 2;
}

function autosize() {
  dom.input.style.height = 'auto';
  dom.input.style.height = `${Math.min(dom.input.scrollHeight, 220)}px`;
  updateSendState();
}

async function submitQuery() {
  const query = dom.input.value.trim();
  if (state.isSubmitting || query.length < 2) return;

  if (!state.activeLogs.length) dom.thread.textContent = '';
  dom.input.value = '';
  autosize();
  setBusy(true);

  const wrap = el('article', 'turn');
  wrap.appendChild(el('div', 'msg-user', query));
  const assistant = el('div', 'msg-assistant');
  const mark = el('span', 'assistant-mark');
  mark.appendChild(icon('scale'));
  const body = el('div', 'assistant-body');
  const thinking = createThinking();
  const answer = el('div', 'answer');
  body.append(thinking.node, answer);
  assistant.append(mark, body);
  wrap.appendChild(assistant);
  dom.thread.appendChild(wrap);
  scrollToBottom(true);

  let streamed = '';
  let renderQueued = false;
  let finalResult = null;
  let errorDetail = null;

  const flushRender = () => {
    renderQueued = false;
    buildAnswer(answer, streamed, []);
    scrollToBottom();
  };

  try {
    await ApiClient.streamQuery(
      state.token,
      { query, sessionId: state.activeSessionId, statuteCode: dom.statute.value || null },
      (event) => {
        if (event.type === 'status') {
          thinking.step(event);
          scrollToBottom();
        } else if (event.type === 'token') {
          if (!streamed) {
            thinking.finish();
            answer.classList.add('is-streaming');
          }
          streamed += event.text;
          if (!renderQueued) {
            renderQueued = true;
            requestAnimationFrame(flushRender);
          }
        } else if (event.type === 'final') {
          finalResult = event.data;
        } else if (event.type === 'error') {
          errorDetail = event;
        }
      }
    );
  } catch (err) {
    if (handleAuthError(err)) return;
    errorDetail = { detail: err.message };
  }

  thinking.finish();
  answer.classList.remove('is-streaming');

  if (errorDetail || !finalResult) {
    if (errorDetail?.status === 401) {
      handleAuthError(new ApiError(401));
      return;
    }
    if (!streamed) thinking.node.remove();
    answer.textContent = '';
    answer.appendChild(
      el('div', 'answer-error', errorDetail?.detail || 'No se pudo completar la consulta. Inténtelo de nuevo.')
    );
    setBusy(false);
    dom.input.value = query;
    autosize();
    return;
  }

  if (finalResult.model_used === 'smalltalk-guardrail') thinking.node.remove();

  const turn = {
    id: finalResult.query_log_id,
    session_id: finalResult.session_id,
    user_query: finalResult.query,
    assistant_response: finalResult.answer,
    response_latency_ms: finalResult.response_latency_ms,
    model_used: finalResult.model_used,
    citations: finalResult.citations || []
  };
  buildAnswer(answer, turn.assistant_response, turn.citations);
  buildTurnFooter(body, turn);

  const isNewSession = state.activeSessionId !== finalResult.session_id;
  state.activeSessionId = finalResult.session_id;
  state.activeLogs.push(turn);
  dom.btnExport.disabled = false;
  if (turn.citations.length && !dom.sources.hidden) renderSources(turn.citations);
  scrollToBottom();
  setBusy(false);
  dom.input.focus();

  await loadSessions({ silent: true });
  if (isNewSession) {
    const session = state.sessions.find((s) => s.id === state.activeSessionId);
    if (session) dom.title.textContent = session.session_title;
  }
}

async function sendFeedback(queryLogId, rating, activeBtn, otherBtn) {
  try {
    await ApiClient.submitFeedback(state.token, queryLogId, { rating });
    activeBtn.classList.add('is-selected');
    otherBtn.classList.remove('is-selected');
    toast(rating === 'useful' ? 'Gracias por su valoración' : 'Respuesta marcada para revisión');
  } catch (err) {
    if (handleAuthError(err)) return;
    toast(err.message || 'No se pudo registrar la valoración', 'error');
  }
}

/* ------------------------------------------------------------------------ */
/* Sessions                                                                  */
/* ------------------------------------------------------------------------ */

async function selectSession(sessionId) {
  if (state.isSubmitting) return;
  state.activeSessionId = sessionId;
  state.pendingDeleteId = null;
  renderSessions();
  dom.thread.textContent = '';
  for (let i = 0; i < 3; i += 1) dom.thread.appendChild(el('div', 'skeleton'));

  try {
    const detail = await ApiClient.getSession(state.token, sessionId);
    state.activeLogs = detail.logs || [];
    dom.title.textContent = detail.session_title || 'Consulta';
    dom.btnExport.disabled = !state.activeLogs.length;
    renderThread();
    const last = [...state.activeLogs].reverse().find((l) => l.citations && l.citations.length);
    renderSources(last ? last.citations : []);
  } catch (err) {
    if (handleAuthError(err)) return;
    toast(err.message || 'No se pudo abrir la consulta', 'error');
    startNewSession();
  }
}

function startNewSession() {
  if (state.isSubmitting) return;
  state.activeSessionId = null;
  state.activeLogs = [];
  dom.title.textContent = 'Nueva consulta';
  dom.btnExport.disabled = true;
  renderSessions();
  renderWelcome();
  renderSources([]);
  if (isMobile()) closeSidebar();
  dom.input.focus();
}

/* ------------------------------------------------------------------------ */
/* Export and reports                                                        */
/* ------------------------------------------------------------------------ */

function exportMarkdown() {
  if (!state.activeLogs.length) return;
  const title = dom.title.textContent || 'Consulta jurídica';
  const lines = [`# ${title}`, '', `Exportado: ${new Date().toLocaleString('es-PE')}`, ''];
  for (const [idx, turn] of state.activeLogs.entries()) {
    lines.push(`## ${idx + 1}. ${turn.user_query}`, '', turn.assistant_response || '', '');
    if (turn.citations && turn.citations.length) {
      lines.push('**Fuentes**', '');
      for (const cit of turn.citations) {
        const url = cit.official_spij_url ? ` — ${cit.official_spij_url}` : '';
        lines.push(`- ${citationLabel(cit)} (${cit.statutory_hierarchy || 'Norma'})${url}`);
      }
      lines.push('');
    }
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = el('a');
  a.href = url;
  a.download = `inti-${state.activeSessionId || 'consulta'}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  toast('Conversación exportada');
}

async function openReports() {
  dom.accountMenu.hidden = true;
  dom.reportsGrid.textContent = '';
  for (let i = 0; i < 4; i += 1) dom.reportsGrid.appendChild(el('div', 'skeleton'));
  dom.reportsDialog.showModal();
  try {
    const r = await ApiClient.getConsolidatedReport(state.token);
    dom.reportsGrid.textContent = '';
    const kpis = [
      ['Sesiones', String(r.total_sessions)],
      ['Consultas', String(r.total_queries)],
      ['Latencia media', `${(r.avg_latency_ms / 1000).toFixed(1)} s`],
      ['Satisfacción', `${r.satisfaction_rate_pct}%`],
      ['Valoraciones', `${r.useful_feedback} / ${r.total_feedback}`]
    ];
    for (const [label, value] of kpis) {
      const card = el('div', 'kpi');
      card.append(el('span', 'kpi-label', label), el('strong', 'kpi-value', value));
      dom.reportsGrid.appendChild(card);
    }
  } catch (err) {
    dom.reportsDialog.close();
    if (handleAuthError(err)) return;
    toast(err.message || 'Acceso restringido al reporte', 'error');
  }
}

/* ------------------------------------------------------------------------ */
/* Init                                                                      */
/* ------------------------------------------------------------------------ */

function initUser() {
  const user = state.user;
  if (!user) return;
  const name = user.full_name || user.email.split('@')[0];
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join('');
  dom.userAvatar.textContent = initials || 'U';
  dom.userName.textContent = name;
  dom.userRole.textContent = ROLE_LABELS[user.role] || 'Miembro UNSA';
  dom.userEmail.textContent = user.email;
  dom.btnOpenReports.hidden = !['docent', 'admin'].includes(String(user.role || '').toLowerCase());
}

function bindEvents() {
  dom.form.addEventListener('submit', (event) => {
    event.preventDefault();
    submitQuery();
  });
  dom.input.addEventListener('input', autosize);
  dom.input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      submitQuery();
    }
  });

  dom.btnNewSession.addEventListener('click', startNewSession);
  dom.sessionSearch.addEventListener('input', () => {
    state.search = dom.sessionSearch.value;
    renderSessions();
  });

  dom.btnOpenSidebar.addEventListener('click', openSidebar);
  dom.btnCloseSidebar.addEventListener('click', closeSidebar);
  dom.backdrop.addEventListener('click', () => {
    closeSidebar();
    closeSources();
  });

  dom.btnToggleSources.addEventListener('click', () => {
    if (dom.sources.hidden) openSources(currentSources);
    else closeSources();
  });
  dom.btnCloseSources.addEventListener('click', closeSources);
  dom.btnExport.addEventListener('click', exportMarkdown);

  dom.btnAccount.addEventListener('click', (event) => {
    event.stopPropagation();
    const open = dom.accountMenu.hidden;
    dom.accountMenu.hidden = !open;
    dom.btnAccount.setAttribute('aria-expanded', String(open));
  });
  document.addEventListener('click', (event) => {
    if (!dom.accountMenu.hidden && !dom.accountMenu.contains(event.target)) {
      dom.accountMenu.hidden = true;
      dom.btnAccount.setAttribute('aria-expanded', 'false');
    }
  });
  dom.btnOpenReports.addEventListener('click', openReports);
  dom.btnCloseReports.addEventListener('click', () => dom.reportsDialog.close());
  dom.btnLogout.addEventListener('click', () => {
    AuthSession.clearSession();
    window.location.replace('index.html');
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeSidebar();
      closeSources();
      dom.accountMenu.hidden = true;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      dom.sessionSearch.focus();
    }
  });
}

function init() {
  if (!AuthSession.isAuthenticated()) {
    window.location.replace('index.html');
    return;
  }
  state.user = AuthSession.getUser();
  state.token = AuthSession.getToken();

  hydrateIcons();
  initUser();
  bindEvents();
  renderWelcome();
  renderSources([]);
  autosize();
  loadSessions();
  dom.input.focus();
}

init();
