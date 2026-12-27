/* Right Sidebar — Smart Live Cart Panel & Floating Mobile Cart Pill */

import { apiJson } from './api.js';
import { mutateCartDish } from './food-cards.js';
import { emit, state } from './state.js';
import {
  baseDishName,
  createDietMark,
  createFoodImg,
  dishVariant,
  el,
  formatINR,
  getDishImage,
  iconEl,
  showToast,
} from './utilities.js';

let prevCount = 0;

export function renderCartPanel(callbacks = {}) {
  const { onExplore, onReview, onOpenOrders } = callbacks;
  const countEl = document.getElementById('cartCount');
  const scrollEl = document.getElementById('cartScroll');
  const footEl = document.getElementById('cartFoot');
  const clearBtn = document.getElementById('cartClearBtn');
  const mobileBar = document.getElementById('mobileCartBar');

  if (!scrollEl || !footEl) return;

  const cart = state.cart || { items: [], total: 0, eta_minutes: 0, budget: 500, conflicts: [] };
  const items = cart.items || [];
  const totalQty = items.reduce((sum, i) => sum + Number(i.quantity || 0), 0);

  if (countEl) {
    countEl.textContent = String(totalQty);
    if (totalQty !== prevCount) {
      countEl.classList.remove('anim-pop');
      void countEl.offsetWidth;
      countEl.classList.add('anim-pop');
      prevCount = totalQty;
    }
  }
  if (clearBtn) clearBtn.hidden = !items.length;

  // Mobile floating cart summary pill
  if (mobileBar) {
    if (totalQty > 0 && state.view !== 'orders') {
      mobileBar.hidden = false;
      mobileBar.replaceChildren(
        el('span', { text: `${totalQty} item${totalQty === 1 ? '' : 's'} · ${formatINR(cart.total)}` }),
        el('span', { style: 'display:inline-flex;align-items:center;gap:4px' }, 'View cart', iconEl('chevronRight', 16)),
      );
    } else {
      mobileBar.hidden = true;
    }
  }

  scrollEl.replaceChildren();
  footEl.replaceChildren();

  // Active live order shortcut inside cart sidebar
  if (state.activeOrder && !['CANCELLED', 'DELIVERED'].includes(state.activeOrder.status)) {
    const o = state.activeOrder;
    const statusTxt = String(o.status || '').replaceAll('_', ' ');
    scrollEl.append(
      el('button', {
        type: 'button',
        class: 'cart-live-order',
        onclick: () => onOpenOrders && onOpenOrders(),
      },
        el('div', { style: 'display:flex;justify-content:space-between;align-items:center;width:100%' },
          el('b', { text: 'Live Order · ' + statusTxt }),
          iconEl('chevronRight', 15),
        ),
        el('span', { text: `${o.restaurant} · ${formatINR(o.total)}` }),
      ),
    );
  }

  if (!items.length) {
    scrollEl.append(
      el('div', { class: 'empty-state' },
        el('div', { class: 'empty-state-icon' }, iconEl('bag', 26)),
        el('h3', { text: 'Your cart is waiting' }),
        el('p', { text: 'Add something delicious to get started.' }),
        el('button', {
          type: 'button',
          class: 'btn btn-soft',
          onclick: () => onExplore && onExplore(),
        }, iconEl('compass', 15), 'Explore food'),
      ),
    );
    renderPrefPills(scrollEl);
    return;
  }

  // Conflicts alert if profile/constraint changed
  if (cart.conflicts && cart.conflicts.length) {
    scrollEl.append(
      el('div', { class: 'cart-conflict-box', role: 'alert' },
        ...cart.conflicts.map(msg => el('div', { text: msg })),
      ),
    );
  }

  // Restaurant banner
  if (cart.restaurant) {
    scrollEl.append(
      el('div', { class: 'cart-rest-banner' },
        iconEl('store', 18),
        el('div', {},
          el('b', { text: cart.restaurant }),
          el('span', { text: `Estimated delivery: ${cart.eta_minutes || 0} min` }),
        ),
      ),
    );
  }

  // Cart items list
  const list = el('div', { class: 'cart-items' });
  for (const item of items) {
    const variant = dishVariant(item.name);
    const baseName = baseDishName(item.name);
    const row = el('div', { class: 'cart-item' });
    row.append(createFoodImg(getDishImage(item.name), baseName, 'cart-thumb'));

    const info = el('div', { class: 'cart-item-info' });
    info.append(
      el('div', { class: 'cart-item-top' },
        el('div', { class: 'cart-item-name' }, createDietMark(item.veg_type), el('span', { text: baseName })),
        el('button', {
          type: 'button',
          class: 'btn-icon',
          style: 'width:26px;height:26px',
          'aria-label': `Remove ${item.name}`,
          title: 'Remove item',
          onclick: () => mutateCartDish(item.id, 0, 'set'),
        }, iconEl('x', 14)),
      ),
    );
    if (variant) {
      info.append(el('div', { class: 'cart-item-variant', text: variant }));
    }

    const bottom = el('div', { class: 'cart-item-bottom' });
    bottom.append(el('span', { class: 'muted', style: 'font-size:12px', text: `${formatINR(item.price)} each` }));

    const stepper = el('div', { class: 'qty-stepper', style: 'height:30px' },
      el('button', {
        type: 'button',
        style: 'width:26px;height:30px',
        'aria-label': `Decrease ${item.name}`,
        text: '−',
        onclick: () => mutateCartDish(item.id, item.quantity - 1, 'set'),
      }),
      el('span', { text: String(item.quantity) }),
      el('button', {
        type: 'button',
        style: 'width:26px;height:30px',
        'aria-label': `Increase ${item.name}`,
        text: '+',
        onclick: () => mutateCartDish(item.id, item.quantity + 1, 'set'),
      }),
    );

    const right = el('div', { style: 'display:flex;align-items:center;gap:8px' },
      stepper,
      el('span', { class: 'cart-item-price', text: formatINR(item.price * item.quantity) }),
    );
    bottom.append(right);
    info.append(bottom);
    row.append(info);
    list.append(row);
  }
  scrollEl.append(list);

  // Budget progress indicator (uses explicit active limit if set, else profile budget)
  const cap = Number(cart.limit || cart.budget || state.profile?.budget || 0);
  if (cap > 0) {
    const pct = Math.min(100, Math.round((cart.total / cap) * 100));
    const cls = cart.total > cap ? 'over' : pct >= 80 ? 'warn' : '';
    const label = cart.limit ? `active limit` : `budget`;
    scrollEl.append(
      el('div', { class: 'budget-card' },
        el('div', { class: 'budget-row' },
          el('span', { text: `${formatINR(cart.total)} of ${formatINR(cap)} ${label}` }),
          el('span', {
            style: cart.total > cap ? 'color:var(--danger)' : pct >= 80 ? 'color:var(--warning)' : 'color:var(--success-text)',
            text: `${pct}%`,
          }),
        ),
        el('div', { class: 'budget-track' }, el('div', { class: `budget-fill ${cls}`, style: `width:${pct}%` })),
      ),
    );
  }

  // Bill summary — strictly real backend values (never invent delivery fees/taxes/discounts)
  scrollEl.append(
    el('div', { class: 'bill-summary' },
      el('div', { class: 'bill-row' }, el('span', { text: 'Item subtotal' }), el('span', { text: formatINR(cart.total) })),
      el('div', { class: 'bill-row' }, el('span', { text: 'Estimated delivery' }), el('span', { text: `${cart.eta_minutes || 0} min` })),
      el('div', { class: 'bill-row total' }, el('span', { text: 'Total' }), el('span', { text: formatINR(cart.total) })),
    ),
  );

  renderPrefPills(scrollEl);

  // Checkout trigger — runs preview workflow only (never places order directly!)
  const reviewBtn = el('button', {
    type: 'button',
    class: 'btn btn-primary btn-full',
    disabled: !items.length || cart.can_checkout === false || state.busy,
    onclick: () => onReview && onReview(),
  }, `Review order · ${formatINR(cart.total)}`);

  footEl.append(reviewBtn);
  if (cart.can_checkout === false) {
    footEl.append(el('div', { class: 'muted', style: 'font-size:11.5px;text-align:center', text: 'Resolve cart conflicts to proceed.' }));
  }
}

function renderPrefPills(parent) {
  if (!state.profile) return;
  const pills = el('div', { class: 'pref-pills' });
  pills.append(el('span', { class: 'pill', text: state.profile.diet }));
  for (const a of state.profile.allergens || []) {
    pills.append(el('span', { class: 'pill pill-amber', text: `No ${a.replace('_', ' ')}` }));
  }
  if (state.cart?.limit) {
    pills.append(el('span', { class: 'pill pill-orange', text: `Limit ${formatINR(state.cart.limit)}` }));
  }
  parent.append(pills);
}

export async function clearCartAction() {
  if (!state.token || !(state.cart?.items || []).length) return;
  try {
    const res = await apiJson('cart', undefined, 'DELETE');
    state.cart = res;
    state.pendingConfirmationId = null;
    emit('cart');
    showToast('Cart cleared', 'info', 2000);
  } catch (e) {
    showToast(e.message, 'error');
  }
}
