/* Premium Split-Screen Authentication (Login / Registration / Instant Demo) */

import { apiJson } from './api.js';
import { setToken, state } from './state.js';
import { SUPPORTED_ALLERGENS, SUPPORTED_CITIES, el, icon, iconEl } from './utilities.js';

let authMode = 'login'; // 'login' | 'signup'

export function showAuthScreen(mode = 'login', onAuthenticated = null) {
  authMode = mode;
  const screen = document.getElementById('authScreen');
  if (!screen) return;
  screen.hidden = false;
  renderAuthForm(screen, onAuthenticated);
}

export function hideAuthScreen() {
  const screen = document.getElementById('authScreen');
  if (screen) screen.hidden = true;
}

function renderAuthForm(screen, onAuthenticated) {
  const isSignup = authMode === 'signup';
  const pane = screen.querySelector('#authFormCard');
  if (!pane) return;
  pane.replaceChildren();

  const errEl = el('div', { class: 'err-text', role: 'alert' });
  const pwInput = el('input', {
    class: 'input',
    id: 'authPassword',
    name: 'password',
    type: 'password',
    minlength: '8',
    required: true,
    placeholder: 'At least 8 characters',
    autocomplete: isSignup ? 'new-password' : 'current-password',
  });
  let pwVisible = false;
  const toggleBtn = el('button', {
    type: 'button',
    class: 'pw-toggle',
    'aria-label': 'Show password',
    'aria-pressed': 'false',
    title: 'Show password',
    onclick: () => {
      pwVisible = !pwVisible;
      pwInput.type = pwVisible ? 'text' : 'password';
      toggleBtn.classList.toggle('showing', pwVisible);
      toggleBtn.setAttribute('aria-pressed', String(pwVisible));
      toggleBtn.setAttribute('aria-label', pwVisible ? 'Hide password' : 'Show password');
      toggleBtn.title = pwVisible ? 'Hide password' : 'Show password';
    },
  });
  toggleBtn.innerHTML = `<span class="icon-eye">${icon('eye', 18)}</span><span class="icon-eye-off">${icon('eyeOff', 18)}</span>`;

  const emailInput = el('input', {
    class: 'input',
    id: 'authEmail',
    name: 'email',
    type: 'email',
    required: true,
    placeholder: 'you@example.com',
    autocomplete: 'email',
  });

  const nameInput = el('input', {
    class: 'input',
    id: 'authName',
    name: 'display_name',
    type: 'text',
    maxlength: '80',
    placeholder: 'e.g. Bharath',
    autocomplete: 'name',
  });

  const citySelect = el('select', { class: 'select', id: 'authCity', name: 'city' },
    ...SUPPORTED_CITIES.map(c => el('option', { value: c, text: c })),
  );

  const budgetInput = el('input', {
    class: 'input',
    id: 'authBudget',
    name: 'budget',
    type: 'number',
    min: '1',
    max: '100000',
    value: '500',
    required: true,
  });

  const addressInput = el('input', {
    class: 'input',
    id: 'authAddress',
    name: 'address',
    type: 'text',
    value: 'City centre',
    maxlength: '200',
    required: true,
  });

  const dietGrid = el('div', { class: 'diet-grid' },
    ...[
      { val: 'veg', label: 'Vegetarian' },
      { val: 'nonveg', label: 'Non-Veg' },
      { val: 'eggetarian', label: 'Eggetarian' },
      { val: 'jain', label: 'Jain' },
    ].map(d =>
      el('label', { class: 'diet-card' },
        el('input', { type: 'radio', name: 'diet', value: d.val, checked: d.val === 'veg' }),
        el('span', { text: d.label }),
      ),
    ),
  );

  const allergenGroup = el('div', { class: 'chip-select-group' },
    ...SUPPORTED_ALLERGENS.map(a =>
      el('label', { class: 'chip-select' },
        el('input', { type: 'checkbox', name: 'allergens', value: a }),
        el('span', { text: a.replace('_', ' ') }),
      ),
    ),
  );

  const submitBtn = el('button', {
    type: 'submit',
    class: 'btn btn-primary btn-full',
    style: 'min-height:46px;margin-top:6px',
    text: isSignup ? 'Create account' : 'Sign in',
  });

  const form = el('form', {
    onsubmit: async e => {
      e.preventDefault();
      errEl.textContent = '';
      submitBtn.disabled = true;
      submitBtn.replaceChildren(el('span', { class: 'spinner' }), isSignup ? 'Creating…' : 'Signing in…');
      try {
        const fd = new FormData(form);
        const email = String(fd.get('email') || '').trim();
        const password = String(fd.get('password') || '');
        if (!isSignup) {
          const data = await apiJson('login', { email, password }, 'POST', { ignoreAuthRedirect: true });
          setToken(data.token);
          state.userEmail = email;
          localStorage.setItem('tg_user_email', email);
          if (!state.userName) {
            const guess = email.split('@')[0].replace(/[._\-+]+/g, ' ').trim();
            if (guess) {
              state.userName = guess.replace(/\b\w/g, ch => ch.toUpperCase()).split(' ')[0];
              localStorage.setItem('tg_user_name', state.userName);
            }
          }
        } else {
          const displayName = String(fd.get('display_name') || '').trim();
          const profile = {
            city: String(fd.get('city') || 'Bengaluru'),
            diet: String(fd.get('diet') || 'veg'),
            allergens: fd.getAll('allergens').map(String),
            budget: Number(fd.get('budget') || 500),
            address: String(fd.get('address') || 'City centre').trim() || 'City centre',
            lat: null,
            lng: null,
          };
          const body = { email, password, profile };
          if (displayName) body.display_name = displayName;
          const data = await apiJson('signup', body, 'POST', { ignoreAuthRedirect: true });
          setToken(data.token);
          state.userEmail = email;
          state.userName = displayName || email.split('@')[0].replace(/[._\-+]+/g, ' ').trim().split(' ')[0];
          localStorage.setItem('tg_user_email', email);
          localStorage.setItem('tg_user_name', state.userName);
        }
        hideAuthScreen();
        if (onAuthenticated) await onAuthenticated();
      } catch (err) {
        errEl.textContent = err.message;
        submitBtn.disabled = false;
        submitBtn.textContent = isSignup ? 'Create account' : 'Sign in';
      }
    },
  });

  // Mobile brand strip
  pane.append(
    el('div', { class: 'auth-mobile-brand' },
      el('div', { class: 'brand-mark' }, iconEl('sparkles', 18)),
      el('span', { class: 'brand-word', text: 'twiggy' }),
      el('span', { class: 'brand-badge', text: 'Genie' }),
    ),
    el('div', { class: 'auth-card-head' },
      el('h1', { text: isSignup ? 'Create your account' : 'Welcome back' }),
      el('p', {
        text: isSignup
          ? 'Set your delivery city and dietary safety preferences.'
          : 'Sign in to chat with Genie and track your orders.',
      }),
    ),
  );

  if (isSignup) {
    form.append(el('div', { class: 'field' }, el('label', { for: 'authName', text: 'Your name (optional)' }), nameInput));
  }
  form.append(
    el('div', { class: 'field' }, el('label', { for: 'authEmail', text: 'Email' }), emailInput),
    el('div', { class: 'field' },
      el('label', { for: 'authPassword', text: 'Password' }),
      el('div', { class: 'pw-wrap' }, pwInput, toggleBtn),
    ),
  );

  if (isSignup) {
    form.append(
      el('div', { class: 'form-grid-2' },
        el('div', { class: 'field' }, el('label', { for: 'authCity', text: 'Delivery city' }), citySelect),
        el('div', { class: 'field' }, el('label', { for: 'authBudget', text: 'Budget (₹)' }), budgetInput),
      ),
      el('div', { class: 'field' }, el('label', { for: 'authAddress', text: 'Delivery address' }), addressInput),
      el('div', { class: 'field' }, el('span', { class: 'field-label', text: 'Dietary preference' }), dietGrid),
      el('div', { class: 'field' }, el('span', { class: 'field-label', text: 'Allergens to exclude' }), allergenGroup),
    );
  }

  form.append(errEl, submitBtn);
  pane.append(form);

  pane.append(el('div', { class: 'auth-divider', text: 'or explore instantly' }));

  const demoBtn = el('button', {
    type: 'button',
    class: 'btn btn-full',
    style: 'min-height:44px',
    onclick: async () => {
      errEl.textContent = '';
      demoBtn.disabled = true;
      try {
        const data = await apiJson('eval/token', {
          city: 'Bengaluru',
          diet: 'veg',
          allergens: ['peanut'],
          budget: 500,
        }, 'POST', { ignoreAuthRedirect: true });
        setToken(data.token);
        state.userName = 'Guest';
        state.userEmail = '';
        localStorage.setItem('tg_user_name', 'Guest');
        hideAuthScreen();
        if (onAuthenticated) await onAuthenticated();
      } catch (err) {
        errEl.textContent = err.message;
        demoBtn.disabled = false;
      }
    },
  }, 'Try demo · Bengaluru, veg, no peanuts');
  pane.append(demoBtn);

  pane.append(
    el('div', { class: 'auth-switch' },
      el('span', { text: isSignup ? 'Already have an account? ' : 'New to Twiggy Genie? ' }),
      el('button', {
        type: 'button',
        text: isSignup ? 'Sign in' : 'Create account',
        onclick: () => {
          authMode = isSignup ? 'login' : 'signup';
          renderAuthForm(screen, onAuthenticated);
        },
      }),
    ),
  );
}
