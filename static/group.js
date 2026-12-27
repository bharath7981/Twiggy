/* Redesigned Collaborative Group Order Page (preserves participant auth & host checkout) */

import {
  SUPPORTED_ALLERGENS,
  baseDishName,
  createDietMark,
  createFoodImg,
  el,
  formatINR,
  getDishImage,
  iconEl,
  spiceLabel,
} from './js/utilities.js';

const theme = localStorage.getItem('tg_theme') || 'light';
document.documentElement.setAttribute(
  'data-theme',
  theme === 'system' ? (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : theme,
);

const $ = id => document.getElementById(id);
const groupId = location.pathname.split('/').pop();
const token = sessionStorage.getItem('token') || '';
let participantToken = sessionStorage.getItem('gp_tok_' + groupId) || '';

function authHeaders(extra = {}) {
  const h = { ...extra };
  if (token) h.Authorization = 'Bearer ' + token;
  if (participantToken) h['X-Participant-Token'] = participantToken;
  return h;
}

for (const a of SUPPORTED_ALLERGENS) {
  const cb = el('input', { type: 'checkbox', value: a, onchange: refresh });
  $('pAllergens').append(el('label', { class: 'chip-select' }, cb, el('span', { text: a.replace('_', ' ') })));
}
$('pDiet').onchange = refresh;

function selectedAllergens() {
  return [...$('pAllergens').querySelectorAll('input:checked')].map(n => n.value);
}

async function refresh() {
  $('gErr').textContent = '';
  const diet = $('pDiet').value;
  const avoid = selectedAllergens().join(',');
  const r = await fetch(`/api/group/${encodeURIComponent(groupId)}?diet=${diet}&allergens=${encodeURIComponent(avoid)}`);
  if (!r.ok) {
    $('gTitle').textContent = 'Group order not found';
    $('gStatus').textContent = 'UNAVAILABLE';
    return;
  }
  const g = await r.json();
  $('gStatus').textContent = g.status;
  $('gStatus').className = `pill ${g.status === 'OPEN' ? 'pill-green' : 'pill-amber'}`;
  $('gTitle').textContent = g.title;
  $('gRest').textContent = `${g.restaurant.name} · ${g.restaurant.city} · ${g.restaurant.cuisine}`;
  $('gHostNote').textContent = `Host profile guardrails at checkout: ${g.host_diet}` +
    (g.host_allergens.length ? `, excluding ${g.host_allergens.join(', ')}` : '');
  $('gTotal').textContent = formatINR(g.total);
  $('gCount').textContent = String(g.items.reduce((n, i) => n + i.quantity, 0));

  const menuEl = $('gMenu');
  menuEl.replaceChildren();
  for (const d of g.menu) {
    const addBtn = el('button', {
      type: 'button',
      class: 'add-btn',
      disabled: g.status !== 'OPEN',
      onclick: async () => {
        $('gErr').textContent = '';
        const name = $('pName').value.trim();
        if (!name) {
          $('gErr').textContent = 'Please enter your name first.';
          $('pName').focus();
          return;
        }
        addBtn.disabled = true;
        const res = await fetch(`/api/group/${encodeURIComponent(groupId)}/items`, {
          method: 'POST',
          headers: authHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            participant_name: name,
            dish_id: d.id,
            quantity: 1,
            diet: $('pDiet').value,
            allergens: selectedAllergens(),
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          $('gErr').textContent = err.detail || 'Could not add item';
          addBtn.disabled = false;
          return;
        }
        const data = await res.json().catch(() => ({}));
        if (data.participant_token) {
          participantToken = data.participant_token;
          sessionStorage.setItem('gp_tok_' + groupId, participantToken);
        }
        refresh();
      },
    }, iconEl('plus', 14), 'Add');

    menuEl.append(
      el('article', { class: 'food-card grid-card' },
        el('div', { class: 'food-card-media' }, createFoodImg(getDishImage(d.name, g.restaurant.cuisine), baseDishName(d.name))),
        el('div', { class: 'food-card-body' },
          el('div', { class: 'food-card-title-row' }, createDietMark(d.veg_type), el('h4', { class: 'food-card-title', text: d.name })),
          el('div', { class: 'food-card-meta' },
            el('span', { text: spiceLabel(d.spice_level) }),
            d.allergens.length ? el('span', { text: '· ' + d.allergens.join(', ') }) : null,
          ),
          el('div', { class: 'food-card-foot' }, el('span', { class: 'food-price', text: formatINR(d.price) }), addBtn),
        ),
      ),
    );
  }

  const itemsEl = $('gItems');
  itemsEl.replaceChildren();
  if (!g.items.length) {
    itemsEl.append(el('p', { class: 'muted', style: 'font-size:13.5px', text: 'No dishes added yet.' }));
  } else {
    for (const it of g.items) {
      const box = el('div', { class: 'cart-item', style: 'flex-direction:column;gap:4px' },
        el('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:8px' },
          el('strong', { style: 'font-size:13.5px', text: `${it.quantity} × ${it.dish_name}` }),
          el('strong', { style: 'font-size:13.5px', text: formatINR(it.line_total) }),
        ),
        el('div', { class: 'muted', style: 'font-size:12px', text: `Added by ${it.participant_name} (${it.diet})` }),
        it.host_conflict ? el('div', { class: 'err-text', style: 'font-size:12px', text: it.host_conflict }) : null,
      );
      if (g.status === 'OPEN') {
        box.append(
          el('button', {
            type: 'button',
            class: 'btn btn-ghost btn-sm',
            style: 'align-self:flex-start',
            onclick: async () => {
              const dr = await fetch(`/api/group/${encodeURIComponent(groupId)}/items/${it.id}`, {
                method: 'DELETE',
                headers: authHeaders(),
              });
              if (!dr.ok) {
                const err = await dr.json().catch(() => ({}));
                $('gErr').textContent = err.detail || 'Not authorized to remove this item';
              }
              refresh();
            },
          }, iconEl('trash', 13), 'Remove'),
        );
      }
      itemsEl.append(box);
    }
  }
  if (g.participant_subtotals && g.participant_subtotals.length) {
    itemsEl.append(
      el('div', { class: 'muted', style: 'font-size:12px;margin-top:4px', text: 'Subtotals: ' + g.participant_subtotals.map(s => `${s.display_name} ${formatINR(s.subtotal)}`).join(' · ') }),
    );
  }
  if (g.spending_limit) {
    itemsEl.append(el('div', { class: 'pill pill-orange', style: 'align-self:flex-start', text: `Limit ${formatINR(g.spending_limit)}` }));
  }
}

$('loadToCart').onclick = async () => {
  $('gErr').textContent = '';
  if (!token) {
    $('gErr').textContent = 'Sign in as the host in the main Genie tab first.';
    return;
  }
  const res = await fetch(`/api/group/${encodeURIComponent(groupId)}/checkout`, {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + token },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    $('gErr').textContent = err.detail || 'Could not load group order into cart';
    return;
  }
  location.href = '/';
};

refresh();
setInterval(refresh, 5000);
