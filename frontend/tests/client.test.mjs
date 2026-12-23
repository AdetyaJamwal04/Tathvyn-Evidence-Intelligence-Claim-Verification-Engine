import test from 'node:test';
import assert from 'node:assert/strict';

import {
  resolveBaseUrl,
  sanitizeCitationUrl,
  streamVerifyClaim,
} from '../src/api/client.js';

function sseResponse(events, status = 200) {
  const payload = events.map((line) => `data: ${line}\n\n`).join('');
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
  return new Response(body, { status });
}

test('resolveBaseUrl honors VITE_API_URL on non-local hosts and Firebase Hosting, and uses same-origin locally', () => {
  assert.equal(resolveBaseUrl({ hostname: 'localhost', port: '8080' }, 'https://api.tathvyn.dev/'), '');
  assert.equal(resolveBaseUrl({ hostname: '127.0.0.1', port: '8080' }, 'https://api.tathvyn.dev/'), '');
  assert.equal(resolveBaseUrl({ hostname: 'tathvyn.web.app', port: '' }, ''), '');
  assert.equal(resolveBaseUrl({ hostname: 'tathvyn.web.app', port: '' }, 'https://api.tathvyn.dev/'), 'https://api.tathvyn.dev');
  assert.equal(
    resolveBaseUrl({ hostname: 'staging.example.com', port: '8080' }, 'https://api.tathvyn.dev/'),
    'https://api.tathvyn.dev'
  );
});

test('sanitizeCitationUrl allows http/https and rejects unsafe schemes', () => {
  assert.equal(sanitizeCitationUrl('https://reuters.com/world/item'), 'https://reuters.com/world/item');
  assert.equal(sanitizeCitationUrl('http://example.org/doc'), 'http://example.org/doc');
  assert.equal(sanitizeCitationUrl('javascript:alert(1)'), null);
  assert.equal(sanitizeCitationUrl('data:text/html,<script>alert(1)</script>'), null);
  assert.equal(sanitizeCitationUrl('not-a-url'), null);
  assert.equal(sanitizeCitationUrl(''), null);
});

test('streamVerifyClaim preserves custom FAILED error without calling /check', async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    calls.push(url);
    return sseResponse([JSON.stringify({ stage: 'FAILED', error: 'Circuit breaker open' })]);
  };
  try {
    await assert.rejects(
      () => streamVerifyClaim('Earth orbits Sun', 'DEEP'),
      /Circuit breaker open/
    );
    assert.deepEqual(calls, ['/api/v1/verify/stream']);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('streamVerifyClaim does not retry /check on HTTP 422 validation error', async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    calls.push(url);
    return new Response(JSON.stringify({ detail: 'Claim must be in English' }), { status: 422 });
  };
  try {
    await assert.rejects(
      () => streamVerifyClaim('Hola mundo', 'FAST'),
      /Claim must be in English/
    );
    assert.deepEqual(calls, ['/api/v1/verify/stream']);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('streamVerifyClaim falls back to /check on HTTP 502 with identical idempotency key and request_id', async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({
      url,
      idem: init?.headers?.['X-Idempotency-Key'],
      body: JSON.parse(init?.body || '{}'),
    });
    if (url.endsWith('/verify/stream')) {
      return new Response(JSON.stringify({ detail: 'Bad gateway' }), { status: 502 });
    }
    return new Response(JSON.stringify({ verdict: 'SUPPORTED', confidence: 0.91 }), { status: 200 });
  };
  try {
    const res = await streamVerifyClaim('Water boils at 100C', 'STANDARD');
    assert.equal(res.verdict, 'SUPPORTED');
    assert.equal(calls.length, 2);
    assert.deepEqual(
      calls.map((c) => c.url),
      ['/api/v1/verify/stream', '/api/v1/check']
    );
    assert.ok(calls[0].idem);
    assert.equal(calls[0].idem, calls[1].idem);
    assert.equal(calls[0].body.request_id, calls[1].body.request_id);
  } finally {
    globalThis.fetch = origFetch;
  }
});
