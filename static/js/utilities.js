/* Shared utilities: safe DOM builder, Lucide SVG icons, food photography map & formatting */

export const ICONS = {
  sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z"/><path d="M19 3v4M21 5h-4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  home: '<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5Z"/>',
  compass: '<circle cx="12" cy="12" r="9"/><polygon points="16.2 7.8 14.1 14.1 7.8 16.2 9.9 9.9 16.2 7.8"/>',
  store: '<path d="M4 9l1.5-5h13L20 9"/><path d="M4 9h16v11H4V9Z"/><path d="M9 20v-6h6v6"/>',
  bag: '<path d="M6 8h12l1 12H5L6 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
  heart: '<path d="M12 20.5s-7.5-4.7-9.5-9.2C1 7.8 3.2 4.5 6.8 4.5c2 0 3.7 1.1 5.2 2.8 1.5-1.7 3.2-2.8 5.2-2.8 3.6 0 5.8 3.3 4.3 6.8-2 4.5-9.5 9.2-9.5 9.2Z"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.5"/><path d="M17.5 14a5 5 0 0 1 4 5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  message: '<path d="M21 15a2 2 0 0 1-2 2H8l-5 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10Z"/>',
  code: '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>',
  pin: '<path d="M12 21s7-6.1 7-11.5A7 7 0 0 0 5 9.5C5 14.9 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.5"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9Z"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  menu: '<line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>',
  panelLeft: '<rect x="3" y="4" width="18" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/>',
  send: '<line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/>',
  stop: '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><line x1="12" y1="17" x2="12" y2="21"/>',
  sliders: '<line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="17" x2="20" y2="17"/><circle cx="9" cy="7" r="2" fill="var(--surface)"/><circle cx="15" cy="17" r="2" fill="var(--surface)"/>',
  trash: '<polyline points="3 6 5 6 21 6"/><path d="M8 6V4h8v2M19 6l-1 14H6L5 6"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  checkCircle: '<circle cx="12" cy="12" r="9"/><polyline points="8.5 12.5 11 15 16 9.5"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  chevronLeft: '<polyline points="15 18 9 12 15 6"/>',
  chevronRight: '<polyline points="9 18 15 12 9 6"/>',
  chevronDown: '<polyline points="6 9 12 15 18 9"/>',
  star: '<polygon points="12 2 15.1 8.3 22 9.3 17 14.1 18.2 21 12 17.7 5.8 21 7 14.1 2 9.3 8.9 8.3 12 2" fill="currentColor" stroke="none"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><path d="M20.5 15a9 9 0 1 1-2.6-9.5L23 10"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
  eyeOff: '<path d="M3 3l18 18"/><path d="M10.6 10.6a3 3 0 0 0 4.2 4.2"/><path d="M9.9 5.1A10.9 10.9 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.2"/><path d="M6.6 6.6C3.9 8.4 2 12 2 12s3.5 7 10 7a10.9 10.9 0 0 0 5.4-1.4"/>',
  flame: '<path d="M12 2c1 4 5 6 5 11a5 5 0 0 1-10 0c0-2.5 1.5-4.5 2.5-6 0 2 1 3 2 3 0-3-.5-5.5.5-8Z"/>',
  chef: '<path d="M6 13.9A4 4 0 0 1 7.4 6a5 5 0 0 1 9.2 0A4 4 0 0 1 18 13.9V20H6v-6.1Z"/><line x1="6" y1="16" x2="18" y2="16"/>',
  bike: '<circle cx="6.5" cy="16.5" r="3"/><circle cx="17.5" cy="16.5" r="3"/><path d="M6.5 16.5L10 9h4l3.5 7.5M10 9l-2-3M14 9l2-1"/>',
  receipt: '<path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2V3Z"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="9" y1="12" x2="15" y2="12"/>',
  alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/>',
  share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.6" y1="13.5" x2="15.4" y2="17.5"/><line x1="15.4" y1="6.5" x2="8.6" y2="10.5"/>',
  arrowDown: '<line x1="12" y1="5" x2="12" y2="19"/><polyline points="19 12 12 19 5 12"/>',
  info: '<circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
};

export function icon(name, size = 18, cls = '') {
  const path = ICONS[name] || ICONS.info;
  return `<svg class="${cls}" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

export function iconEl(name, size = 18) {
  const span = document.createElement('span');
  span.style.display = 'inline-flex';
  span.style.alignItems = 'center';
  span.style.justifyContent = 'center';
  span.innerHTML = icon(name, size);
  return span.firstChild;
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k.startsWith('on') && typeof v === 'function') {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v === true) {
      node.setAttribute(k, '');
    } else {
      node.setAttribute(k, String(v));
    }
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function formatINR(amount) {
  const n = Number(amount || 0);
  return '₹' + n.toLocaleString('en-IN');
}

export function greetingForNow(name = '') {
  const h = new Date().getHours();
  const part = h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
  return name ? `${part}, ${name}.` : `${part}.`;
}

export function initials(name = '') {
  const clean = String(name || '').trim();
  if (!clean) return 'TG';
  const parts = clean.split(/\s+/);
  return ((parts[0]?.[0] || '') + (parts[1]?.[0] || '')).toUpperCase().slice(0, 2) || 'TG';
}

export function relativeTime(tsSeconds) {
  if (!tsSeconds) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSeconds));
  if (diff < 60) return 'Just now';
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

export function baseDishName(name = '') {
  return String(name).replace(/\s*\([^)]+\)\s*$/, '').trim();
}

export function dishVariant(name = '') {
  const m = String(name).match(/\(([^)]+)\)\s*$/);
  return m ? m[1] : '';
}

export function spiceLabel(level) {
  const n = Number(level || 0);
  if (n <= 1) return 'Mild';
  if (n === 2) return 'Light spice';
  if (n === 3) return 'Medium';
  if (n === 4) return 'Spicy';
  return 'Very spicy';
}

/* Normalized local food asset mapping — never shows unrelated photos */
const FOOD_PHOTOS = {
  biryani: '/static/assets/food/biryani.jpg',
  dosa: '/static/assets/food/dosa.jpg',
  panipuri: '/static/assets/food/pani-puri.jpg',
  pavbhaji: '/static/assets/food/pav-bhaji.jpg',
  north: '/static/assets/food/north-indian.jpg',
  dessert: '/static/assets/food/desserts.jpg',
  chinese: '/static/assets/illustrations/chinese.svg',
  healthy: '/static/assets/illustrations/healthy.svg',
  seafood: '/static/assets/illustrations/seafood.svg',
  fallback: '/static/assets/illustrations/dish-fallback.svg',
};

export function getCuisineImage(cuisine = '') {
  const c = String(cuisine).toLowerCase();
  if (c.includes('biryani')) return FOOD_PHOTOS.biryani;
  if (c.includes('south')) return FOOD_PHOTOS.dosa;
  if (c.includes('street')) return FOOD_PHOTOS.panipuri;
  if (c.includes('north')) return FOOD_PHOTOS.north;
  if (c.includes('dessert')) return FOOD_PHOTOS.dessert;
  if (c.includes('chinese')) return FOOD_PHOTOS.chinese;
  if (c.includes('healthy')) return FOOD_PHOTOS.healthy;
  if (c.includes('seafood')) return FOOD_PHOTOS.seafood;
  return FOOD_PHOTOS.fallback;
}

export function getDishImage(name = '', cuisine = '') {
  const n = baseDishName(name).toLowerCase();
  if (n.includes('pani puri')) return FOOD_PHOTOS.panipuri;
  if (n.includes('pav bhaji') || n.includes('vada pav') || n.includes('dabeli')) return FOOD_PHOTOS.pavbhaji;
  if (n.includes('bhel')) return FOOD_PHOTOS.panipuri;
  if (n.includes('biryani')) return FOOD_PHOTOS.biryani;
  if (n.includes('dosa')) return FOOD_PHOTOS.dosa;
  if (n.includes('idli') || n.includes('vada') || n.includes('upma') || n.includes('rice')) {
    if (n.includes('fried rice')) return FOOD_PHOTOS.chinese;
    if (n.includes('jeera')) return FOOD_PHOTOS.north;
    return FOOD_PHOTOS.dosa;
  }
  if (n.includes('paneer') && n.includes('salad')) return FOOD_PHOTOS.healthy;
  if (n.includes('salad') || n.includes('quinoa') || n.includes('sprouts') || n.includes('millet') || n.includes('grilled chicken')) {
    return FOOD_PHOTOS.healthy;
  }
  if (n.includes('noodles') || n.includes('manchurian') || n.includes('chilli') || n.includes('kung pao') || n.includes('schezwan')) {
    return FOOD_PHOTOS.chinese;
  }
  if (n.includes('prawn') || n.includes('fish') || n.includes('crab')) return FOOD_PHOTOS.seafood;
  if (n.includes('gulab') || n.includes('rasmalai') || n.includes('brownie') || n.includes('custard') || n.includes('chikki')) {
    return FOOD_PHOTOS.dessert;
  }
  if (n.includes('paneer') || n.includes('dal') || n.includes('paratha') || n.includes('chole') || n.includes('butter chicken') || n.includes('rogan') || n.includes('thali') || n.includes('chettinad') || n.includes('roll')) {
    return FOOD_PHOTOS.north;
  }
  return getCuisineImage(cuisine);
}

export function createFoodImg(src, alt, cls = '') {
  const img = el('img', { src, alt: alt || 'Dish image', loading: 'lazy', class: cls });
  img.addEventListener('error', () => {
    if (img.src !== location.origin + FOOD_PHOTOS.fallback) {
      img.src = FOOD_PHOTOS.fallback;
    }
  });
  return img;
}

export function showToast(message, type = 'info', duration = 3400) {
  let host = document.getElementById('toastContainer');
  if (!host) {
    host = el('div', { id: 'toastContainer', class: 'toast-container', 'aria-live': 'polite' });
    document.body.append(host);
  }
  const iconName = type === 'success' ? 'checkCircle' : type === 'error' ? 'alert' : type === 'warning' ? 'alert' : 'info';
  const toast = el('div', { class: `toast ${type}`, role: 'status' }, iconEl(iconName, 17), el('span', { text: message }));
  host.append(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(18px)';
    toast.style.transition = 'opacity 200ms, transform 200ms';
    setTimeout(() => toast.remove(), 220);
  }, duration);
}

export function toolProgressLabel(toolName) {
  switch (toolName) {
    case 'view_cart': return 'Checking your cart…';
    case 'search_restaurants': return 'Finding restaurants near you…';
    case 'get_menu': return 'Reading the menu…';
    case 'add_to_cart': return 'Updating your cart…';
    case 'preview_order': return 'Preparing your order summary…';
    case 'place_order': return 'Placing your order…';
    case 'track_order': return 'Checking live order status…';
    case 'cancel_order': return 'Updating your order…';
    default: return 'Working on your request…';
  }
}

export function createDietMark(vegType = 'veg') {
  const cls = vegType === 'nonveg' ? 'diet-mark nonveg' : vegType === 'egg' ? 'diet-mark egg' : 'diet-mark';
  const label = vegType === 'nonveg' ? 'Non-vegetarian' : vegType === 'egg' ? 'Contains egg' : 'Vegetarian';
  return el('span', { class: cls, title: label, 'aria-label': label });
}

export const SUPPORTED_ALLERGENS = ['peanut', 'tree_nut', 'dairy', 'gluten', 'egg', 'soy', 'shellfish'];
export const SUPPORTED_CITIES = ['Bengaluru', 'Hyderabad', 'Chennai', 'Pune', 'Delhi', 'Mumbai'];
export const CATALOG_CATEGORIES = [
  { key: 'Biryani', label: 'Biryani', img: '/static/assets/food/biryani.jpg' },
  { key: 'South Indian', label: 'South Indian', img: '/static/assets/food/dosa.jpg' },
  { key: 'Street Food', label: 'Street Food', img: '/static/assets/food/pani-puri.jpg' },
  { key: 'North Indian', label: 'North Indian', img: '/static/assets/food/north-indian.jpg' },
  { key: 'Chinese', label: 'Chinese', img: '/static/assets/illustrations/chinese.svg' },
  { key: 'Desserts', label: 'Desserts', img: '/static/assets/food/desserts.jpg' },
  { key: 'Healthy', label: 'Healthy Food', img: '/static/assets/illustrations/healthy.svg' },
  { key: 'Seafood', label: 'Seafood', img: '/static/assets/illustrations/seafood.svg' },
];
