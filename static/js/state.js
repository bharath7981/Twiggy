/* Centralized single-source-of-truth application state */

export const state = {
  token: sessionStorage.getItem('token') || '',
  userName: localStorage.getItem('tg_user_name') || '',
  userEmail: localStorage.getItem('tg_user_email') || '',
  theme: localStorage.getItem('tg_theme') || 'light',
  voiceLang: localStorage.getItem('tg_voice_lang') || 'en-IN',
  voiceReadAloud: localStorage.getItem('tg_voice_read') === '1',
  devMode: localStorage.getItem('tg_dev_mode') === '1',

  profile: null,
  cart: { items: [], total: 0, eta_minutes: 0, budget: 500, over_budget: false, restaurant: '', conflicts: [], can_checkout: false, limit: null },
  orders: [],
  activeOrder: null,
  favourites: [],
  restaurants: [],
  suggestions: [],
  suggestionsHeadline: '',
  conversations: [],
  activeConversationId: sessionStorage.getItem('conversationId') || null,
  preferences: null,
  health: null,

  pendingConfirmationId: null,
  view: 'chat', // chat | discover | restaurants | orders | favourites | group | history | dev
  busy: false,
  unreadOrders: 0,
  lastOrderSig: '',
  devLogs: [],
  lastMeta: null,
  lastError: null,
  messages: [],
};

const listeners = new Set();

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function emit(topic = 'all') {
  for (const fn of listeners) fn(topic, state);
}

export function setToken(tok) {
  state.token = tok || '';
  if (tok) sessionStorage.setItem('token', tok);
  else sessionStorage.removeItem('token');
}

export function setConversationId(cid) {
  state.activeConversationId = cid || null;
  if (cid) sessionStorage.setItem('conversationId', cid);
  else sessionStorage.removeItem('conversationId');
}

export function clearSession() {
  setToken('');
  setConversationId(null);
  state.profile = null;
  state.cart = { items: [], total: 0, eta_minutes: 0, budget: 500, over_budget: false, restaurant: '', conflicts: [], can_checkout: false, limit: null };
  state.orders = [];
  state.activeOrder = null;
  state.favourites = [];
  state.conversations = [];
  state.pendingConfirmationId = null;
  state.messages = [];
  state.userName = '';
  state.userEmail = '';
  localStorage.removeItem('tg_user_name');
  localStorage.removeItem('tg_user_email');
}

export function applyTheme(mode) {
  state.theme = mode;
  localStorage.setItem('tg_theme', mode);
  const resolved = mode === 'system'
    ? (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
    : mode;
  document.documentElement.setAttribute('data-theme', resolved);
}
