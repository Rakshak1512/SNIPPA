import { AlertCircle, CheckCircle2 } from 'lucide-react';

export function ToastContainer({ toasts }) {
  if (!toasts.length) return null;
  return (
    <div className="toast-container" aria-live="polite" aria-atomic="true">
      {toasts.map((t) => (
        <div key={t.id} className="toast" role="status">
          {t.type === 'error' ? (
            <AlertCircle size={16} color="var(--danger)" />
          ) : (
            <CheckCircle2 size={16} color="var(--success)" />
          )}
          <span>{t.message}</span>
        </div>
      ))}
    </div>
  );
}
