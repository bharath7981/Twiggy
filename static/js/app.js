/* Twiggy Genie Main Frontend Application Orchestrator */

import { apiFetch, apiJson, fetchHealth, readSSE } from './api.js';
import { showAuthScreen, hideAuthScreen } from './authentication.js';
import { clearCartAction, renderCartPanel } from './cart.js';
import { renderChatView, sendChatTurn, stopGeneration } from './chat.js';
import { renderDeveloperView } from './developer-mode.js';
import { createFoodCard, createRestaurantCard } from './food-cards.js';
import { renderGroupView, renderOrdersView } from './orders.js';
import { openProfileModal } from './profile.js';
import { applyTheme, clearSession, emit, setConversationId, state, subscribe } from './state.js';
import {
  CATALOG_CATEGORIES,
  el,
  iconEl,
  initials,
  relativeTime,
  showToast,
} from './utilities.js';
import { stopSpeaking, toggleVoiceInput } from './voice.js';

const PLACEHOLDERS = [
  'Ask Genie to find your next meal…',
  'Find me something spicy under ₹300',
  "What's good for dinner?",
  'Show vegetarian meals near me',
  'Find something delivered in 20 minutes',
];
let placeholderIdx = 0;
let liveAbort = null;
let discoverFilters = { query: '', cuisine: '', vegOnly: false, maxPrice: '', maxEta: '', minRating: '0', sort: 'rating' };
let selectedRestaurant = null;
let selectedMenuDishes = [];

const $ = id => document.getElementById(id);

function setComposerBusy(busy) {
  const sendBtn = $('composerSend');
  if (!sendBtn) return;
  if (busy) {
    sendBtn.classList.add('stop-mode');
    sendBtn.setAttribute('aria-label', 'Stop generation');
    sendBtn.title = 'Stop generation';
    sendBtn.replaceChildren(iconEl('stop', 16));
  } else {
    sendBtn.classList.remove('stop-mode');
    sendBtn.setAttribute('aria-label', 'Send message');
    sendBtn.title = 'Send message';
    sendBtn.replaceChildren(iconEl('send', 18));
  }
}

function scrollChat(force = false) {
  const scroller = $('viewScroll');
  if (!scroller) return;
  const dist = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
  if (force || dist < 160) {
    scroller.scrollTop = scroller.scrollHeight;
    $('scrollLatestBtn').hidden = true;
  }
}

function closeDrawers() {
  const shell = $('appShell');
  shell.classList.remove('drawer-nav-open', 'drawer-cart-open');
  $('drawerBackdrop').hidden = true;
}

function openNavDrawer() {
  $('appShell').classList.add('drawer-nav-open');
  $('drawerBackdrop').hidden = false;
}

function openCartDrawer() {
  $('appShell').classList.add('drawer-cart-open');
  $('drawerBackdrop').hidden = false;
}

function setView(viewName) {
  state.view = viewName;
  selectedRestaurant = null;
  if (viewName === 'orders') state.unreadOrders = 0;
  closeDrawers();
  renderAll();
}

function renderSidebar() {
  // Active nav highlight
  document.querySelectorAll('[data-nav]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.nav === state.view);
  });
  document.querySelectorAll('[data-mnav]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.mnav === state.view);
  });

  const devBtn = $('navDevMode');
  if (devBtn) devBtn.classList.toggle('dev-on', state.devMode);

  // Recent conversations (strictly real backend conversations!)
  const recList = $('recentConversations');
  if (recList) {
    recList.replaceChildren();
    if (!state.conversations.length) {
      recList.append(el('div', { class: 'sidebar-empty', text: 'No conversations yet.' }));
    } else {
      for (const c of state.conversations.slice(0, 14)) {
        const active = c.id === state.activeConversationId && state.view === 'chat';
        recList.append(
          el('button', {
            type: 'button',
            class: `recent-item${active ? ' active' : ''}`,
            onclick: () => loadConversation(c.id),
          },
            iconEl('message', 14),
            el('div', { class: 'recent-item-meta' },
              el('span', { class: 'recent-item-title', text: c.title || 'Conversation' }),
              el('span', { class: 'recent-item-time', text: relativeTime(c.last_message_at) }),
            ),
          ),
        );
      }
    }
  }

  // User tile
  const name = state.userName || (state.userEmail ? state.userEmail.split('@')[0] : 'Twiggy User');
  const city = state.profile?.city || 'Not set';
  $('sidebarAvatar').textContent = initials(name);
  $('sidebarUserName').textContent = name;
  $('sidebarUserLoc').textContent = city;

  const themeBtn = $('themeToggleBtn');
  if (themeBtn) {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    themeBtn.replaceChildren(iconEl(isDark ? 'sun' : 'moon', 17), el('span', { class: 'nav-label', text: isDark ? 'Light mode' : 'Dark mode' }));
  }
}

function renderTopbar() {
  const titles = {
    chat: 'Twiggy Genie',
    discover: 'Discover Food',
    restaurants: selectedRestaurant ? selectedRestaurant.name : 'Restaurants',
    orders: 'My Orders',
    favourites: 'Favourites',
    group: 'Group Order',
    history: 'Order History',
    dev: 'Developer Mode',
  };
  $('pageTitle').textContent = titles[state.view] || 'Twiggy Genie';
  $('topCity').textContent = state.profile?.city || 'Choose city';
  $('topDiet').textContent = state.profile?.diet || 'diet';
  $('topAvatar').textContent = initials(state.userName || state.userEmail || 'TG');
  $('notifDot').hidden = state.unreadOrders <= 0;
}

function renderCenter() {
  const scroller = $('viewScroll');
  const composerDock = $('composerDock');
  const isChat = state.view === 'chat';
  composerDock.hidden = !isChat;
  if (!isChat) $('scrollLatestBtn').hidden = true;

  if (isChat) {
    renderChatView(scroller, {
      onSend: prompt => submitChat(prompt),
      onSelectCategory: cat => {
        discoverFilters.cuisine = cat;
        setView('discover');
      },
      onConfirmOrder: async cid => {
        await submitChat('Yes', { confirmationId: cid });
      },
      onOpenCart: () => openCartDrawer(),
      onOpenOrders: () => setView('orders'),
      onCancelCheckout: () => {
        state.pendingConfirmationId = null;
        showToast('Checkout cancelled. Your cart is saved.', 'info', 2200);
      },
    });
    return;
  }

  if (state.view === 'discover') {
    renderDiscoverView(scroller);
    return;
  }
  if (state.view === 'restaurants') {
    renderRestaurantsView(scroller);
    return;
  }
  if (state.view === 'orders' || state.view === 'history') {
    renderOrdersView(scroller, {
      onExplore: () => setView('discover'),
      onReorder: o => submitChat(`my usual from ${o.restaurant}`),
    });
    return;
  }
  if (state.view === 'favourites') {
    renderFavouritesView(scroller);
    return;
  }
  if (state.view === 'group') {
    renderGroupView(scroller);
    return;
  }
  if (state.view === 'dev') {
    renderDeveloperView(scroller);
  }
}

function renderAll() {
  renderSidebar();
  renderTopbar();
  renderCartPanel({
    onExplore: () => setView('discover'),
    onReview: () => submitChat('preview'),
    onOpenOrders: () => setView('orders'),
  });
  renderCenter();
}

/* ───────────────────── Discover Food View (real search_restaurants API) ───────────────────── */

async function renderDiscoverView(container) {
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner wide anim-rise' });
  wrap.append(
    el('div', { class: 'page-hero' },
      el('div', {},
        el('h1', { text: 'Discover Food' }),
        el('p', { text: `Filtered live for ${state.profile?.city || 'your city'} · respecting your saved diet & allergies.` }),
      ),
    ),
  );

  const searchInput = el('input', {
    class: 'input',
    type: 'search',
    placeholder: 'Search dishes or kitchens (e.g. Pani Puri, Dosa, Biryani)…',
    value: discoverFilters.query,
  });
  const cuisineSel = el('select', { class: 'select', style: 'width:auto;min-width:140px' },
    el('option', { value: '', text: 'All cuisines' }),
    ...CATALOG_CATEGORIES.map(c => el('option', { value: c.key, text: c.label, selected: discoverFilters.cuisine === c.key })),
  );
  const priceSel = el('select', { class: 'select', style: 'width:auto' },
    el('option', { value: '', text: 'Any price' }),
    el('option', { value: '150', text: 'Under ₹150', selected: discoverFilters.maxPrice === '150' }),
    el('option', { value: '250', text: 'Under ₹250', selected: discoverFilters.maxPrice === '250' }),
    el('option', { value: '400', text: 'Under ₹400', selected: discoverFilters.maxPrice === '400' }),
    el('option', { value: '600', text: 'Under ₹600', selected: discoverFilters.maxPrice === '600' }),
  );
  const etaSel = el('select', { class: 'select', style: 'width:auto' },
    el('option', { value: '', text: 'Any ETA' }),
    el('option', { value: '20', text: '≤ 20 min', selected: discoverFilters.maxEta === '20' }),
    el('option', { value: '30', text: '≤ 30 min', selected: discoverFilters.maxEta === '30' }),
    el('option', { value: '45', text: '≤ 45 min', selected: discoverFilters.maxEta === '45' }),
  );
  const sortSel = el('select', { class: 'select', style: 'width:auto' },
    el('option', { value: 'rating', text: 'Sort: Rating', selected: discoverFilters.sort === 'rating' }),
    el('option', { value: 'price', text: 'Sort: Price (Low)', selected: discoverFilters.sort === 'price' }),
    el('option', { value: 'eta', text: 'Sort: Fastest', selected: discoverFilters.sort === 'eta' }),
  );
  const vegBtn = el('button', {
    type: 'button',
    class: `chip-select${discoverFilters.vegOnly ? ' selected' : ''}`,
    text: 'Veg only',
    onclick: () => {
      discoverFilters.vegOnly = !discoverFilters.vegOnly;
      vegBtn.classList.toggle('selected', discoverFilters.vegOnly);
      loadResults();
    },
  });

  const bar = el('div', { class: 'filter-bar' },
    el('div', { class: 'search-box' }, iconEl('search', 16), searchInput),
    cuisineSel, priceSel, etaSel, sortSel, vegBtn,
  );
  wrap.append(bar);

  const resultsBox = el('div', { class: 'food-grid' });
  const statusLine = el('div', { class: 'muted', style: 'font-size:13px;margin-bottom:12px' });
  wrap.append(statusLine, resultsBox);
  container.append(wrap);

  const loadResults = async () => {
    discoverFilters.query = searchInput.value.trim();
    discoverFilters.cuisine = cuisineSel.value;
    discoverFilters.maxPrice = priceSel.value;
    discoverFilters.maxEta = etaSel.value;
    discoverFilters.sort = sortSel.value;

    resultsBox.replaceChildren(
      ...Array.from({ length: 6 }, () => el('div', { class: 'skeleton', style: 'height:280px;border-radius:20px' })),
    );
    try {
      const args = {
        query: discoverFilters.query,
        cuisine: discoverFilters.cuisine,
        veg: discoverFilters.vegOnly,
        min_rating: Number(discoverFilters.minRating || 0),
        limit: 16,
      };
      if (discoverFilters.maxPrice) args.max_price = Number(discoverFilters.maxPrice);
      if (discoverFilters.maxEta) args.max_eta = Number(discoverFilters.maxEta);
      const data = await apiJson('search_restaurants/invoke', args);
      let dishes = [];
      for (const r of data.restaurants || []) {
        for (const d of r.dishes || []) {
          dishes.push({ ...d, restaurant_name: r.name, cuisine: r.cuisine });
        }
      }
      if (discoverFilters.sort === 'price') dishes.sort((a, b) => a.price - b.price || a.eta_minutes - b.eta_minutes);
      else if (discoverFilters.sort === 'eta') dishes.sort((a, b) => a.eta_minutes - b.eta_minutes || a.price - b.price);
      else dishes.sort((a, b) => b.rating - a.rating || a.eta_minutes - b.eta_minutes);

      dishes = dishes.slice(0, 24);
      statusLine.textContent = dishes.length
        ? `Showing ${dishes.length} matching dish${dishes.length === 1 ? '' : 'es'} from ${data.total_restaurants || data.restaurants.length} open kitchens`
        : '';
      resultsBox.replaceChildren();
      if (!dishes.length) {
        resultsBox.style.display = 'block';
        resultsBox.append(
          el('div', { class: 'empty-state' },
            el('div', { class: 'empty-state-icon' }, iconEl('search', 24)),
            el('h3', { text: 'No matching dishes' }),
            el('p', { text: 'Try widening your price, ETA, or cuisine filters.' }),
          ),
        );
        return;
      }
      resultsBox.style.display = '';
      dishes.forEach((d, idx) => resultsBox.append(createFoodCard(d, { grid: true, animationDelay: Math.min(idx * 30, 240) })));
    } catch (e) {
      resultsBox.replaceChildren(el('div', { class: 'err-text', text: e.message }));
    }
  };

  let debounce;
  searchInput.addEventListener('input', () => {
    clearTimeout(debounce);
    debounce = setTimeout(loadResults, 240);
  });
  cuisineSel.onchange = loadResults;
  priceSel.onchange = loadResults;
  etaSel.onchange = loadResults;
  sortSel.onchange = loadResults;
  loadResults();
}

/* ───────────────────── Restaurants Directory & Menu Drill-down ───────────────────── */

async function renderRestaurantsView(container) {
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner wide anim-rise' });

  if (selectedRestaurant) {
    const r = selectedRestaurant;
    wrap.append(
      el('button', {
        type: 'button',
        class: 'btn btn-ghost btn-sm',
        style: 'margin-bottom:12px',
        onclick: () => {
          selectedRestaurant = null;
          renderTopbar();
          renderRestaurantsView(container);
        },
      }, iconEl('chevronLeft', 16), 'Back to restaurants'),
      el('div', { class: 'page-hero' },
        el('div', {},
          el('h1', { text: r.name }),
          el('p', { text: `${r.cuisine} · ${r.open_hours || ''} · Rating ${Number(r.rating).toFixed(1)}` }),
        ),
        el('span', { class: `pill ${r.is_open ? 'pill-green' : 'pill-red'}`, text: r.is_open ? 'Open now' : 'Closed' }),
      ),
    );
    const dishSearch = el('input', { class: 'input', type: 'search', placeholder: 'Filter dishes in this menu…' });
    wrap.append(el('div', { class: 'filter-bar' }, el('div', { class: 'search-box' }, iconEl('search', 16), dishSearch)));
    const grid = el('div', { class: 'food-grid' });
    wrap.append(grid);
    container.append(wrap);

    const drawMenu = () => {
      const q = dishSearch.value.trim().toLowerCase();
      const filtered = selectedMenuDishes.filter(d => !q || d.name.toLowerCase().includes(q));
      grid.replaceChildren();
      if (!filtered.length) {
        grid.append(el('p', { class: 'muted', text: 'No safe dishes match this filter.' }));
        return;
      }
      filtered.forEach((d, idx) => grid.append(createFoodCard({ ...d, restaurant_name: r.name, cuisine: r.cuisine }, { grid: true, animationDelay: Math.min(idx * 25, 200) })));
    };
    dishSearch.addEventListener('input', drawMenu);
    try {
      const menu = await apiJson(`restaurants/${encodeURIComponent(r.id)}/menu`);
      selectedMenuDishes = menu.dishes || [];
      drawMenu();
    } catch (e) {
      grid.append(el('div', { class: 'err-text', text: e.message }));
    }
    return;
  }

  wrap.append(
    el('div', { class: 'page-hero' },
      el('div', {},
        el('h1', { text: 'Restaurants' }),
        el('p', { text: `Open kitchens delivering in ${state.profile?.city || 'your city'}.` }),
      ),
    ),
  );
  const grid = el('div', { class: 'rest-grid' });
  wrap.append(grid);
  container.append(wrap);

  if (!state.restaurants.length) {
    try {
      const data = await apiJson('restaurants');
      state.restaurants = data.restaurants || [];
    } catch (e) {
      grid.append(el('div', { class: 'err-text', text: e.message }));
      return;
    }
  }
  for (const r of state.restaurants) {
    grid.append(createRestaurantCard(r, rest => {
      selectedRestaurant = rest;
      renderTopbar();
      renderRestaurantsView(container);
    }));
  }
}

/* ───────────────────── Favourites View ───────────────────── */

async function renderFavouritesView(container) {
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner wide anim-rise' });
  wrap.append(
    el('div', { class: 'page-hero' },
      el('div', {},
        el('h1', { text: 'Favourites' }),
        el('p', { text: 'Your saved dishes and kitchens, checked live against your restrictions.' }),
      ),
    ),
  );

  try {
    const data = await apiJson('favourites');
    state.favourites = data.favourites || [];
  } catch (e) {
    wrap.append(el('div', { class: 'err-text', text: e.message }));
    container.append(wrap);
    return;
  }

  if (!state.favourites.length) {
    wrap.append(
      el('div', { class: 'empty-state' },
        el('div', { class: 'empty-state-icon' }, iconEl('heart', 24)),
        el('h3', { text: 'No favourites yet' }),
        el('p', { text: 'Tap the heart on any dish card to save it here for quick reordering.' }),
        el('button', { type: 'button', class: 'btn btn-primary', onclick: () => setView('discover') }, 'Discover food'),
      ),
    );
    container.append(wrap);
    return;
  }

  const list = el('div', { class: 'orders-list' });
  for (const f of state.favourites) {
    list.append(
      el('div', { class: 'order-card' },
        el('div', { class: 'order-card-head' },
          el('div', {},
            el('h3', { text: f.name }),
            el('div', { class: 'muted', style: 'font-size:13px', text: f.restaurant_name || f.cuisine || '' }),
          ),
          el('span', { class: `pill ${f.eligible ? 'pill-green' : 'pill-red'}`, text: f.eligible ? 'Available' : (f.conflict || 'Unavailable') }),
        ),
        el('div', { class: 'order-card-foot' },
          el('strong', { text: f.price != null ? `₹${f.price}` : f.kind }),
          el('div', { style: 'display:flex;gap:8px' },
            f.kind === 'dish' && f.eligible
              ? el('button', {
                  type: 'button',
                  class: 'btn btn-primary btn-sm',
                  onclick: async () => {
                    await apiJson('add_to_cart/invoke', { dish_id: f.target_id, quantity: 1, mode: 'add' })
                      .then(c => { state.cart = c; emit('cart'); showToast(`Added ${f.name}`, 'success'); })
                      .catch(e => showToast(e.message, 'error'));
                  },
                }, iconEl('plus', 14), 'Add')
              : null,
            el('button', {
              type: 'button',
              class: 'btn btn-ghost btn-sm',
              onclick: async () => {
                await apiJson(`favourites/${f.id}`, undefined, 'DELETE');
                renderFavouritesView(container);
              },
            }, iconEl('trash', 14), 'Remove'),
          ),
        ),
      ),
    );
  }
  wrap.append(list);
  container.append(wrap);
}

/* ───────────────────── Data Loading & Real SSE Sync ───────────────────── */

async function loadConversation(convId) {
  try {
    const data = await apiJson(`conversations/${encodeURIComponent(convId)}/messages?limit=50`);
    setConversationId(convId);
    state.messages = (data.messages || []).map(m => ({
      role: m.role === 'assistant' ? 'bot' : 'user',
      text: m.content,
      kind: m.structured_metadata?.kind,
      devTools: m.structured_metadata?.tool_trace || [],
      recommendations: m.structured_metadata?.recommendations || null,
      obsolete: true,
      time: m.created_at ? new Date(m.created_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '',
    }));
    state.pendingConfirmationId = null;
    setView('chat');
    scrollChat(true);
  } catch (e) {
    showToast(e.message, 'error');
  }
}

async function startNewChat() {
  stopSpeaking();
  state.messages = [];
  state.pendingConfirmationId = null;
  if (state.token) {
    try {
      const conv = await apiJson('conversations', { title: 'New conversation' }, 'POST');
      setConversationId(conv.id);
      state.conversations = [conv, ...state.conversations.filter(c => c.id !== conv.id)];
    } catch {
      setConversationId(null);
    }
  } else {
    setConversationId(null);
  }
  setView('chat');
}

async function syncData() {
  if (!state.token) return;
  const [cart, ordersData, convData, favData] = await Promise.allSettled([
    apiJson('view_cart/invoke', {}),
    apiJson('orders'),
    apiJson('conversations'),
    apiJson('favourites'),
  ]);
  if (cart.status === 'fulfilled') state.cart = cart.value;
  if (ordersData.status === 'fulfilled') {
    state.orders = ordersData.value.orders || [];
    state.activeOrder = state.orders[0] || null;
  }
  if (convData.status === 'fulfilled') state.conversations = convData.value.conversations || [];
  if (favData.status === 'fulfilled') state.favourites = favData.value.favourites || [];
  emit('sync');
}

async function startLiveSSE() {
  if (liveAbort) liveAbort.abort();
  liveAbort = new AbortController();
  const signal = liveAbort.signal;
  while (!signal.aborted && state.token) {
    try {
      const res = await apiFetch('events', undefined, 'GET', { signal });
      await readSSE(res, data => {
        if (data.cart) state.cart = data.cart;
        if (data.order) {
          const prevSig = state.lastOrderSig;
          const nextSig = `${data.order.order_id}:${data.order.status}`;
          state.activeOrder = data.order;
          const idx = state.orders.findIndex(o => o.order_id === data.order.order_id);
          if (idx >= 0) state.orders[idx] = data.order;
          else state.orders = [data.order, ...state.orders];
          if (prevSig && nextSig !== prevSig) {
            const label = String(data.order.status || '').replaceAll('_', ' ');
            showToast(`Order update: ${label}`, 'info', 3000);
            if (state.view !== 'orders') state.unreadOrders += 1;
          }
          state.lastOrderSig = nextSig;
          if (state.view === 'orders' || state.view === 'history') renderCenter();
        }
        renderCartPanel({
          onExplore: () => setView('discover'),
          onReview: () => submitChat('preview'),
          onOpenOrders: () => setView('orders'),
        });
        renderTopbar();
      });
    } catch {
      if (signal.aborted) break;
    }
    await new Promise(r => setTimeout(r, 2500));
  }
}

async function bootstrapAuthed() {
  state.health = await fetchHealth();
  if (!state.token) {
    showAuthScreen('login', bootstrapAuthed);
    return;
  }
  hideAuthScreen();
  try {
    state.profile = await apiJson('profile');
  } catch {
    showAuthScreen('login', bootstrapAuthed);
    return;
  }
  await syncData();
  const [sugg, rests] = await Promise.allSettled([
    apiJson('suggestions'),
    apiJson('restaurants'),
  ]);
  if (sugg.status === 'fulfilled') {
    state.suggestions = sugg.value.suggestions || [];
    state.suggestionsHeadline = sugg.value.headline || '';
  }
  if (rests.status === 'fulfilled') state.restaurants = rests.value.restaurants || [];
  renderAll();
  startLiveSSE();
}

function submitChat(text, opts = {}) {
  const input = $('composerInput');
  if (input && !opts.confirmationId) {
    input.value = '';
    input.style.height = 'auto';
  }
  return sendChatTurn(text, opts, {
    onRender: () => { renderTopbar(); renderCenter(); renderSidebar(); },
    onScrollBottom: force => scrollChat(force),
    onSyncAfter: () => syncData().then(() => { renderSidebar(); renderCartPanel({ onExplore: () => setView('discover'), onReview: () => submitChat('preview'), onOpenOrders: () => setView('orders') }); }),
    onBusyChange: setComposerBusy,
  });
}

/* ───────────────────── Event Wiring (once) ───────────────────── */

function wireEvents() {
  // Sidebar navigation
  document.querySelectorAll('[data-nav]').forEach(btn => {
    btn.addEventListener('click', () => setView(btn.dataset.nav));
  });
  document.querySelectorAll('[data-mnav]').forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.dataset.mnav === 'profile') openProfileModal(bootstrapAuthed);
      else setView(btn.dataset.mnav);
    });
  });

  $('newChatBtn').onclick = startNewChat;
  $('collapseSidebarBtn').onclick = () => $('appShell').classList.toggle('sidebar-collapsed');
  $('mobileMenuBtn').onclick = openNavDrawer;
  $('drawerBackdrop').onclick = closeDrawers;
  $('mobileCartBar').onclick = openCartDrawer;
  $('mobileCartCloseBtn').onclick = closeDrawers;
  $('cartClearBtn').onclick = clearCartAction;

  $('locationBtn').onclick = () => openProfileModal(bootstrapAuthed);
  $('topAvatarBtn').onclick = () => openProfileModal(bootstrapAuthed);
  $('navSettingsBtn').onclick = () => openProfileModal(bootstrapAuthed);
  $('notifBtn').onclick = () => setView('orders');

  $('navDevMode').onclick = () => {
    state.devMode = !state.devMode;
    localStorage.setItem('tg_dev_mode', state.devMode ? '1' : '0');
    showToast(state.devMode ? 'Developer Mode enabled' : 'Developer Mode hidden', 'info', 2000);
    if (state.devMode) setView('dev');
    else setView('chat');
  };

  $('themeToggleBtn').onclick = () => {
    const cur = document.documentElement.getAttribute('data-theme');
    applyTheme(cur === 'dark' ? 'light' : 'dark');
    renderSidebar();
  };

  $('logoutBtn').onclick = async () => {
    if (liveAbort) liveAbort.abort();
    stopSpeaking();
    await apiFetch('logout', {}, 'POST', { ignoreAuthRedirect: true }).catch(() => {});
    clearSession();
    showAuthScreen('login', bootstrapAuthed);
  };

  // Composer
  const input = $('composerInput');
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = Math.min(132, input.scrollHeight) + 'px';
  });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!state.busy) submitChat(input.value);
    } else if (e.key === 'Escape') {
      closeDrawers();
    }
  });
  $('composerForm').onsubmit = e => {
    e.preventDefault();
    if (state.busy) stopGeneration();
    else submitChat(input.value);
  };
  $('composerPrefBtn').onclick = () => openProfileModal(bootstrapAuthed);
  $('composerMicBtn').onclick = () =>
    toggleVoiceInput({
      micBtn: $('composerMicBtn'),
      textarea: input,
      onStateChange: rec => { $('voiceWave').hidden = !rec; },
    });

  // Rotating subtle placeholders when empty
  setInterval(() => {
    if (!input.value && document.activeElement !== input) {
      placeholderIdx = (placeholderIdx + 1) % PLACEHOLDERS.length;
      input.placeholder = PLACEHOLDERS[placeholderIdx];
    }
  }, 4500);

  // Scroll-to-latest visibility
  $('viewScroll').addEventListener('scroll', () => {
    if (state.view !== 'chat') return;
    const sc = $('viewScroll');
    const dist = sc.scrollHeight - sc.scrollTop - sc.clientHeight;
    $('scrollLatestBtn').hidden = dist < 180;
  });
  $('scrollLatestBtn').onclick = () => scrollChat(true);

  // Global dialog close buttons & Escape
  document.querySelectorAll('[data-close-dialog]').forEach(btn => {
    btn.addEventListener('click', () => {
      const dlg = btn.closest('dialog');
      if (dlg) dlg.close();
    });
  });

  // Global auth-expired & open-auth events
  window.addEventListener('tg:auth-expired', () => {
    if (liveAbort) liveAbort.abort();
    showToast('Your session expired. Please sign in again.', 'warning');
    showAuthScreen('login', bootstrapAuthed);
  });
  window.addEventListener('tg:open-auth', e => showAuthScreen(e.detail || 'login', bootstrapAuthed));

  // React to state updates
  subscribe(topic => {
    if (topic === 'cart' || topic === 'sync' || topic === 'profile' || topic === 'orders') {
      renderCartPanel({
        onExplore: () => setView('discover'),
        onReview: () => submitChat('preview'),
        onOpenOrders: () => setView('orders'),
      });
      renderTopbar();
      if (topic === 'cart' && (state.view === 'discover' || state.view === 'restaurants')) {
        // Keep cart count in sync without losing scroll position
      }
      if (topic === 'orders' && (state.view === 'orders' || state.view === 'history')) {
        renderCenter();
      }
    }
    if (topic === 'profile' || topic === 'sync') renderSidebar();
  });

  // System theme change listener
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    if (state.theme === 'system') applyTheme('system');
  });
}

applyTheme(state.theme);
wireEvents();
bootstrapAuthed();
