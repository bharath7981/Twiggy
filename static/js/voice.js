/* Web Speech API Voice Input & Read-Aloud Helper (never auto-places orders) */

import { state } from './state.js';
import { showToast } from './utilities.js';

let activeRec = null;

export function isVoiceSupported() {
  return Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
}

export function stopSpeaking() {
  if (window.speechSynthesis) window.speechSynthesis.cancel();
}

export function speakReply(text) {
  if (!state.voiceReadAloud || !window.speechSynthesis || !text) return;
  try {
    speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = state.voiceLang || 'en-IN';
    speechSynthesis.speak(utter);
  } catch {}
}

export function toggleVoiceInput({ micBtn, textarea, onStateChange }) {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech) {
    showToast('Voice input is not supported in this browser.', 'warning');
    return;
  }
  if (activeRec) {
    activeRec.abort();
    activeRec = null;
    micBtn.classList.remove('recording');
    onStateChange && onStateChange(false);
    return;
  }
  stopSpeaking();
  const rec = new Speech();
  activeRec = rec;
  rec.lang = state.voiceLang || 'en-IN';
  rec.interimResults = true;

  micBtn.classList.add('recording');
  onStateChange && onStateChange(true);

  rec.onresult = e => {
    const transcript = Array.from(e.results).map(r => r[0].transcript).join(' ');
    textarea.value = transcript;
    textarea.dispatchEvent(new Event('input'));
    textarea.focus();
  };
  rec.onerror = err => {
    const msg = err?.error === 'not-allowed'
      ? 'Microphone permission denied. Please allow mic access or type your message.'
      : 'Voice input unavailable. You can keep typing your request.';
    showToast(msg, 'warning');
  };
  rec.onend = () => {
    activeRec = null;
    micBtn.classList.remove('recording');
    onStateChange && onStateChange(false);
  };
  try {
    rec.start();
  } catch {
    activeRec = null;
    micBtn.classList.remove('recording');
    onStateChange && onStateChange(false);
  }
}
