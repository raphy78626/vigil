/*
 * Vigil privacy boundary — shared redaction rules.
 *
 * Loaded in three places, all from this one file:
 *   - content script  (manifest content_scripts, before content.js)
 *   - service worker  (importScripts in background.js) — the last gate before
 *                     events are stored or sent to the backend
 *   - Node tests      (module.exports)
 *
 * Mirrors backend/testai/privacy/redact.py, which re-applies the same rules
 * server-side at ingest. Keep the two in sync.
 */

(function (root) {
  'use strict';

  /* ---------------------------------------------------------------- */
  /* Free-text patterns                                                */
  /* ---------------------------------------------------------------- */

  // Order matters: specific token formats first, then generic number shapes.
  const TEXT_PATTERNS = [
    [/\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b/g, '[JWT]'],
    [/\b(Bearer|Basic|Token)\s+[A-Za-z0-9._~+\/=-]{8,}/gi, '$1 [REDACTED]'],
    [/\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{8,}\b/g, '[SECRET]'],
    [/\bgh[pousr]_[A-Za-z0-9]{20,}\b/g, '[SECRET]'],
    [/\bAKIA[0-9A-Z]{16}\b/g, '[SECRET]'],
    [/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, '[EMAIL]'],
    // Payment cards: 13–19 digits, optionally grouped; Luhn-checked so that
    // millisecond timestamps and order numbers are left alone.
    [/\b\d(?:[ -]?\d){12,18}\b/g, m => (luhnValid(m) ? '[CARD]' : m)],
    [/\b\d{3}-\d{2}-\d{4}\b/g, '[SSN]'],
    [/(?:\+\d{1,3}[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b/g, '[PHONE]'],
  ];

  function luhnValid(s) {
    const digits = s.replace(/\D/g, '');
    let sum = 0;
    for (let i = 0; i < digits.length; i++) {
      let d = digits.charCodeAt(digits.length - 1 - i) - 48;
      if (i % 2 === 1) { d *= 2; if (d > 9) d -= 9; }
      sum += d;
    }
    return sum % 10 === 0;
  }

  function redactText(value) {
    if (typeof value !== 'string' || !value) return value;
    let out = value;
    for (const [pattern, replacement] of TEXT_PATTERNS) {
      out = out.replace(pattern, replacement);
    }
    return out;
  }

  /* ---------------------------------------------------------------- */
  /* URLs                                                              */
  /* ---------------------------------------------------------------- */

  // Matched against individual words of a parameter name, so "keyword" and
  // "monkey" stay readable while "api_key", "apiKey" and "x-api-key" do not.
  const SENSITIVE_WORDS = new Set([
    'token', 'auth', 'authorization', 'key', 'apikey', 'secret', 'password',
    'passwd', 'pwd', 'pass', 'passcode', 'pin', 'session', 'sessionid', 'sid',
    'code', 'otp', 'mfa', 'email', 'mail', 'phone', 'tel', 'mobile', 'ssn',
    'card', 'cc', 'cvv', 'cvc', 'iban', 'signature', 'sig', 'jwt',
    'credential', 'credentials', 'nonce', 'cookie', 'dob', 'birthdate',
  ]);

  function splitWords(name) {
    return String(name)
      .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter(Boolean);
  }

  function isSensitiveName(name) {
    if (!name) return false;
    const lower = String(name).toLowerCase();
    if (SENSITIVE_WORDS.has(lower.replace(/[^a-z0-9]/g, ''))) return true;
    return splitWords(name).some(w => SENSITIVE_WORDS.has(w));
  }

  // Opaque path segments (reset tokens, magic links): long, mixed letters+digits,
  // and not a hyphenated slug or UUID (those have short chunks between hyphens).
  const OPAQUE_SEGMENT_RE = /^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9_\-.~]{24,}$/;
  function isOpaqueSegment(s) {
    if (!OPAQUE_SEGMENT_RE.test(s)) return false;
    return Math.max(...s.split('-').map(c => c.length)) >= 20;
  }

  function safeDecode(s) {
    try { return decodeURIComponent(s); } catch (_) { return s; }
  }

  function redactParams(query) {
    // query without the leading '?' / '#'
    return query.split('&').map(pair => {
      if (!pair) return pair;
      const eq = pair.indexOf('=');
      const rawKey = eq === -1 ? pair : pair.slice(0, eq);
      if (eq === -1) return encodeIfChanged(rawKey, redactText(safeDecode(rawKey)));
      const rawVal = pair.slice(eq + 1);
      const key = safeDecode(rawKey.replace(/\+/g, ' '));
      if (isSensitiveName(key)) return `${rawKey}=[REDACTED]`;
      const val = safeDecode(rawVal.replace(/\+/g, ' '));
      return `${rawKey}=${encodeIfChanged(rawVal, redactText(val))}`;
    }).join('&');
  }

  function encodeIfChanged(raw, redactedDecoded) {
    // Keep the original encoding when nothing was redacted.
    if (safeDecode(raw.replace(/\+/g, ' ')) === redactedDecoded) return raw;
    return encodeURIComponent(redactedDecoded).replace(/%5B/g, '[').replace(/%5D/g, ']');
  }

  function redactPath(path) {
    return path.split('/').map(seg => {
      if (!seg) return seg;
      const decoded = safeDecode(seg);
      // Pure numeric segments are resource ids (/orders/1234567890); keep them
      // so replays can still navigate.
      if (/^\d+$/.test(decoded)) {
        const looksLikeCard = decoded.length >= 13 && decoded.length <= 19 && luhnValid(decoded);
        return looksLikeCard ? '[CARD]' : seg;
      }
      if (isOpaqueSegment(decoded)) return '[TOKEN]';
      return encodeIfChanged(seg, redactText(decoded));
    }).join('/');
  }

  function redactUrl(value) {
    if (typeof value !== 'string' || !value) return value;
    const s = value.trim();

    // Non-hierarchical schemes (mailto:, tel:, javascript:, data:) → text rules.
    const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(s);
    if (scheme && !/^https?$|^wss?$|^file$/i.test(scheme[1])) {
      if (/^data$/i.test(scheme[1])) return 'data:[REDACTED]';
      return redactText(s);
    }

    // Split manually so relative URLs ("/a?b=c", "?x=1", "#t") keep their shape.
    let rest = s;
    let prefix = '';
    const abs = /^([a-z][a-z0-9+.-]*:)?\/\/([^/?#]*)/i.exec(rest);
    if (abs) {
      let authority = abs[2];
      const at = authority.lastIndexOf('@');
      if (at !== -1) authority = '[REDACTED]@' + authority.slice(at + 1);
      prefix = (abs[1] || '') + '//' + authority;
      rest = rest.slice(abs[0].length);
    }

    let hash = '';
    const hashIdx = rest.indexOf('#');
    if (hashIdx !== -1) { hash = rest.slice(hashIdx + 1); rest = rest.slice(0, hashIdx); }
    let query = null;
    const qIdx = rest.indexOf('?');
    if (qIdx !== -1) { query = rest.slice(qIdx + 1); rest = rest.slice(0, qIdx); }

    let out = prefix + redactPath(rest);
    if (query !== null) out += '?' + redactParams(query);
    if (hashIdx !== -1) {
      // OAuth implicit flow puts access_token in the fragment; SPA routers put
      // paths there ("#/users/42?tab=x").
      if (hash.includes('=')) {
        const hq = hash.indexOf('?');
        out += '#' + (hq !== -1 && !hash.slice(0, hq).includes('=')
          ? redactPath(hash.slice(0, hq)) + '?' + redactParams(hash.slice(hq + 1))
          : redactParams(hash));
      } else {
        out += '#' + redactPath(hash);
      }
    }
    return out;
  }

  /* ---------------------------------------------------------------- */
  /* Sensitive form fields                                             */
  /* ---------------------------------------------------------------- */

  const SENSITIVE_INPUT_TYPES = new Set(['password', 'hidden']);
  const SENSITIVE_AUTOCOMPLETE_RE =
    /\b(cc-|current-password|new-password|one-time-code|bday|transaction-amount)/i;
  const SENSITIVE_FIELD_RE =
    /(passw|passcode|\bpin\b|otp|one.?time|secret|token|api.?key|\bcvv\b|\bcvc\b|\bcsc\b|security.?code|card.?num|cc.?num|credit.?card|\bccn\b|\bssn\b|social.?sec|tax.?id|\btin\b|iban|routing|account.?num|acct.?num|sort.?code|date.?of.?birth|\bdob\b|birth.?date|passport|licen[cs]e.?num)/i;
  const MASK_SELECTOR = '[data-vigil-mask], .vigil-mask, [data-private], [data-sensitive]';

  function isMasked(el) {
    try { return !!(el && el.closest && el.closest(MASK_SELECTOR)); } catch (_) { return false; }
  }

  function isSensitiveField(el) {
    if (!el || !el.getAttribute) return false;
    if (isMasked(el)) return true;
    const type = (el.getAttribute('type') || el.type || '').toLowerCase();
    if (SENSITIVE_INPUT_TYPES.has(type)) return true;
    const ac = el.getAttribute('autocomplete') || '';
    if (SENSITIVE_AUTOCOMPLETE_RE.test(ac)) return true;
    const hints = [
      el.getAttribute('name'), el.id, el.getAttribute('aria-label'),
      el.getAttribute('placeholder'), el.getAttribute('data-testid'),
    ].filter(Boolean).join(' ');
    return SENSITIVE_FIELD_RE.test(hints);
  }

  /* ---------------------------------------------------------------- */
  /* Whole-event pass                                                  */
  /* ---------------------------------------------------------------- */

  const URL_KEYS = new Set([
    'url', 'toUrl', 'fromUrl', 'href', 'src', 'referrer', 'action', 'currentSrc',
    'to_url', 'from_url',
  ]);
  // Enum-like fields that must stay byte-identical wherever they appear.
  const SKIP_KEYS = new Set([
    'type', 'trigger', 'navigationType', 'tagName', 'inputType', 'testIdAttr',
    'key', 'code', 'combo', 'role', 'readyState', 'lang',
  ]);
  // Event identity fields — skipped only at the top level, because a nested
  // "id" is a DOM element id and can contain anything (id="user-a@b.com").
  const TOP_LEVEL_SKIP_KEYS = new Set([
    'id', 'sessionId', 'session_id', 'tabId', 'isoTime', 'timestamp', 'domain',
  ]);

  function redactEvent(value, key, depth) {
    depth = depth || 0;
    if (typeof value === 'string') {
      if (key && SKIP_KEYS.has(key)) return value;
      if (key && depth === 1 && TOP_LEVEL_SKIP_KEYS.has(key)) return value;
      if (key && URL_KEYS.has(key)) return redactUrl(value);
      return redactText(value);
    }
    if (Array.isArray(value)) return value.map(v => redactEvent(v, key, depth));
    if (value && typeof value === 'object') {
      const out = {};
      for (const k of Object.keys(value)) out[k] = redactEvent(value[k], k, depth + 1);
      return out;
    }
    return value;
  }

  const api = {
    redactText, redactUrl, redactEvent, isSensitiveField, isSensitiveName, isMasked,
    MASK_SELECTOR,
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.VigilRedact = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
