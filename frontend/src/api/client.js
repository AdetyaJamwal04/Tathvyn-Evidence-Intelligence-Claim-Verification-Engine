/**
 * Tathvyn API Client with Real-Time Server-Sent Events (SSE) Streaming
 * and Distributed Background Research Polling.
 */

export function resolveBaseUrl(
  locationObj = typeof window !== 'undefined' ? window.location : undefined,
  viteApiUrl = typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env.VITE_API_URL : ''
) {
  const envUrl = (viteApiUrl || '').replace(/\/+$/, '');
  const hostname = locationObj?.hostname || '';
  const isLocal = hostname === 'localhost' || hostname === '127.0.0.1';
  return isLocal ? '' : envUrl;
}

export function sanitizeCitationUrl(url) {
  if (!url || typeof url !== 'string') return null;
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : null;
  } catch {
    return null;
  }
}

function _generateRequestId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

const BASE_URL = resolveBaseUrl();

/**
 * Stream verification progress events in real-time until completion.
 *
 * @param {string} claim The claim text to verify.
 * @param {string} depth "FAST", "STANDARD", or "DEEP"
 * @param {function} onStageUpdate Callback receiving { stage, message, queries?, atomic_claims? }
 * @returns {Promise<object>} Final ClaimVerificationResponse object
 */
export async function streamVerifyClaim(claim, depth = 'FAST', onStageUpdate = () => {}) {
  const normalizedDepth = (depth || 'FAST').toUpperCase();
  const requestId = _generateRequestId();

  try {
    onStageUpdate({
      stage: 'ANALYZING',
      message: `Connecting to Tathvyn Verification Engine (${normalizedDepth})...`,
    });

    const response = await fetch(`${BASE_URL}/api/v1/verify/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
        'X-Idempotency-Key': requestId,
      },
      body: JSON.stringify({ claim, depth: normalizedDepth, request_id: requestId }),
    });

    if (!response.ok) {
      const errBody = await response.json().catch(() => ({}));
      const err = new Error(errBody.detail || errBody.title || `Server responded with ${response.status}`);
      err.status = response.status;
      throw err;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalResult = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || ''; // Keep incomplete trailing fragment in buffer

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed.startsWith('data:')) continue;
        const jsonStr = trimmed.replace(/^data:\s*/, '');
        if (!jsonStr) continue;

        let eventData;
        try {
          eventData = JSON.parse(jsonStr);
        } catch (e) {
          console.warn('Could not parse SSE event:', jsonStr, e);
          continue;
        }

        if (eventData.stage === 'COMPLETED') {
          finalResult = eventData.result;
        } else if (eventData.stage === 'FAILED') {
          const err = new Error(eventData.error || 'Verification failed');
          err.noFallback = true;
          throw err;
        } else {
          onStageUpdate(eventData);
        }
      }
    }

    if (finalResult) {
      return finalResult;
    }

    throw new Error('Stream concluded without returning a completed verdict.');
  } catch (error) {
    if (error?.noFallback || (error?.status >= 400 && error?.status < 500)) {
      throw error;
    }
    console.warn('Streaming error, falling back to standard verification endpoint:', error);
    // Fallback to synchronous endpoint only on transport/5xx/truncated stream failures
    return await fallbackSyncVerify(claim, normalizedDepth, onStageUpdate, requestId);
  }
}

/**
 * Fallback to standard synchronous check endpoint preserving exact idempotency key
 */
async function fallbackSyncVerify(claim, depth, onStageUpdate, requestId) {
  onStageUpdate({
    stage: 'SEARCHING',
    message: 'Evaluating multi-source evidence...',
  });

  const res = await fetch(`${BASE_URL}/api/v1/check`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Idempotency-Key': requestId,
    },
    body: JSON.stringify({ claim, depth, request_id: requestId }),
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || errorData.title || `Backend error: ${res.statusText}`);
  }

  return await res.json();
}

/**
 * Dispatch an asynchronous deep research background job.
 */
export async function dispatchAsyncJob(claim, depth = 'DEEP') {
  const res = await fetch(`${BASE_URL}/api/v1/research`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ claim, depth: depth.toUpperCase() }),
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || errorData.title || `Backend error: ${res.statusText}`);
  }

  return await res.json();
}

/**
 * Poll status and result for an asynchronous background job.
 */
export async function pollAsyncJob(jobId) {
  const res = await fetch(`${BASE_URL}/api/v1/research/${jobId}`, {
    method: 'GET',
    headers: { 'Accept': 'application/json' },
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || errorData.title || `Backend error: ${res.statusText}`);
  }

  return await res.json();
}

/**
 * Quick diagnostic health check to verify backend connectivity.
 */
export async function checkHealth() {
  try {
    const res = await fetch(`${BASE_URL}/api/v1/health`, {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
    });
    if (!res.ok) {
      return { status: 'unhealthy', http_status: res.status };
    }
    const data = await res.json();
    return { status: 'healthy', ...data };
  } catch (err) {
    return { status: 'offline', error: err.message };
  }
}
