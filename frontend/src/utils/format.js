export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_PAD_BYTES = 50 * 1024 * 1024;

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const idx = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  const val = bytes / 1024 ** idx;
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

export function formatCountdown(expiresAtIso, nowMs = Date.now()) {
  if (!expiresAtIso) return '—';
  const diffMs = new Date(expiresAtIso).getTime() - nowMs;
  if (!Number.isFinite(diffMs) || diffMs <= 0) return 'Expired';
  const totalSec = Math.floor(diffMs / 1000);
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  return `${String(hrs).padStart(2, '0')}h ${String(mins).padStart(2, '0')}m ${String(secs).padStart(2, '0')}s`;
}

export function normalizePadInput(raw) {
  return String(raw || '')
    .trim()
    .replace(/\s+/g, '-')
    .replace(/[^A-Za-z0-9_-]/g, '')
    .slice(0, 64);
}

export function isValidPadSlug(slug) {
  return /^[A-Za-z0-9_-]{1,64}$/.test(slug || '');
}

export function compressionSavingsLabel(originalBytes, storedBytes) {
  if (!originalBytes || storedBytes >= originalBytes) return null;
  const pct = Math.round(((originalBytes - storedBytes) / originalBytes) * 100);
  return `${formatBytes(originalBytes)} → ${formatBytes(storedBytes)} (-${pct}%)`;
}
