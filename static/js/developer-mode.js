/* Developer Mode diagnostics — strictly sanitized, hidden in normal customer mode */

import { state } from './state.js';
import { el, iconEl } from './utilities.js';

const FORBIDDEN_KEYS = new Set([
  'token', 'authorization', 'password', 'password_hash', 'api_key',
  'llm_api_key', 'confirmation_id', 'confirmation_key', 'secret', 'system_prompt',
]);

export function sanitize(val) {
  if (val === null || val === undefined) return val;
  if (Array.isArray(val)) return val.map(sanitize);
  if (typeof val === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(val)) {
      if (FORBIDDEN_KEYS.has(k.toLowerCase())) continue;
      out[k] = sanitize(v);
    }
    return out;
  }
  return val;
}

export function recordToolEvent(ev, intent = '') {
  state.devLogs.unshift({
    ts: new Date().toLocaleTimeString(),
    tool: ev.tool,
    status: ev.status || 'ok',
    duration_ms: ev.duration_ms ?? null,
    summary: ev.summary || '',
    args: sanitize(ev.args || {}),
    intent: intent || '',
  });
  if (state.devLogs.length > 80) state.devLogs.length = 80;
}

export function recordTurnMeta(meta, intent = '', stage = '') {
  state.lastMeta = {
    ...(sanitize(meta || {})),
    intent,
    stage,
    ts: new Date().toLocaleTimeString(),
  };
}

export function renderDeveloperView(container) {
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner wide anim-rise' });

  wrap.append(
    el('div', { class: 'page-hero' },
      el('div', {},
        el('h1', { text: 'Developer Mode' }),
        el('p', { text: 'Sanitized MCP tool traces, agent execution metadata, and runtime diagnostics.' }),
      ),
      el('button', {
        type: 'button',
        class: 'btn btn-sm',
        onclick: () => {
          state.devLogs = [];
          renderDeveloperView(container);
        },
      }, iconEl('trash', 14), 'Clear timeline'),
    ),
  );

  const panel = el('div', { class: 'dev-panel' });
  const h = state.health || {};
  const meta = state.lastMeta || {};
  const agent = h.agent || {};
  const db = h.db || {};

  const grid = el('div', { class: 'dev-meta-grid' },
    statCard('Agent Mode', meta.mode || agent.mode || 'deterministic'),
    statCard('Model', meta.model || agent.model || 'planner-v3'),
    statCard('Database', db.backend || h.database || 'sqlite'),
    statCard('Last Intent', meta.intent || '—'),
    statCard('Stage', meta.stage || '—'),
    statCard('Tokens (in/out)', meta.tokens_total ? `${meta.tokens_in || 0} / ${meta.tokens_out || 0}` : '0 / 0'),
    statCard('Fallback Used', meta.fallback_used ? 'Yes' : 'No'),
    statCard('Tool Calls Logged', String(state.devLogs.length)),
  );
  panel.append(grid);

  if (state.lastError) {
    panel.append(
      el('div', { class: 'confirm-warn danger', style: 'margin-bottom:16px' },
        iconEl('alert', 16),
        el('span', { text: 'Last error: ' + state.lastError }),
      ),
    );
  }

  panel.append(
    el('div', { class: 'section-head' },
      el('h3', { text: 'Tool Execution Timeline' }),
      el('span', { class: 'pill', text: 'Secrets & tokens redacted' }),
    ),
  );

  if (!state.devLogs.length) {
    panel.append(
      el('div', { class: 'empty-state' },
        el('div', { class: 'empty-state-icon' }, iconEl('code', 24)),
        el('h3', { text: 'No tool calls yet' }),
        el('p', { text: 'Send a message to Genie or add an item to inspect the MCP execution timeline.' }),
      ),
    );
  } else {
    const timeline = el('div', { class: 'dev-timeline' });
    for (const log of state.devLogs) {
      const entry = el('div', { class: 'dev-entry' });
      const body = el('div', { class: 'dev-entry-body', hidden: true });
      body.textContent = JSON.stringify({
        tool: log.tool,
        status: log.status,
        duration_ms: log.duration_ms,
        summary: log.summary,
        args: log.args,
      }, null, 2);

      const head = el('button', {
        type: 'button',
        class: 'dev-entry-head',
        onclick: () => { body.hidden = !body.hidden; },
      },
        el('span', { style: 'display:flex;align-items:center;gap:8px;min-width:0' },
          el('span', { class: `pill ${log.status === 'error' ? 'pill-red' : 'pill-green'}`, text: log.status === 'error' ? 'ERROR' : 'OK' }),
          el('strong', { text: log.tool }),
          el('span', { class: 'muted', text: log.summary || '' }),
        ),
        el('span', { class: 'muted', text: `${log.duration_ms != null ? log.duration_ms + 'ms · ' : ''}${log.ts}` }),
      );
      entry.append(head, body);
      timeline.append(entry);
    }
    panel.append(timeline);
  }

  wrap.append(panel);
  container.append(wrap);
}

function statCard(label, value) {
  return el('div', { class: 'dev-stat' },
    el('span', { text: label }),
    el('strong', { text: value }),
  );
}
