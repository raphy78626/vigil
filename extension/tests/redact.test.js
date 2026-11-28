// Unit tests for the shared redaction rules. Run: node --test extension/tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const R = require('../redact.js');
const VECTORS = require('./redaction-vectors.json');

test('shared vectors: text (also run by the Python suite)', () => {
  for (const [input, expected] of VECTORS.text) assert.equal(R.redactText(input), expected, input);
});

test('shared vectors: url (also run by the Python suite)', () => {
  for (const [input, expected] of VECTORS.url) assert.equal(R.redactUrl(input), expected, input);
});

test('free text: emails, cards, SSNs, phones, tokens', () => {
  assert.equal(R.redactText('mail alice.smith+qa@example.co.uk now'), 'mail [EMAIL] now');
  assert.equal(R.redactText('card 4111 1111 1111 1111'), 'card [CARD]');
  assert.equal(R.redactText('card 4111-1111-1111-1111'), 'card [CARD]');
  assert.equal(R.redactText('amex 378282246310005'), 'amex [CARD]');
  assert.equal(R.redactText('ssn 123-45-6789'), 'ssn [SSN]');
  assert.equal(R.redactText('call (415) 555-0132'), 'call [PHONE]');
  assert.equal(R.redactText('call +1 415 555 0132'), 'call [PHONE]');
  assert.equal(
    R.redactText('jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcdefghijk'),
    'jwt [JWT]',
  );
  assert.equal(R.redactText('Authorization: Bearer abc.def-ghi_jkl123'), 'Authorization: Bearer [REDACTED]');
  assert.equal(R.redactText('key sk_live_51HxyzABCDEFGH'), 'key [SECRET]');
  assert.equal(R.redactText('ghp_abcdefghijklmnopqrstuvwxyz0123'), '[SECRET]');
});

test('free text: leaves ordinary content alone', () => {
  assert.equal(R.redactText('Add to cart'), 'Add to cart');
  assert.equal(R.redactText('Order #12345'), 'Order #12345');
  // 13-digit ms timestamp is not Luhn-valid → not a card
  assert.equal(R.redactText('t=1732780800001'), 't=1732780800001');
  assert.equal(R.redactText('[EMAIL] [CARD]'), '[EMAIL] [CARD]'); // idempotent
});

test('URLs: sensitive query params are fully redacted', () => {
  const out = R.redactUrl(
    'https://app.test/reset?token=abc123&email=bob%40x.io&apiKey=K1&q=red+shoes&page=2',
  );
  assert.equal(out, 'https://app.test/reset?token=[REDACTED]&email=[REDACTED]&apiKey=[REDACTED]&q=red+shoes&page=2');
});

test('URLs: param name matching is word-based', () => {
  // "keyword" and "monkey" are not "key"
  assert.equal(R.redactUrl('/s?keyword=cats&monkey=1'), '/s?keyword=cats&monkey=1');
  assert.equal(R.redactUrl('/s?x-api-key=1&session_id=2&access_token=3'),
    '/s?x-api-key=[REDACTED]&session_id=[REDACTED]&access_token=[REDACTED]');
});

test('URLs: PII inside non-sensitive params and path segments', () => {
  assert.equal(R.redactUrl('/search?q=alice%40example.com'), '/search?q=[EMAIL]');
  assert.equal(R.redactUrl('https://a.test/users/alice@example.com/profile'),
    'https://a.test/users/[EMAIL]/profile');
});

test('URLs: opaque tokens in paths, numeric ids kept', () => {
  assert.equal(R.redactUrl('https://a.test/reset/9f8e7d6c5b4a39281706f5e4d3c2b1a0'), 'https://a.test/reset/[TOKEN]');
  assert.equal(R.redactUrl('https://a.test/orders/1234567890'), 'https://a.test/orders/1234567890');
  assert.equal(R.redactUrl('https://a.test/pay/4111111111111111'), 'https://a.test/pay/[CARD]');
});

test('URLs: fragments (OAuth implicit flow + SPA routes)', () => {
  assert.equal(R.redactUrl('https://a.test/cb#access_token=xyz&state=s1'),
    'https://a.test/cb#access_token=[REDACTED]&state=s1');
  assert.equal(R.redactUrl('https://a.test/#/users/42?tab=info&otp=999'),
    'https://a.test/#/users/42?tab=info&otp=[REDACTED]');
  assert.equal(R.redactUrl('https://a.test/docs#install'), 'https://a.test/docs#install');
});

test('URLs: credentials in authority, mailto, data URIs', () => {
  assert.equal(R.redactUrl('https://user:pw@a.test/x'), 'https://[REDACTED]@a.test/x');
  assert.equal(R.redactUrl('mailto:alice@example.com'), 'mailto:[EMAIL]');
  assert.equal(R.redactUrl('data:image/png;base64,AAAA'), 'data:[REDACTED]');
});

test('redactEvent walks nested fields, keeps structural ones', () => {
  const ev = {
    id: 'evt-1', sessionId: 's-1', type: 'click', timestamp: 1, domain: 'a.test',
    url: 'https://a.test/x?token=t',
    pageTitle: 'Inbox — alice@example.com',
    element: {
      tagName: 'a',
      selectors: {
        id: 'row_bob@example.com',
        text: 'Bob 415-555-0132',
        href: '/u?email=bob@example.com',
        dataAttributes: { 'data-user': 'carol@example.com' },
      },
      ancestors: [{ tagName: 'div', href: '/reset?code=123456' }],
    },
    navigation: { fromUrl: 'https://a.test/?sid=1', toUrl: 'https://a.test/', trigger: 'pageload' },
  };
  const out = R.redactEvent(ev);
  assert.equal(out.id, 'evt-1');
  assert.equal(out.sessionId, 's-1');
  assert.equal(out.type, 'click');
  assert.equal(out.url, 'https://a.test/x?token=[REDACTED]');
  assert.equal(out.pageTitle, 'Inbox — [EMAIL]');
  assert.equal(out.element.tagName, 'a');
  assert.equal(out.element.selectors.id, '[EMAIL]'); // nested "id" is a DOM id, not skipped
  assert.equal(out.element.selectors.text, 'Bob [PHONE]');
  assert.equal(out.element.selectors.href, '/u?email=[REDACTED]');
  assert.equal(out.element.selectors.dataAttributes['data-user'], '[EMAIL]');
  assert.equal(out.element.ancestors[0].href, '/reset?code=[REDACTED]');
  assert.equal(out.navigation.fromUrl, 'https://a.test/?sid=[REDACTED]');
  assert.equal(out.navigation.trigger, 'pageload');
  // input is not mutated
  assert.equal(ev.pageTitle, 'Inbox — alice@example.com');
});

test('isSensitiveField heuristics', () => {
  const el = (attrs, closest = null) => ({
    getAttribute: k => (k in attrs ? attrs[k] : null),
    id: attrs.id || '',
    type: attrs.type || 'text',
    closest: () => closest,
  });
  assert.ok(R.isSensitiveField(el({ type: 'password' })));
  assert.ok(R.isSensitiveField(el({ type: 'hidden' })));
  assert.ok(R.isSensitiveField(el({ autocomplete: 'cc-number' })));
  assert.ok(R.isSensitiveField(el({ autocomplete: 'one-time-code' })));
  assert.ok(R.isSensitiveField(el({ name: 'card_number' })));
  assert.ok(R.isSensitiveField(el({ id: 'ssn' })));
  assert.ok(R.isSensitiveField(el({ placeholder: 'Security code' })));
  assert.ok(R.isSensitiveField(el({ 'aria-label': 'Date of birth' })));
  assert.ok(R.isSensitiveField(el({ name: 'nickname' }, {})), 'inside a mask region');
  assert.ok(!R.isSensitiveField(el({ name: 'firstName' })));
  assert.ok(!R.isSensitiveField(el({ name: 'search', type: 'search' })));
  assert.ok(!R.isSensitiveField(el({ name: 'spinner' })), '"pin" must be a whole word');
});
