/* Welcome Landing View, AI Chat Thread, Customer Progress Pills & Streaming Sender */

import { apiFetch, readSSE } from './api.js';
import { recordToolEvent, recordTurnMeta } from './developer-mode.js';
import { createFoodCarousel } from './food-cards.js';
import { createConfirmCard, createOrderSuccessCard, markAllConfirmCardsObsolete } from './orders.js';
import { emit, setConversationId, state } from './state.js';
import {
  CATALOG_CATEGORIES,
  el,
  greetingForNow,
  iconEl,
  showToast,
  toolProgressLabel,
} from './utilities.js';
import { speakReply } from './voice.js';

const SUGGESTION_CHIPS = [
  { label: 'Something spicy', prompt: 'Suggest something spicy' },
  { label: 'Under ₹200', prompt: 'Suggest vegetarian meals under ₹200' },
  { label: 'Quick delivery', prompt: 'Suggest something delivered within 25 minutes' },
  { label: 'Vegetarian meals', prompt: 'Show me vegetarian options' },
  { label: 'Surprise me', prompt: 'What should I eat right now' },
  { label: 'My usual order', prompt: 'My usual' },
  { label: 'Something healthy', prompt: 'Suggest healthy food' },
  { label: 'Dinner for two', prompt: 'Suggest dinner options under ₹500' },
];

let activeAbort = null;

export function stopGeneration() {
  if (activeAbort) {
    activeAbort.abort();
    activeAbort = null;
  }
}

export function renderWelcomeView(container, callbacks = {}) {
  const { onSend, onSelectCategory } = callbacks;
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner welcome-view anim-rise' });

  const greeting = greetingForNow(state.userName);
  wrap.append(
    el('div', { class: 'welcome-hero' },
      el('div', { class: 'genie-emblem' }, iconEl('sparkles', 24)),
      el('h1', {},
        el('span', { text: greeting }),
        el('br'),
        el('span', { text: 'What are you ' }),
        el('span', { class: 'accent', text: 'craving today?' }),
      ),
      el('p', {
        text: "Tell me what you feel like eating. I'll help you find something that fits your taste, budget and preferences.",
      }),
    ),
  );

  // Real catalogue category shortcuts (8 actual cuisines)
  const catStrip = el('div', { class: 'cat-strip', role: 'list', 'aria-label': 'Food categories' });
  for (const cat of CATALOG_CATEGORIES) {
    const img = el('img', { src: cat.img, alt: cat.label, class: 'cat-img', loading: 'lazy' });
    catStrip.append(
      el('button', {
        type: 'button',
        class: 'cat-tile',
        role: 'listitem',
        onclick: () => onSelectCategory && onSelectCategory(cat.key),
      }, img, el('span', { class: 'cat-label', text: cat.label })),
    );
  }
  wrap.append(catStrip);

  // Interactive suggestion chips
  const chipsBox = el('div', { class: 'prompt-chips' });
  for (const ch of SUGGESTION_CHIPS) {
    chipsBox.append(
      el('button', {
        type: 'button',
        class: 'prompt-chip',
        onclick: () => onSend && onSend(ch.prompt),
      }, ch.label),
    );
  }
  wrap.append(chipsBox);

  // Real "Recommended for you" section backed by /api/suggestions
  if (state.suggestions && state.suggestions.length) {
    const recSection = el('section', { style: 'margin-top:4px' });
    recSection.append(
      el('div', { class: 'section-head' },
        el('h2', { text: 'Recommended for you' }),
        state.suggestionsHeadline ? el('span', { class: 'muted', style: 'font-size:12.5px', text: state.suggestionsHeadline }) : null,
      ),
      createFoodCarousel(state.suggestions, { label: 'Recommended for you' }),
      el('div', { class: 'photo-note', text: 'Food imagery is representative of the dish category.' }),
    );
    wrap.append(recSection);
  }

  container.append(wrap);
}

export function renderChatView(container, callbacks = {}) {
  if (!state.messages.length) {
    renderWelcomeView(container, callbacks);
    return;
  }
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner' });
  const thread = el('div', { class: 'chat-thread', id: 'chatThread', 'aria-live': 'polite' });
  for (const m of state.messages) {
    thread.append(renderMessageNode(m, callbacks));
  }
  wrap.append(thread);
  container.append(wrap);
}

function renderMessageNode(m, callbacks = {}) {
  const { onSend, onConfirmOrder, onOpenCart, onOpenOrders, onCancelCheckout } = callbacks;
  const isUser = m.role === 'user';
  const row = el('div', { class: `msg-row ${isUser ? 'user' : 'bot'}` });
  if (!isUser) {
    row.append(el('div', { class: 'msg-avatar', 'aria-hidden': 'true' }, iconEl('sparkles', 15)));
  }

  const content = el('div', { class: 'msg-content' });

  // Default judge/customer trace exposes tool names, status and latency only.
  if (!isUser && m.devTools?.length) {
    const count = m.devTools.length;
    const trace = el('details', { class: 'mcp-trace', open: m.traceOpen ?? true });
    trace.addEventListener('toggle', () => { m.traceOpen = trace.open; });
    const failures = m.devTools.filter(e => e.status === 'error').length;
    const label = count + ' MCP tool call' + (count === 1 ? '' : 's') +
      (failures ? ' · ' + failures + ' failed' : '');
    const traceRow = el('div', { class: 'dev-inline-trace' });
    for (const ev of m.devTools) {
      const failed = ev.status === 'error';
      const duration = Number.isFinite(ev.duration_ms) ? ' · ' + ev.duration_ms + ' ms' : '';
      traceRow.append(el('span', {
        class: 'dev-chip' + (failed ? ' err' : ''),
        text: (failed ? 'Failed · ' : '✓ ') + ev.tool + duration,
      }));
    }
    trace.append(el('summary', { text: label }), traceRow);
    content.append(trace);
  }

  // Customer-facing summary bubble
  if (m.progressLabel) {
    content.append(
      el('div', { class: `progress-pill${m.progressDone ? ' done' : ''}` },
        m.progressDone ? iconEl('check', 13) : el('span', { class: 'typing-dots' }, el('span'), el('span'), el('span')),
        el('span', { text: m.progressLabel }),
      ),
    );
  }

  const bubble = el('div', { class: 'msg-bubble', text: m.text || '' });
  if (m.text || m.streaming) content.append(bubble);

  // Interactive structured food recommendation cards
  if (!isUser && m.recommendations && m.recommendations.length) {
    content.append(createFoodCarousel(m.recommendations, { label: 'Matching recommendations' }));
  }

  // Structured order confirmation card
  if (!isUser && (m.kind === 'preview' || m.kind === 'again') && m.confirmation_id) {
    const card = createConfirmCard(m, {
      onConfirm: (cid, cardEl) => onConfirmOrder && onConfirmOrder(cid, cardEl),
      onEditCart: () => onOpenCart && onOpenCart(),
      onCancelCheckout: () => onCancelCheckout && onCancelCheckout(),
    });
    if (m.obsolete) {
      card.classList.add('obsolete');
      card.querySelectorAll('button').forEach(b => (b.disabled = true));
    }
    content.append(card);
  }

  // Order placed success card
  if (!isUser && m.kind === 'ordered' && m.order) {
    content.append(createOrderSuccessCard(m.order, () => onOpenOrders && onOpenOrders()));
  }

  // Contextual quick replies (only for non-confirmation clarify replies)
  if (!isUser && m.quickReplies && m.quickReplies.length && !m.obsolete) {
    const qr = el('div', { class: 'quick-replies' });
    for (const q of m.quickReplies) {
      qr.append(
        el('button', {
          type: 'button',
          class: 'btn btn-sm btn-soft',
          onclick: () => onSend && onSend(q.prompt),
        }, q.label),
      );
    }
    content.append(qr);
  }

  // Metadata row: timestamp + copy + retry (only for failed read-only messages!)
  const meta = el('div', { class: 'msg-meta' });
  if (m.time) meta.append(el('span', { text: m.time }));
  if (!isUser && m.text) {
    meta.append(
      el('button', {
        type: 'button',
        class: 'msg-action-btn',
        'aria-label': 'Copy response',
        onclick: async () => {
          await navigator.clipboard.writeText(m.text).catch(() => {});
          showToast('Response copied', 'info', 1600);
        },
      }, iconEl('copy', 12), 'Copy'),
    );
  }
  if (!isUser && m.retryPrompt) {
    meta.append(
      el('button', {
        type: 'button',
        class: 'msg-action-btn',
        onclick: () => onSend && onSend(m.retryPrompt),
      }, iconEl('refresh', 12), 'Retry'),
    );
  }
  if (meta.childNodes.length) content.append(meta);

  row.append(content);
  return row;
}

export async function sendChatTurn(text, opts = {}, callbacks = {}) {
  const { confirmationId = null, isReadOnly = false } = opts;
  const { onRender, onScrollBottom, onSyncAfter, onBusyChange } = callbacks;
  const clean = String(text || '').trim();
  if (!clean || state.busy) return;

  if (!state.token) {
    window.dispatchEvent(new CustomEvent('tg:open-auth', { detail: 'login' }));
    return;
  }

  state.busy = true;
  onBusyChange && onBusyChange(true);
  state.lastError = null;

  // Mark prior confirmation cards obsolete whenever user sends a new turn
  markAllConfirmCardsObsolete();
  for (const prev of state.messages) {
    if (prev.confirmation_id) prev.obsolete = true;
    prev.quickReplies = null;
  }

  const proof = confirmationId ?? state.pendingConfirmationId;
  state.pendingConfirmationId = null;

  const nowTime = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  state.messages.push({ role: 'user', text: clean, time: nowTime });

  const botMsg = {
    role: 'bot',
    text: '',
    time: nowTime,
    streaming: true,
    progressLabel: 'Understanding your request…',
    progressDone: false,
    devTools: [],
    recommendations: null,
  };
  state.messages.push(botMsg);

  state.view = 'chat';
  onRender && onRender();
  onScrollBottom && onScrollBottom(true);

  const reqId = (crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now());
  activeAbort = new AbortController();

  let sawMutation = false;
  let lastProgress = '';

  try {
    const res = await apiFetch(
      'chat',
      {
        text: clean,
        confirmation_id: proof,
        conversation_id: state.activeConversationId,
        client_request_id: reqId,
      },
      'POST',
      { signal: activeAbort.signal },
    );

    await readSSE(res, ev => {
      if (ev.tool) {
        if (['add_to_cart', 'place_order', 'cancel_order'].includes(ev.tool)) sawMutation = true;
        recordToolEvent(ev);
        botMsg.devTools.push(ev);
        lastProgress = toolProgressLabel(ev.tool);
        botMsg.progressLabel = lastProgress;
        onRender && onRender();
        onScrollBottom && onScrollBottom(false);
      }
      if (ev.delta) {
        botMsg.text += ev.delta;
        const thread = document.getElementById('chatThread');
        const lastBubble = thread?.lastElementChild?.querySelector('.msg-bubble');
        if (lastBubble) lastBubble.textContent = botMsg.text;
        onScrollBottom && onScrollBottom(false);
      }
      if (ev.result) {
        const r = ev.result;
        if (r.conversation_id) setConversationId(r.conversation_id);
        botMsg.text = r.text || botMsg.text;
        botMsg.kind = r.kind;
        botMsg.streaming = false;
        botMsg.progressDone = true;
        botMsg.progressLabel = '';
        botMsg.recommendations = r.recommendations || null;
        botMsg.confirmation_id = r.confirmation_id || null;
        botMsg.cart = r.cart || null;
        botMsg.order = r.order || null;
        state.pendingConfirmationId = r.confirmation_id || null;

        if (r.order) {
          state.activeOrder = r.order;
        }
        if (r.meta || r.intent) {
          recordTurnMeta(r.meta, r.intent, r.stage);
        }
        // Contextual quick replies when no confirmation card is active
        if (r.cancel_target) {
          botMsg.quickReplies = [
            { label: 'Yes, cancel entire order', prompt: 'Yes, cancel it' },
            { label: 'Keep order', prompt: 'No' },
          ];
        } else if (!r.confirmation_id && r.kind === 'clarify' && r.recommendations?.length) {
          botMsg.quickReplies = [
            { label: 'Add cheapest', prompt: 'Add the cheapest matching item to my cart.' },
            { label: 'Something different', prompt: 'No, something different' },
          ];
        } else if (r.kind === 'declined') {
          botMsg.quickReplies = [
            { label: 'Review cart', prompt: 'Show my cart and total amount before placing the order.' },
            { label: 'Explore other options', prompt: 'Suggest something else' },
          ];
        }

        speakReply(botMsg.text);
        onRender && onRender();
        onScrollBottom && onScrollBottom(true);
      }
    });

    if (onSyncAfter) await onSyncAfter();
  } catch (err) {
    botMsg.streaming = false;
    botMsg.progressDone = true;
    botMsg.progressLabel = '';
    if (err.name === 'AbortError') {
      botMsg.text = botMsg.text || 'Response stopped. Check your cart if an action was in progress.';
    } else {
      state.lastError = err.message;
      botMsg.text = 'Could not complete that request. ' + err.message;
      // Only allow one-click Retry on read-only requests (never auto-retry mutations!)
      if (!sawMutation && isReadOnly) {
        botMsg.retryPrompt = clean;
      }
      showToast(err.message, 'error');
    }
    if (onSyncAfter) await onSyncAfter().catch(() => {});
    onRender && onRender();
  } finally {
    activeAbort = null;
    state.busy = false;
    onBusyChange && onBusyChange(false);
    emit('dev');
  }
}
