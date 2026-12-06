/**
 * Centralized API Client for AgentGuard Dashboard.
 * Automatically injects Firebase ID tokens when available and retries 429/503 responses.
 */

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export class ApiClient {
  constructor(baseUrl = 'http://localhost:8001') {
    this.baseUrl = baseUrl.replace(/\/$/, '');
    this.tokenProvider = null;
    this.defaultHeaders = {};
  }

  setTokenProvider(fn) {
    this.tokenProvider = fn;
  }

  setDefaultHeaders(headers) {
    this.defaultHeaders = { ...headers };
  }

  async request(path, options = {}, retries = 2) {
    const url = path.startsWith('http') ? path : `${this.baseUrl}${path}`;
    const headers = {
      ...this.defaultHeaders,
      ...(options.headers || {}),
    };

    if (this.tokenProvider && !headers.Authorization) {
      try {
        const token = await this.tokenProvider();
        if (token) {
          headers.Authorization = `Bearer ${token}`;
        }
      } catch {
        // ignore token fetch error for unauthenticated/demo routes
      }
    }

    let attempt = 0;
    while (true) {
      const response = await fetch(url, { ...options, headers });
      if ((response.status === 429 || response.status === 503) && attempt < retries) {
        const retryAfter = Number(response.headers.get('Retry-After') || 0);
        const delayMs = retryAfter > 0 ? retryAfter * 1000 : 250 * 2 ** attempt;
        await sleep(delayMs);
        attempt += 1;
        continue;
      }
      return response;
    }
  }

  async getJson(path, options = {}) {
    const res = await this.request(path, { ...options, method: 'GET' });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  }

  async postJson(path, body = {}, options = {}) {
    const res = await this.request(path, {
      ...options,
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  }
}

export const guardApiClient = new ApiClient(
  import.meta.env?.VITE_GUARD_API_URL || 'http://localhost:8001'
);
export const demoApiClient = new ApiClient(
  import.meta.env?.VITE_DEMO_API_URL || 'http://localhost:8004'
);

