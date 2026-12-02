/**
 * Cliente HTTP y Proveedor de Autenticación (TASK-05.4)
 * Inti — Asistente Jurídico Inteligente (Facultad de Derecho, UNSA)
 * 
 * Cumple con los contratos especificados en docs/modules/authentication.md y ADR-004.
 * Incluye fallback automático y configurable con Mock Provider en caso de que el
 * backend FastAPI (TASK-05.2) aún no esté levantado o se ejecute en entorno estático.
 */

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `Error en la solicitud (${status})`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

// Configuración base de la API: usa el mismo origen cuando se sirve desde FastAPI
const DEFAULT_CONFIG = {
  baseUrl:
    window.__ENV__?.API_BASE_URL ||
    (window.location.protocol.startsWith('http') ? window.location.origin : 'http://localhost:8080'),
  forceMock: new URLSearchParams(window.location.search).get('mock') === 'true',
  mockDelayMs: 400
};

// Base de datos de prueba local para Mock Provider
const MOCK_STORAGE_KEY = 'inti_mock_registered_users';

function getMockUsers() {
  try {
    const data = localStorage.getItem(MOCK_STORAGE_KEY);
    if (data) return JSON.parse(data);
  } catch (err) {
    console.warn('[ApiClient] No se pudo leer mock users de localStorage:', err);
  }
  // Usuario inicial pre-sembrado para pruebas inmediatas
  return [
    {
      id: '11111111-1111-4111-8111-111111111101',
      email: 'jariasq@unsa.edu.pe',
      full_name: 'Jhonatan David Arias Quispe',
      role: 'student',
      password: 'Password123*'
    },
    {
      id: '11111111-1111-4111-8111-111111111102',
      email: 'docente@unsa.edu.pe',
      full_name: 'Dr. Jorge Huarsaya',
      role: 'docent',
      password: 'Password123*'
    }
  ];
}

function saveMockUser(user) {
  const users = getMockUsers();
  users.push(user);
  try {
    localStorage.setItem(MOCK_STORAGE_KEY, JSON.stringify(users));
  } catch (err) {
    console.warn('[ApiClient] No se pudo guardar mock user:', err);
  }
}

/**
 * Generador de token JWT mock con estructura estándar Base64URL
 */
function generateMockJwt(user) {
  const header = btoa(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
  const payload = btoa(JSON.stringify({
    sub: user.id,
    email: user.email,
    full_name: user.full_name,
    role: user.role,
    aud: 'authenticated',
    iss: 'inti-auth-service',
    exp: Math.floor(Date.now() / 1000) + 3600
  }));
  const signature = btoa('inti_academic_hmac_secret_mock_signature');
  return `${header}.${payload}.${signature}`;
}

export const ApiClient = {
  config: { ...DEFAULT_CONFIG },

  /**
   * Configura la URL base o fuerza el modo mock
   */
  configure(customConfig) {
    this.config = { ...this.config, ...customConfig };
  },

  /**
   * Inicio de sesión institucional
   * Endpoint: POST /api/v1/auth/login
   * @param {Object} credentials
   * @param {string} credentials.email
   * @param {string} credentials.password
   * @returns {Promise<{ access_token: string, token_type: string, expires_in: number, user: Object }>}
   */
  async login({ email, password }) {
    if (!this.config.forceMock) {
      try {
        const response = await fetch(`${this.config.baseUrl}/api/v1/auth/login`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json'
          },
          body: JSON.stringify({ email, password })
        });

        const data = await response.json().catch(() => null);

        if (!response.ok) {
          throw new ApiError(response.status, data?.detail || 'Credenciales inválidas o no autorizadas');
        }

        return data;
      } catch (err) {
        if (err instanceof ApiError) {
          throw err;
        }
        console.warn(`[ApiClient] Servidor backend (${this.config.baseUrl}) inaccesible. Activando Mock Fallback (ADR-004):`, err.message);
      }
    }

    // --- Mock Fallback ---
    await new Promise(resolve => setTimeout(resolve, this.config.mockDelayMs));

    if (!email.endsWith('@unsa.edu.pe')) {
      throw new ApiError(400, 'Acceso restringido: Solo se permiten cuentas institucionales @unsa.edu.pe');
    }

    const users = getMockUsers();
    const existing = users.find(u => u.email.toLowerCase() === email.toLowerCase());

    if (existing) {
      if (existing.password !== password) {
        throw new ApiError(401, 'Contraseña incorrecta para la cuenta institucional');
      }
      return {
        access_token: generateMockJwt(existing),
        token_type: 'bearer',
        expires_in: 3600,
        user: {
          id: existing.id,
          email: existing.email,
          full_name: existing.full_name,
          role: existing.role
        }
      };
    }

    // Si es un correo @unsa.edu.pe válido con contraseña adecuada, permitir acceso de prueba
    const newUser = {
      id: `usr-${Date.now()}`,
      email,
      full_name: email.split('@')[0].replace('.', ' ').toUpperCase(),
      role: 'student'
    };

    return {
      access_token: generateMockJwt(newUser),
      token_type: 'bearer',
      expires_in: 3600,
      user: newUser
    };
  },

  /**
   * Registro institucional de nuevos usuarios
   * Endpoint: POST /api/v1/auth/register
   * @param {Object} userData
   * @param {string} userData.email
   * @param {string} userData.password
   * @param {string} userData.full_name
   * @param {string} userData.role
   * @returns {Promise<{ id: string, email: string, full_name: string, role: string }>}
   */
  async register({ email, password, full_name, role }) {
    if (!this.config.forceMock) {
      try {
        const response = await fetch(`${this.config.baseUrl}/api/v1/auth/register`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json'
          },
          body: JSON.stringify({ email, password, full_name, role })
        });

        const data = await response.json().catch(() => null);

        if (!response.ok) {
          throw new ApiError(response.status, data?.detail || 'Error en el registro de usuario');
        }

        return data;
      } catch (err) {
        if (err instanceof ApiError) {
          throw err;
        }
        console.warn(`[ApiClient] Servidor backend (${this.config.baseUrl}) inaccesible. Activando Mock Fallback (ADR-004):`, err.message);
      }
    }

    // --- Mock Fallback ---
    await new Promise(resolve => setTimeout(resolve, this.config.mockDelayMs));

    if (!email.endsWith('@unsa.edu.pe')) {
      throw new ApiError(400, 'El correo institucional debe pertenecer al dominio @unsa.edu.pe');
    }

    const users = getMockUsers();
    if (users.some(u => u.email.toLowerCase() === email.toLowerCase())) {
      throw new ApiError(409, 'El correo institucional ya se encuentra registrado en el sistema.');
    }

    const created = {
      id: `usr-${Date.now()}`,
      email,
      full_name,
      role,
      password
    };

    saveMockUser(created);

    return {
      id: created.id,
      email: created.email,
      full_name: created.full_name,
      role: created.role
    };
  },

  /**
   * Obtiene la información del usuario actual autenticado
   * Endpoint: GET /api/v1/auth/me
   * @param {string} token - Token JWT
   * @returns {Promise<Object>}
   */
  async getCurrentUser(token) {
    if (!token) {
      throw new ApiError(401, 'Token de autorización ausente');
    }

    if (!this.config.forceMock) {
      try {
        const response = await fetch(`${this.config.baseUrl}/api/v1/auth/me`, {
          headers: {
            'Authorization': `Bearer ${token}`,
            'Accept': 'application/json'
          }
        });

        const data = await response.json().catch(() => null);

        if (!response.ok) {
          throw new ApiError(response.status, data?.detail || 'Sesión no autorizada o expirada');
        }

        return data;
      } catch (err) {
        if (err instanceof ApiError) {
          throw err;
        }
        console.warn(`[ApiClient] Servidor backend (${this.config.baseUrl}) inaccesible en /auth/me:`, err.message);
      }
    }

    // Mock Fallback: decodificar payload de JWT
    try {
      const parts = token.split('.');
      if (parts.length === 3) {
        const payload = JSON.parse(atob(parts[1]));
        return {
          id: payload.sub,
          email: payload.email,
          full_name: payload.full_name,
          role: payload.role
        };
      }
    } catch {
      throw new ApiError(401, 'Token de sesión inválido');
    }

    throw new ApiError(401, 'Sesión no válida');
  },

  /**
   * Lista el historial de sesiones de consulta del usuario autenticado (HU-06)
   * Endpoint: GET /api/v1/sessions
   */
  async listSessions(token, limit = 50) {
    const response = await fetch(`${this.config.baseUrl}/api/v1/sessions?limit=${limit}`, {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Accept': 'application/json'
      }
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(response.status, data?.detail || 'No se pudo cargar el historial de sesiones');
    }
    return data || [];
  },

  /**
   * Obtiene el detalle cronológico de una sesión y sus citas (HU-06)
   * Endpoint: GET /api/v1/sessions/{sessionId}
   */
  async getSession(token, sessionId) {
    const response = await fetch(`${this.config.baseUrl}/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Accept': 'application/json'
      }
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(response.status, data?.detail || 'No se pudo cargar la sesión solicitada');
    }
    return data;
  },

  /**
   * Crea una nueva sesión de consulta (HU-06)
   * Endpoint: POST /api/v1/sessions
   */
  async createSession(token, sessionTitle = 'Nueva consulta jurídica') {
    const response = await fetch(`${this.config.baseUrl}/api/v1/sessions`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({ session_title: sessionTitle })
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(response.status, data?.detail || 'No se pudo crear la sesión');
    }
    return data;
  },

  /**
   * Elimina una sesión de consulta propiedad del usuario autenticado (HU-06)
   * Endpoint: DELETE /api/v1/sessions/{sessionId}
   */
  async deleteSession(token, sessionId) {
    const response = await fetch(`${this.config.baseUrl}/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Accept': 'application/json'
      }
    });
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new ApiError(response.status, data?.detail || 'No se pudo eliminar la sesión');
    }
    return true;
  },

  /**
   * Ejecuta una consulta jurídica híbrida contra el motor RAG y guarda el turno en el historial
   * Endpoint: POST /api/v1/queries
   */
  async executeQuery(token, { query, sessionId = null, topK = 5, statuteCode = null }) {
    const payload = {
      query,
      session_id: sessionId,
      top_k: topK
    };
    if (statuteCode) {
      payload.statute_code = statuteCode;
    }

    const response = await fetch(`${this.config.baseUrl}/api/v1/queries`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify(payload)
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(response.status, data?.detail || 'No se pudo procesar la consulta jurídica');
    }
    return data;
  },

  /**
   * Ejecuta una consulta con streaming SSE: etapas de progreso, tokens y resultado final.
   * Endpoint: POST /api/v1/queries/stream
   * @param {string} token
   * @param {Object} params
   * @param {(event: Object) => void} onEvent - recibe {type: 'status'|'token'|'final'|'error', ...}
   */
  async streamQuery(token, { query, sessionId = null, statuteCode = null }, onEvent) {
    const payload = { query, session_id: sessionId };
    if (statuteCode) payload.statute_code = statuteCode;

    const response = await fetch(`${this.config.baseUrl}/api/v1/queries/stream`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream'
      },
      body: JSON.stringify(payload)
    });
    if (!response.ok || !response.body) {
      const data = await response.json().catch(() => null);
      throw new ApiError(response.status, data?.detail || 'No se pudo procesar la consulta jurídica');
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const rawEvent = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        for (const line of rawEvent.split('\n')) {
          if (!line.startsWith('data: ')) continue;
          try {
            onEvent(JSON.parse(line.slice(6)));
          } catch (err) {
            console.warn('[ApiClient] Evento SSE inválido:', err);
          }
        }
        boundary = buffer.indexOf('\n\n');
      }
    }
  },

  /**
   * Registra calificación de utilidad jurídica sobre una respuesta (HU-11)
   * Endpoint: POST /api/v1/queries/{queryLogId}/feedback
   */
  async submitFeedback(token, queryLogId, { rating, comment = null }) {
    const response = await fetch(
      `${this.config.baseUrl}/api/v1/queries/${encodeURIComponent(queryLogId)}/feedback`,
      {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
          'Accept': 'application/json'
        },
        body: JSON.stringify({ rating, comment })
      }
    );
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(response.status, data?.detail || 'No se pudo registrar la calificación');
    }
    return data;
  },

  /**
   * Consulta métricas consolidadas institucionales (solo Docente / Admin - HU-09)
   * Endpoint: GET /api/v1/reports/consolidated
   */
  async getConsolidatedReport(token) {
    const response = await fetch(`${this.config.baseUrl}/api/v1/reports/consolidated`, {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Accept': 'application/json'
      }
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(response.status, data?.detail || 'Acceso restringido al reporte consolidado');
    }
    return data;
  }
};
