/* Reusable interactive food recommendation cards, carousel & restaurant cards */

import { apiJson } from './api.js';
import { emit, state } from './state.js';
import {
  createDietMark,
  createFoodImg,
  el,
  formatINR,
  getCuisineImage,
  getDishImage,
  iconEl,
  showToast,
  spiceLabel,
} from './utilities.js';

function getCartQty(dishId) {
  const item = (state.cart?.items || []).find(i => i.id === dishId);
  return item ? Number(item.quantity || 0) : 0;
}

function getFavRecord(kind, targetId) {
  return (state.favourites || []).find(f => f.kind === kind && f.target_id === targetId) || null;
}

export async function toggleFavourite(kind, targetId, btn) {
  if (!state.token) {
    window.dispatchEvent(new CustomEvent('tg:open-auth', { detail: 'login' }));
    return;
  }
  btn.disabled = true;
  try {
    const existing = getFavRecord(kind, targetId);
    if (existing) {
      await apiJson(`favourites/${existing.id}`, undefined, 'DELETE');
      state.favourites = state.favourites.filter(f => f.id !== existing.id);
      btn.classList.remove('active');
      btn.setAttribute('aria-pressed', 'false');
      showToast('Removed from favourites', 'info', 2000);
    } else {
      const created = await apiJson('favourites', { kind, target_id: targetId }, 'POST');
      // Refresh full favourites list so eligibility/metadata match backend
      const list = await apiJson('favourites').catch(() => ({ favourites: [...state.favourites, { ...created, kind, target_id: targetId }] }));
      state.favourites = list.favourites || [];
      btn.classList.add('active');
      btn.setAttribute('aria-pressed', 'true');
      showToast('Saved to favourites', 'success', 2000);
    }
    emit('favourites');
  } catch (e) {
    showToast(e.message, 'error');
  } finally {
    btn.disabled = false;
  }
}

export async function mutateCartDish(dishId, quantity, mode = 'set') {
  if (!state.token) {
    window.dispatchEvent(new CustomEvent('tg:open-auth', { detail: 'login' }));
    return false;
  }
  try {
    const updated = await apiJson('add_to_cart/invoke', {
      dish_id: dishId,
      quantity,
      mode,
      max_total: state.cart?.limit ?? null,
    });
    state.cart = updated;
    state.pendingConfirmationId = null;
    emit('cart');
    return true;
  } catch (e) {
    showToast(e.message, 'error', 4200);
    return false;
  }
}

export function createFoodCard(dish, opts = {}) {
  const { grid = false, animationDelay = 0, onAfterAdd = null } = opts;
  const imgSrc = getDishImage(dish.name, dish.cuisine || '');
  const fav = getFavRecord('dish', dish.id);
  const vegType = dish.veg_type || 'veg';

  const card = el('article', {
    class: `food-card anim-card${grid ? ' grid-card' : ''}`,
    style: animationDelay ? `animation-delay:${animationDelay}ms` : '',
    'data-dish-id': dish.id,
  });

  const media = el('div', { class: 'food-card-media' });
  media.append(createFoodImg(imgSrc, `${dish.name} (representative photo)`));

  // Only show verified backend reason badge when actually provided
  if (dish.reason) {
    media.append(el('span', { class: 'food-card-badge', text: dish.reason.split(' · ')[0] }));
  }

  const favBtn = el('button', {
    type: 'button',
    class: `fav-btn${fav ? ' active' : ''}`,
    'aria-label': `${fav ? 'Remove' : 'Save'} ${dish.name} ${fav ? 'from' : 'to'} favourites`,
    'aria-pressed': String(Boolean(fav)),
    title: fav ? 'Remove favourite' : 'Save favourite',
    onclick: ev => {
      ev.stopPropagation();
      toggleFavourite('dish', dish.id, favBtn);
    },
  }, iconEl('heart', 16));
  media.append(favBtn);

  const body = el('div', { class: 'food-card-body' });
  body.append(
    el('div', { class: 'food-card-title-row' },
      createDietMark(vegType),
      el('h4', { class: 'food-card-title', text: dish.name }),
    ),
  );
  if (dish.restaurant_name) {
    body.append(el('div', { class: 'food-card-rest', text: dish.restaurant_name }));
  }

  const meta = el('div', { class: 'food-card-meta' });
  if (dish.rating != null) {
    meta.append(
      el('span', { style: 'display:inline-flex;align-items:center;gap:3px;color:var(--success-text);font-weight:700' },
        iconEl('star', 12),
        String(Number(dish.rating).toFixed(1)),
      ),
    );
  }
  if (dish.eta_minutes != null) {
    if (meta.childNodes.length) meta.append(el('span', { class: 'dot' }));
    meta.append(el('span', { text: `${dish.eta_minutes} min` }));
  }
  if (dish.spice_level != null) {
    if (meta.childNodes.length) meta.append(el('span', { class: 'dot' }));
    meta.append(el('span', { text: spiceLabel(dish.spice_level) }));
  }
  body.append(meta);

  if (dish.jain_friendly) {
    body.append(el('div', {}, el('span', { class: 'pill pill-green', style: 'font-size:11px;padding:2px 8px', text: 'Jain-friendly' })));
  }

  const foot = el('div', { class: 'food-card-foot' });
  foot.append(el('span', { class: 'food-price', text: formatINR(dish.price) }));

  const actionSlot = el('div', {});
  renderCardAction(actionSlot, dish, onAfterAdd);
  foot.append(actionSlot);

  body.append(foot);
  card.append(media, body);
  return card;
}

function renderCardAction(slot, dish, onAfterAdd) {
  slot.replaceChildren();
  const qty = getCartQty(dish.id);
  if (qty > 0) {
    const minusBtn = el('button', {
      type: 'button',
      'aria-label': `Decrease quantity of ${dish.name}`,
      text: '−',
      onclick: async () => {
        minusBtn.disabled = true;
        await mutateCartDish(dish.id, qty - 1, 'set');
        renderCardAction(slot, dish, onAfterAdd);
      },
    });
    const plusBtn = el('button', {
      type: 'button',
      'aria-label': `Increase quantity of ${dish.name}`,
      text: '+',
      onclick: async () => {
        plusBtn.disabled = true;
        await mutateCartDish(dish.id, qty + 1, 'set');
        renderCardAction(slot, dish, onAfterAdd);
      },
    });
    slot.append(el('div', { class: 'qty-stepper' }, minusBtn, el('span', { text: String(qty) }), plusBtn));
    return;
  }

  const addBtn = el('button', {
    type: 'button',
    class: 'add-btn',
    onclick: async () => {
      addBtn.disabled = true;
      const ok = await mutateCartDish(dish.id, 1, 'add');
      if (ok) {
        showToast(`Added ${dish.name} to cart`, 'success', 2000);
        if (onAfterAdd) onAfterAdd(dish);
        renderCardAction(slot, dish, onAfterAdd);
      } else {
        addBtn.disabled = false;
      }
    },
  }, iconEl('plus', 14), 'Add');
  slot.append(addBtn);
}

export function createFoodCarousel(dishes, opts = {}) {
  const wrap = el('div', { class: 'recs-wrap' });
  const track = el('div', { class: 'recs-track', role: 'list', 'aria-label': opts.label || 'Food recommendations' });
  dishes.forEach((d, idx) => {
    const card = createFoodCard(d, { ...opts, animationDelay: idx * 55 });
    card.setAttribute('role', 'listitem');
    track.append(card);
  });
  wrap.append(track);

  if (dishes.length > 2) {
    const prev = el('button', {
      type: 'button',
      class: 'carousel-btn prev',
      'aria-label': 'Scroll left',
      onclick: () => track.scrollBy({ left: -260, behavior: 'smooth' }),
    }, iconEl('chevronLeft', 18));
    const next = el('button', {
      type: 'button',
      class: 'carousel-btn next',
      'aria-label': 'Scroll right',
      onclick: () => track.scrollBy({ left: 260, behavior: 'smooth' }),
    }, iconEl('chevronRight', 18));
    wrap.append(prev, next);
  }
  return wrap;
}

export function createRestaurantCard(rest, onOpen) {
  const imgSrc = getCuisineImage(rest.cuisine || '');
  const card = el('button', {
    type: 'button',
    class: 'rest-card anim-card',
    onclick: () => onOpen(rest),
  });
  const media = el('div', { class: 'rest-card-media' });
  media.append(createFoodImg(imgSrc, `${rest.name} — ${rest.cuisine}`));
  media.append(
    el('span', {
      class: `food-card-badge`,
      style: rest.is_open ? 'color:var(--success-text)' : 'color:var(--danger)',
      text: rest.is_open ? 'Open' : 'Closed',
    }),
  );

  const body = el('div', { class: 'rest-card-body' },
    el('div', { class: 'rest-card-title' },
      el('h3', { text: rest.name }),
      el('span', { class: 'rating-chip' }, iconEl('star', 12), String(Number(rest.rating || 0).toFixed(1))),
    ),
    el('div', { class: 'muted', style: 'font-size:13px', text: `${rest.cuisine} · ${rest.open_hours || 'Open daily'}` }),
  );
  card.append(media, body);
  return card;
}
