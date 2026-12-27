/* Order Confirmation Card, Success Card, Real-Time Tracking Stepper, History & Group Order */

import { apiJson } from './api.js';
import { emit, state } from './state.js';
import {
  createFoodImg,
  el,
  formatINR,
  getDishImage,
  iconEl,
  showToast,
} from './utilities.js';

const STAGES = [
  { key: 'PLACED', label: 'Order placed', icon: 'receipt' },
  { key: 'ACCEPTED', label: 'Restaurant accepted', icon: 'checkCircle' },
  { key: 'PREPARING', label: 'Preparing your food', icon: 'chef' },
  { key: 'OUT_FOR_DELIVERY', label: 'Out for delivery', icon: 'bike' },
  { key: 'DELIVERED', label: 'Delivered', icon: 'home' },
];

export function createConfirmCard(result, callbacks = {}) {
  const { onConfirm, onEditCart, onCancelCheckout } = callbacks;
  const cart = result.cart || state.cart || { items: [], total: 0, eta_minutes: 0 };
  const confId = result.confirmation_id;
  const isSecond = result.kind === 'again';
  const expired = Boolean(cart.expires_at && Date.now() / 1000 >= cart.expires_at);

  const card = el('div', {
    class: `confirm-card anim-card${expired ? ' obsolete' : ''}`,
    'data-confirmation-card': confId || '',
  });

  const head = el('div', { class: 'confirm-head' },
    el('div', {},
      el('h3', { text: isSecond ? 'Second Confirmation Required' : 'Review Your Order' }),
      el('p', { text: `${cart.restaurant || 'Order summary'} · ${state.profile?.address || state.profile?.city || ''}` }),
    ),
    el('span', { class: `pill ${isSecond ? 'pill-amber' : 'pill-orange'}`, text: isSecond ? 'Final check' : 'Ready' }),
  );
  card.append(head);

  if (!isSecond && (cart.items || []).length) {
    const itemsBox = el('div', { class: 'confirm-items' });
    for (const it of cart.items) {
      itemsBox.append(
        el('div', { class: 'confirm-item-row' },
          createFoodImg(getDishImage(it.name), it.name),
          el('div', { class: 'ci-meta' },
            el('div', { class: 'ci-name', text: `${it.quantity} × ${it.name}` }),
            el('div', { class: 'ci-sub', text: `${formatINR(it.price)} each` }),
          ),
          el('strong', { text: formatINR(it.price * it.quantity) }),
        ),
      );
    }
    card.append(itemsBox);
  }

  const summary = el('div', { class: 'confirm-summary' },
    el('div', { class: 'confirm-stat' }, el('span', { text: 'Total to pay' }), el('strong', { text: formatINR(cart.total || state.cart?.total || 0) })),
    el('div', { class: 'confirm-stat' }, el('span', { text: 'Estimated delivery' }), el('strong', { text: `${cart.eta_minutes || state.cart?.eta_minutes || 0} min` })),
  );
  card.append(summary);

  if (isSecond) {
    card.append(
      el('div', { class: 'confirm-warn' }, iconEl('alert', 16), el('span', { text: result.text })),
    );
  } else if (cart.requires_second_confirmation || cart.over_budget) {
    card.append(
      el('div', { class: 'confirm-warn' },
        iconEl('alert', 16),
        el('span', { text: 'This order exceeds your budget or ₹2,000, so a second approval will be requested.' }),
      ),
    );
  }

  if (expired) {
    card.append(
      el('div', { class: 'confirm-warn danger' },
        iconEl('alert', 16),
        el('span', { text: 'Your order preview has expired. Please review it again.' }),
      ),
    );
  }

  const confirmBtn = el('button', {
    type: 'button',
    class: 'btn btn-primary',
    disabled: expired || !confId,
    onclick: async () => {
      if (state.pendingConfirmationId !== confId) {
        showToast('Your order preview has expired. Please review it again.', 'warning');
        markObsolete(card);
        return;
      }
      confirmBtn.disabled = true;
      confirmBtn.replaceChildren(el('span', { class: 'spinner' }), 'Confirming…');
      await onConfirm(confId, card);
    },
  }, iconEl('check', 16), isSecond ? 'Confirm Again' : 'Confirm Order');

  const editBtn = el('button', {
    type: 'button',
    class: 'btn',
    disabled: expired,
    onclick: () => onEditCart && onEditCart(),
  }, 'Edit Cart');

  const cancelBtn = el('button', {
    type: 'button',
    class: 'btn btn-ghost',
    disabled: expired,
    onclick: () => {
      markObsolete(card);
      onCancelCheckout && onCancelCheckout();
    },
  }, 'Cancel Checkout');

  card.append(el('div', { class: 'confirm-actions' }, confirmBtn, editBtn, cancelBtn));
  return card;
}

export function markAllConfirmCardsObsolete() {
  document.querySelectorAll('[data-confirmation-card]').forEach(card => markObsolete(card));
}

function markObsolete(card) {
  card.classList.add('obsolete');
  card.querySelectorAll('button').forEach(b => (b.disabled = true));
}

export function createOrderSuccessCard(order, onTrack) {
  const card = el('div', { class: 'order-success-card anim-card' });
  const checkSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  checkSvg.setAttribute('viewBox', '0 0 24 24');
  checkSvg.setAttribute('width', '24');
  checkSvg.setAttribute('height', '24');
  checkSvg.setAttribute('fill', 'none');
  checkSvg.setAttribute('stroke', 'currentColor');
  checkSvg.setAttribute('stroke-width', '2.6');
  checkSvg.setAttribute('stroke-linecap', 'round');
  checkSvg.setAttribute('stroke-linejoin', 'round');
  const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  p.setAttribute('d', 'M5 12.5l4.5 4.5L19 7.5');
  p.setAttribute('class', 'check-draw');
  checkSvg.append(p);

  card.append(
    el('div', { class: 'success-badge-row' },
      el('div', { class: 'success-circle' }, checkSvg),
      el('div', {},
        el('h3', { style: 'font-size:17px;font-weight:800', text: 'Order placed successfully' }),
        el('div', { class: 'tracker-order-id', text: `Order #${order.order_id}` }),
      ),
    ),
    el('div', { class: 'confirm-summary' },
      el('div', { class: 'confirm-stat' }, el('span', { text: 'Restaurant' }), el('strong', { style: 'font-size:14px', text: order.restaurant })),
      el('div', { class: 'confirm-stat' }, el('span', { text: 'Total paid (simulated)' }), el('strong', { text: formatINR(order.total) })),
    ),
    el('button', {
      type: 'button',
      class: 'btn btn-soft btn-full',
      onclick: () => onTrack && onTrack(),
    }, iconEl('bike', 16), 'Track live order'),
  );
  return card;
}

export function renderOrdersView(container, callbacks = {}) {
  const { onReorder, onExplore } = callbacks;
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner wide anim-rise' });

  wrap.append(
    el('div', { class: 'page-hero' },
      el('div', {},
        el('h1', { text: state.view === 'history' ? 'Order History' : 'My Orders' }),
        el('p', { text: 'Live updates from your Twiggy Genie orders. Simulated delivery, no real payments.' }),
      ),
    ),
  );

  // Live tracker for active order
  if (state.activeOrder && state.view !== 'history') {
    const o = state.activeOrder;
    const tracker = el('div', { class: 'tracker-card' });
    const statusLabel = String(o.status || '').replaceAll('_', ' ');
    const pillCls = o.status === 'CANCELLED' ? 'pill-red' : o.status === 'DELIVERED' ? 'pill-green' : 'pill-orange';

    tracker.append(
      el('div', { class: 'tracker-head' },
        el('div', {},
          el('h2', { text: o.restaurant }),
          el('div', { class: 'tracker-order-id', text: `Order #${o.order_id} · ${formatINR(o.total)} · ETA ${o.eta_minutes} min` }),
        ),
        el('span', { class: `pill ${pillCls}`, text: statusLabel }),
      ),
    );

    if (o.status === 'CANCELLED') {
      tracker.append(
        el('div', { class: 'confirm-warn danger' }, iconEl('alert', 16), el('span', { text: 'This order was cancelled.' })),
      );
    } else {
      const idx = STAGES.findIndex(s => s.key === o.status);
      const stepper = el('div', { class: 'stepper-horiz', role: 'list', 'aria-label': 'Order progress' });
      STAGES.forEach((st, i) => {
        const cls = i < idx ? 'done' : i === idx ? 'active' : '';
        stepper.append(
          el('div', { class: `step-node ${cls}`, role: 'listitem' },
            el('div', { class: 'step-icon' }, iconEl(i < idx ? 'check' : st.icon, 18)),
            el('span', { class: 'step-label', text: st.label }),
          ),
        );
      });
      tracker.append(stepper);
    }

    // Items inside live tracker
    const itemsText = (o.items || []).map(i => `${i.quantity} × ${i.name}`).join(', ');
    tracker.append(el('div', { class: 'secondary', style: 'font-size:13.5px', text: `Items: ${itemsText}` }));

    const canCancel = ['PLACED', 'ACCEPTED'].includes(o.status);
    if (canCancel) {
      tracker.append(
        el('div', { style: 'display:flex;gap:10px;align-items:center;flex-wrap:wrap' },
          el('button', {
            type: 'button',
            class: 'btn btn-danger btn-sm',
            onclick: () => openCancelOrderDialog(o, () => renderOrdersView(container, callbacks)),
          }, iconEl('x', 14), 'Cancel order'),
          el('span', { class: 'muted', style: 'font-size:12px', text: 'Cancellation is available before preparation starts.' }),
        ),
      );
    } else if (!['CANCELLED', 'DELIVERED'].includes(o.status)) {
      tracker.append(
        el('div', { class: 'muted', style: 'font-size:12.5px', text: 'The restaurant has started preparing or dispatched your order, so cancellation is no longer available.' }),
      );
    }

    wrap.append(tracker);
  }

  // Order history list
  const orders = state.orders || [];
  if (!orders.length) {
    wrap.append(
      el('div', { class: 'empty-state' },
        el('div', { class: 'empty-state-icon' }, iconEl('receipt', 24)),
        el('h3', { text: 'No orders yet' }),
        el('p', { text: 'When you place an order, you can track it live and reorder here.' }),
        el('button', { type: 'button', class: 'btn btn-primary', onclick: () => onExplore && onExplore() }, 'Explore food'),
      ),
    );
  } else {
    wrap.append(el('div', { class: 'section-head' }, el('h3', { text: 'All orders' })));
    const list = el('div', { class: 'orders-list' });
    for (const o of orders) {
      const statusLabel = String(o.status || '').replaceAll('_', ' ');
      const pillCls = o.status === 'CANCELLED' ? 'pill-red' : o.status === 'DELIVERED' ? 'pill-green' : 'pill-orange';
      const itemsText = (o.items || []).map(i => `${i.quantity} × ${i.name}`).join(', ');
      list.append(
        el('div', { class: 'order-card' },
          el('div', { class: 'order-card-head' },
            el('div', {},
              el('h3', { text: o.restaurant }),
              el('div', { class: 'tracker-order-id', text: `#${o.order_id}` }),
            ),
            el('span', { class: `pill ${pillCls}`, text: statusLabel }),
          ),
          el('div', { class: 'order-card-items', text: itemsText }),
          el('div', { class: 'order-card-foot' },
            el('strong', { text: formatINR(o.total) }),
            el('div', { style: 'display:flex;gap:8px' },
              ['PLACED', 'ACCEPTED'].includes(o.status)
                ? el('button', {
                    type: 'button',
                    class: 'btn btn-danger btn-sm',
                    onclick: () => openCancelOrderDialog(o, () => renderOrdersView(container, callbacks)),
                  }, 'Cancel')
                : null,
              o.status !== 'CANCELLED'
                ? el('button', {
                    type: 'button',
                    class: 'btn btn-soft btn-sm',
                    onclick: () => onReorder && onReorder(o),
                  }, iconEl('refresh', 14), 'Reorder')
                : null,
            ),
          ),
        ),
      );
    }
    wrap.append(list);
  }

  container.append(wrap);
}

export function openCancelOrderDialog(order, onCancelled) {
  const dlg = document.getElementById('confirmCancelDialog');
  if (!dlg) return;
  document.getElementById('cancelOrderSummary').textContent =
    `Cancel order #${order.order_id.slice(0, 10)} from ${order.restaurant} (${formatINR(order.total)})? This cannot be undone.`;
  const errEl = document.getElementById('cancelOrderErr');
  errEl.textContent = '';
  const confirmBtn = document.getElementById('confirmCancelOrderBtn');
  confirmBtn.disabled = false;
  confirmBtn.onclick = async () => {
    confirmBtn.disabled = true;
    try {
      const updated = await apiJson(`orders/${encodeURIComponent(order.order_id)}/cancel`, {}, 'POST');
      state.activeOrder = updated;
      state.orders = (state.orders || []).map(o => (o.order_id === updated.order_id ? updated : o));
      dlg.close();
      showToast('Order cancelled', 'info');
      emit('orders');
      if (onCancelled) onCancelled();
    } catch (e) {
      errEl.textContent = e.message;
      confirmBtn.disabled = false;
    }
  };
  dlg.showModal();
}

export async function renderGroupView(container) {
  container.replaceChildren();
  const wrap = el('div', { class: 'view-inner anim-rise' });
  wrap.append(
    el('div', { class: 'page-hero' },
      el('div', {},
        el('h1', { text: 'Group Order' }),
        el('p', { text: 'Share a link so friends can add dishes from one open kitchen with individual diet & allergen checks.' }),
      ),
    ),
  );

  const panel = el('div', { class: 'group-panel' });
  const titleInput = el('input', { class: 'input', id: 'gpTitle', value: 'Team Lunch', maxlength: '120', required: true });
  const restSelect = el('select', { class: 'select', id: 'gpRest', required: true });
  const limitInput = el('input', { class: 'input', id: 'gpLimit', type: 'number', min: '1', max: '500000', placeholder: 'Optional total limit (₹)' });
  const errBox = el('div', { class: 'err-text', role: 'alert' });
  const shareBox = el('div', { class: 'group-share-box', hidden: true });

  const openRests = (state.restaurants || []).filter(r => r.is_open);
  if (!openRests.length) {
    restSelect.append(el('option', { value: '', text: 'Loading open kitchens…' }));
    apiJson('restaurants').then(data => {
      state.restaurants = data.restaurants || [];
      restSelect.replaceChildren();
      for (const r of state.restaurants.filter(x => x.is_open)) {
        const opt = el('option', { value: r.id, text: `${r.name} (${r.cuisine} · ${Number(r.rating).toFixed(1)})` });
        restSelect.append(opt);
      }
    }).catch(e => (errBox.textContent = e.message));
  } else {
    for (const r of openRests) {
      restSelect.append(el('option', { value: r.id, text: `${r.name} (${r.cuisine} · ${Number(r.rating).toFixed(1)})` }));
    }
  }

  const form = el('form', {
    onsubmit: async e => {
      e.preventDefault();
      errBox.textContent = '';
      try {
        const lim = limitInput.value ? Number(limitInput.value) : null;
        const g = await apiJson('group', {
          restaurant_id: restSelect.value,
          title: titleInput.value.trim() || 'Group Order',
          spending_limit: lim,
        });
        const url = `${location.origin}/group/${g.id}`;
        const linkInput = el('input', { class: 'input', value: url, readonly: true });
        shareBox.hidden = false;
        shareBox.replaceChildren(
          el('div', { style: 'font-weight:700;font-size:13.5px', text: 'Shareable group link ready' }),
          linkInput,
          el('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' },
            el('button', {
              type: 'button',
              class: 'btn',
              onclick: async () => {
                await navigator.clipboard.writeText(url).catch(() => {});
                showToast('Group link copied', 'success', 2000);
              },
            }, iconEl('copy', 15), 'Copy link'),
            el('button', {
              type: 'button',
              class: 'btn btn-primary',
              onclick: () => window.open(url, '_blank'),
            }, iconEl('share', 15), 'Open group page'),
          ),
        );
      } catch (err) {
        errBox.textContent = err.message;
      }
    },
  },
    el('div', { class: 'field' }, el('label', { for: 'gpTitle', text: 'Group title' }), titleInput),
    el('div', { class: 'form-grid-2' },
      el('div', { class: 'field' }, el('label', { for: 'gpRest', text: 'Open restaurant' }), restSelect),
      el('div', { class: 'field' }, el('label', { for: 'gpLimit', text: 'Optional spending limit (₹)' }), limitInput),
    ),
    errBox,
    el('button', { type: 'submit', class: 'btn btn-primary' }, iconEl('users', 16), 'Create shareable link'),
  );

  panel.append(form, shareBox);
  wrap.append(panel);
  container.append(wrap);
}
