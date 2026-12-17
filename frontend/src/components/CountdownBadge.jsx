import { Clock } from 'lucide-react';
import { useNowTick } from '../hooks/useCountdown.js';
import { formatCountdown } from '../utils/format.js';

export function CountdownBadge({ expiresAt, nowMs, prefix = 'Expires in', compact = false }) {
  const liveNow = useNowTick(nowMs === undefined ? 1000 : 0);
  const currentMs = nowMs ?? liveNow;
  const label = formatCountdown(expiresAt, currentMs);
  const diffMs = expiresAt ? new Date(expiresAt).getTime() - currentMs : Infinity;
  const isUrgent = diffMs > 0 && diffMs < 60 * 60 * 1000;
  const isExpired = label === 'Expired';

  const variant = isExpired
    ? 'badge-danger'
    : isUrgent
    ? 'badge-warning'
    : '';

  return (
    <span
      className={`badge ${variant}`}
      title={expiresAt ? `Deletes at ${new Date(expiresAt).toLocaleString()}` : undefined}
    >
      <Clock size={compact ? 11 : 13} aria-hidden="true" />
      <span>{prefix ? `${prefix} ${label}` : label}</span>
    </span>
  );
}
