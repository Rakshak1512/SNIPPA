const RAW_API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';
export const API_BASE_URL = RAW_API_BASE.replace(/\/+$/, '');

export function getClientId() {
  const key = 'snippa-client-id';
  try {
    let existing = sessionStorage.getItem(key);
    if (!existing) {
      existing = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
      sessionStorage.setItem(key, existing);
    }
    return existing;
  } catch {
    return 'web-client';
  }
}

const padTokens = new Map();

export function getPadToken(slug) {
  return padTokens.get(slug) || '';
}

export function setPadToken(slug, token) {
  if (!slug) return;
  if (token) {
    padTokens.set(slug, token);
  } else {
    padTokens.delete(slug);
  }
}

export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, { method = 'GET', body, slug, signal } = {}) {
  const headers = {
    'X-Client-Id': getClientId(),
  };
  if (slug) {
    const token = getPadToken(slug);
    if (token) headers['X-Pad-Token'] = token;
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err) {
    if (err?.name === 'AbortError') throw err;
    throw new ApiError(
      'Cannot reach server (network or CORS error). Check your connection and backend URL.',
      0
    );
  }

  if (res.status === 204) return null;

  const contentType = res.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await res.json() : null;

  if (!res.ok) {
    const msg =
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.message || `Request failed (${res.status})`;
    throw new ApiError(msg, res.status, data?.detail);
  }

  return data;
}

export function getWebSocketUrl(slug) {
  const wsBase = API_BASE_URL.replace(/^http/i, 'ws');
  const token = getPadToken(slug);
  const query = token ? `?token=${encodeURIComponent(token)}` : '';
  return `${wsBase}/api/pads/${encodeURIComponent(slug)}/ws${query}`;
}

export function resolveApiUrl(pathOrUrl) {
  if (!pathOrUrl) return '';
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  return `${API_BASE_URL}${pathOrUrl.startsWith('/') ? '' : '/'}${pathOrUrl}`;
}

function parseXhrError(xhr, fallbackLabel) {
  let parsed = null;
  try {
    parsed = JSON.parse(xhr.responseText || '{}');
  } catch {
    parsed = null;
  }
  const msg =
    typeof parsed?.detail === 'string'
      ? parsed.detail
      : parsed?.message || `${fallbackLabel} (${xhr.status})`;
  return new ApiError(msg, xhr.status, parsed?.detail);
}

async function computeSha256Hex(blob) {
  try {
    if (!blob || !globalThis.crypto?.subtle || typeof blob.arrayBuffer !== 'function') {
      return null;
    }
    const buf = await blob.arrayBuffer();
    const digest = await globalThis.crypto.subtle.digest('SHA-256', buf);
    return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
  } catch {
    return null;
  }
}

function putBlobDirect(uploadUrl, blob, contentType, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', uploadUrl);
    xhr.timeout = 90000;
    if (contentType) {
      xhr.setRequestHeader('Content-Type', contentType);
    }
    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && onProgress) {
        onProgress(Math.min(94, Math.round((evt.loaded / evt.total) * 94)));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve();
      } else {
        reject(parseXhrError(xhr, 'Direct storage upload failed'));
      }
    };
    xhr.ontimeout = () =>
      reject(new ApiError('Upload timed out. Check your connection and try again.', 0));
    xhr.onerror = () =>
      reject(new ApiError('Network or CORS error while uploading to storage.', 0));
    xhr.send(blob);
  });
}

function uploadMultipart(slug, prepared, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE_URL}/api/pads/${encodeURIComponent(slug)}/files`);
    xhr.timeout = 90000;
    xhr.setRequestHeader('X-Client-Id', getClientId());
    const token = getPadToken(slug);
    if (token) xhr.setRequestHeader('X-Pad-Token', token);

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && onProgress) {
        onProgress(Math.round((evt.loaded / evt.total) * 100));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText || '{}'));
        } catch {
          reject(new ApiError('Invalid server response after upload.', xhr.status));
        }
      } else {
        reject(parseXhrError(xhr, 'Upload failed'));
      }
    };

    xhr.ontimeout = () =>
      reject(new ApiError('Upload timed out. Check your connection and try again.', 0));
    xhr.onerror = () =>
      reject(new ApiError('Network error while uploading file.', 0));

    const form = new FormData();
    form.append('file', prepared.uploadBlob, prepared.uploadFilename);
    form.append('is_compressed', String(prepared.isCompressed));
    form.append('original_filename', prepared.originalFilename);
    form.append('original_mime', prepared.originalMime);
    form.append('original_size', String(prepared.originalSize));
    form.append(
      'source_size',
      String(prepared.preOptimizeSize ?? prepared.originalSize)
    );
    xhr.send(form);
  });
}

export const api = {
  getPad: (slug, signal) => request(`/api/pads/${encodeURIComponent(slug)}`, { slug, signal }),
  updatePadText: (slug, payload) =>
    request(`/api/pads/${encodeURIComponent(slug)}`, {
      method: 'PATCH',
      slug,
      body: payload,
    }),
  unlockPad: (slug, password) =>
    request(`/api/pads/${encodeURIComponent(slug)}/unlock`, {
      method: 'POST',
      slug,
      body: { password },
    }),
  setPadPassword: (slug, payload) =>
    request(`/api/pads/${encodeURIComponent(slug)}/password`, {
      method: 'POST',
      slug,
      body: payload,
    }),
  removePadPassword: (slug, currentPassword) =>
    request(`/api/pads/${encodeURIComponent(slug)}/password`, {
      method: 'DELETE',
      slug,
      body: { current_password: currentPassword || null },
    }),
  listFiles: (slug, { limit = 12, offset = 0 } = {}) =>
    request(`/api/pads/${encodeURIComponent(slug)}/files?limit=${limit}&offset=${offset}`, {
      slug,
    }),
  deleteFile: (slug, fileId) =>
    request(`/api/pads/${encodeURIComponent(slug)}/files/${encodeURIComponent(fileId)}`, {
      method: 'DELETE',
      slug,
    }),
  uploadFileWithProgress: async (slug, prepared, onProgress) => {
    let init = null;
    try {
      init = await request(`/api/pads/${encodeURIComponent(slug)}/files/upload-url`, {
        method: 'POST',
        slug,
        body: {
          filename: prepared.originalFilename || prepared.uploadFilename,
          mime_type: prepared.originalMime || 'application/octet-stream',
          is_compressed: Boolean(prepared.isCompressed),
          stored_size: prepared.storedSize ?? prepared.uploadBlob.size,
          original_size: prepared.originalSize ?? prepared.uploadBlob.size,
          source_size: prepared.preOptimizeSize ?? prepared.originalSize ?? prepared.uploadBlob.size,
        },
      });
    } catch (err) {
      if (!(err instanceof ApiError && (err.status === 404 || err.status === 405))) {
        throw err;
      }
    }

    if (init?.upload_url) {
      try {
        const [, sha256] = await Promise.all([
          putBlobDirect(init.upload_url, prepared.uploadBlob, init.content_type, onProgress),
          computeSha256Hex(prepared.uploadBlob),
        ]);
        const item = await request(`/api/pads/${encodeURIComponent(slug)}/files/confirm`, {
          method: 'POST',
          slug,
          body: { confirm_token: init.confirm_token, ...(sha256 ? { sha256 } : {}) },
        });
        onProgress?.(100);
        return item;
      } catch (err) {
        // Fallback to multipart if direct storage PUT is blocked on smaller payloads
        if (!(err instanceof ApiError && err.status === 0 && prepared.uploadBlob.size <= 4 * 1024 * 1024)) {
          throw err;
        }
      }
    }

    return uploadMultipart(slug, prepared, onProgress);
  },
};
