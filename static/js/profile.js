/* Profile & Preferences Modal (with cart-impact warning, theme & voice settings) */

import { apiJson } from './api.js';
import { applyTheme, emit, state } from './state.js';
import { SUPPORTED_ALLERGENS, SUPPORTED_CITIES, el, iconEl, showToast } from './utilities.js';

export function openProfileModal(onSaved = null) {
  const dlg = document.getElementById('profileDialog');
  const body = document.getElementById('profileDialogBody');
  if (!dlg || !body) return;
  body.replaceChildren();

  const p = state.profile || { city: 'Bengaluru', diet: 'veg', allergens: [], budget: 500, address: 'City centre', lat: null, lng: null };
  const errEl = el('div', { class: 'err-text', role: 'alert' });
  const hasCart = (state.cart?.items || []).length > 0;

  if (hasCart || state.pendingConfirmationId) {
    body.append(
      el('div', { class: 'confirm-warn', style: 'margin-bottom:14px' },
        iconEl('alert', 16),
        el('span', {
          text: 'Updating your profile invalidates any pending order preview and checks your existing cart against your new rules.',
        }),
      ),
    );
  }

  const nameInput = el('input', {
    class: 'input',
    id: 'profName',
    type: 'text',
    value: state.userName || '',
    maxlength: '80',
    placeholder: 'Display name (stored locally for greetings)',
  });
  const citySel = el('select', { class: 'select', id: 'profCity', name: 'city' },
    ...SUPPORTED_CITIES.map(c => el('option', { value: c, text: c, selected: c === p.city })),
  );
  const budgetInput = el('input', { class: 'input', id: 'profBudget', name: 'budget', type: 'number', min: '1', max: '100000', value: String(p.budget || 500), required: true });
  const addrInput = el('input', { class: 'input', id: 'profAddr', name: 'address', type: 'text', value: p.address || 'City centre', required: true });
  const latInput = el('input', { class: 'input', id: 'profLat', name: 'lat', type: 'number', step: 'any', value: p.lat ?? '', placeholder: 'Optional' });
  const lngInput = el('input', { class: 'input', id: 'profLng', name: 'lng', type: 'number', step: 'any', value: p.lng ?? '', placeholder: 'Optional' });

  const dietGrid = el('div', { class: 'diet-grid' },
    ...[
      { val: 'veg', label: 'Vegetarian' },
      { val: 'nonveg', label: 'Non-Veg' },
      { val: 'eggetarian', label: 'Eggetarian' },
      { val: 'jain', label: 'Jain' },
    ].map(d =>
      el('label', { class: 'diet-card' },
        el('input', { type: 'radio', name: 'diet', value: d.val, checked: p.diet === d.val }),
        el('span', { text: d.label }),
      ),
    ),
  );

  const allergenGroup = el('div', { class: 'chip-select-group' },
    ...SUPPORTED_ALLERGENS.map(a =>
      el('label', { class: 'chip-select' },
        el('input', { type: 'checkbox', name: 'allergens', value: a, checked: (p.allergens || []).includes(a) }),
        el('span', { text: a.replace('_', ' ') }),
      ),
    ),
  );

  const themeGroup = el('div', { class: 'chip-select-group' },
    ...[
      { val: 'light', label: 'Light' },
      { val: 'dark', label: 'Dark' },
      { val: 'system', label: 'System' },
    ].map(t =>
      el('label', { class: 'chip-select' },
        el('input', {
          type: 'radio',
          name: 'themePref',
          value: t.val,
          checked: state.theme === t.val,
          onchange: () => applyTheme(t.val),
        }),
        el('span', { text: t.label }),
      ),
    ),
  );

  const voiceLangSel = el('select', {
    class: 'select',
    id: 'profVoiceLang',
    onchange: e => {
      state.voiceLang = e.target.value;
      localStorage.setItem('tg_voice_lang', state.voiceLang);
    },
  },
    el('option', { value: 'en-IN', text: 'English (India)', selected: state.voiceLang === 'en-IN' }),
    el('option', { value: 'hi-IN', text: 'Hindi / Hinglish (IN)', selected: state.voiceLang === 'hi-IN' }),
  );

  const voiceReadCb = el('input', {
    type: 'checkbox',
    checked: state.voiceReadAloud,
    onchange: e => {
      state.voiceReadAloud = e.target.checked;
      localStorage.setItem('tg_voice_read', e.target.checked ? '1' : '0');
    },
  });

  const saveBtn = el('button', { type: 'submit', class: 'btn btn-primary btn-full', text: 'Save preferences' });

  const form = el('form', {
    onsubmit: async e => {
      e.preventDefault();
      errEl.textContent = '';
      const fd = new FormData(form);
      const lat = latInput.value ? Number(latInput.value) : null;
      const lng = lngInput.value ? Number(lngInput.value) : null;
      if ((lat === null) !== (lng === null)) {
        errEl.textContent = 'Provide both latitude and longitude, or leave both empty.';
        return;
      }
      saveBtn.disabled = true;
      saveBtn.replaceChildren(el('span', { class: 'spinner' }), 'Saving…');
      try {
        const nextProfile = {
          city: String(fd.get('city') || p.city),
          diet: String(fd.get('diet') || p.diet),
          allergens: fd.getAll('allergens').map(String),
          budget: Number(fd.get('budget') || 500),
          address: String(fd.get('address') || 'City centre').trim() || 'City centre',
          lat,
          lng,
        };
        await apiJson('profile?preserve_cart=true', nextProfile, 'PUT');
        state.profile = nextProfile;
        state.pendingConfirmationId = null;
        const cleanName = nameInput.value.trim();
        state.userName = cleanName;
        if (cleanName) localStorage.setItem('tg_user_name', cleanName);
        else localStorage.removeItem('tg_user_name');
        dlg.close();
        showToast('Preferences saved', 'success');
        emit('profile');
        if (onSaved) await onSaved();
      } catch (err) {
        errEl.textContent = err.message;
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save preferences';
      }
    },
  },
    el('div', { class: 'field' }, el('label', { for: 'profName', text: 'Name' }), nameInput),
    state.userEmail ? el('div', { class: 'field' }, el('span', { class: 'field-label', text: 'Email' }), el('div', { class: 'muted', style: 'font-size:13.5px', text: state.userEmail })) : null,
    el('div', { class: 'form-grid-2' },
      el('div', { class: 'field' }, el('label', { for: 'profCity', text: 'Delivery city' }), citySel),
      el('div', { class: 'field' }, el('label', { for: 'profBudget', text: 'Budget (₹)' }), budgetInput),
    ),
    el('div', { class: 'field' }, el('label', { for: 'profAddr', text: 'Delivery address' }), addrInput),
    el('div', { class: 'form-grid-2' },
      el('div', { class: 'field' }, el('label', { for: 'profLat', text: 'Latitude' }), latInput),
      el('div', { class: 'field' }, el('label', { for: 'profLng', text: 'Longitude' }), lngInput),
    ),
    el('div', { class: 'field' }, el('span', { class: 'field-label', text: 'Dietary preference' }), dietGrid),
    el('div', { class: 'field' }, el('span', { class: 'field-label', text: 'Allergens to exclude' }), allergenGroup),
    el('div', { class: 'field' }, el('span', { class: 'field-label', text: 'Theme' }), themeGroup),
    el('div', { class: 'form-grid-2' },
      el('div', { class: 'field' }, el('label', { for: 'profVoiceLang', text: 'Voice language' }), voiceLangSel),
      el('div', { class: 'field', style: 'justify-content:flex-end' },
        el('label', { style: 'display:flex;align-items:center;gap:8px;cursor:pointer;padding:10px 0' }, voiceReadCb, el('span', { text: 'Read replies aloud' })),
      ),
    ),
    errEl,
    saveBtn,
  );

  body.append(form);
  dlg.showModal();
}
