/* Centralized API client & SSE stream helper (preserves all backend contracts) */

import { clearSession, state } from './state.js';

export async function apiFetch(path, body = undefined, method = body !== undefined ? 'POST' : 'GET', opts = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const res = await fetch('/api/' + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal: opts.signal,
  });
  if (res.status === 401 && state.token && !opts.ignoreAuthRedirect) {
    clearSession();
    window.dispatchEvent(new CustomEvent('tg:auth-expired'));
    throw new Error('Your session has expired. Please sign in again.');
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const msg = typeof err.detail === 'string'
      ? err.detail
      : err.detail?.[0]?.msg || err.message || err.error || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return res;
}

export async function apiJson(path, body = undefined, method = undefined, opts = {}) {
  const r = await apiFetch(path, body, method, opts);
  return r.json();
}

export async function readSSE(response, onEvent, onAuthError) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = '';
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += value;
      const parts = buf.split('\n\n');
      buf = parts.pop() || '';
      for (const part of parts) {
        if (part.startsWith('event: auth_error')) {
          clearSession();
          if (onAuthError) onAuthError();
          else window.dispatchEvent(new CustomEvent('tg:auth-expired'));
          return;
        }
        if (part.startsWith('data: ')) {
          try {
            onEvent(JSON.parse(part.slice(6)));
          } catch {
            /* ignore malformed chunk */
          }
        }
      }
    }
  } finally {
    try { reader.releaseLock(); } catch {}
  }
}

export async function fetchHealth() {
  try {
    const r = await fetch('/health');
    if (r.ok) return await r.json();
  } catch {}
  return null;
}
