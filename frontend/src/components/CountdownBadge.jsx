import { Clock } from 'lucide-react';
import { formatCountdown } from '../utils/format.js';

export function CountdownBadge({ expiresAt, nowMs, prefix = 'Expires in', compact = false }) {
  const label = formatCountdown(expiresAt, nowMs);
  const diffMs = expiresAt ? new Date(expiresAt).getTime() - nowMs : Infinity;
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
