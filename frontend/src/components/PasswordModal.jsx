import { useEffect, useState } from 'react';
import { Lock, X } from 'lucide-react';

export function PasswordModal({ open, isProtected, onClose, onSetPassword, onRemovePassword }) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) {
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setError('');
    }
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const handleSetSubmit = async (e) => {
    e.preventDefault();
    setError('');
    if (newPassword.length < 4) {
      setError('Password must be at least 4 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setSubmitting(true);
    try {
      await onSetPassword(newPassword, isProtected ? currentPassword : null);
      onClose();
    } catch (err) {
      setError(err.message || 'Could not update password.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRemove = async () => {
    setError('');
    if (!currentPassword) {
      setError('Enter the current password to remove protection.');
      return;
    }
    setSubmitting(true);
    try {
      await onRemovePassword(currentPassword);
      onClose();
    } catch (err) {
      setError(err.message || 'Could not remove password.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-labelledby="pw-modal-title">
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="pw-modal-title" className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <Lock size={17} />
            {isProtected ? 'Manage Pad Password' : 'Protect Pad with Password'}
          </h2>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSetSubmit}>
          {isProtected && (
            <div className="field">
              <label htmlFor="pw-current">Current password</label>
              <input
                id="pw-current"
                type="password"
                className="input"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                required
                autoComplete="current-password"
              />
            </div>
          )}

          <div className="field">
            <label htmlFor="pw-new">{isProtected ? 'New password' : 'Password (min 4 characters)'}</label>
            <input
              id="pw-new"
              type="password"
              className="input"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={4}
              maxLength={128}
              required
              autoComplete="new-password"
            />
          </div>

          <div className="field">
            <label htmlFor="pw-confirm">Confirm password</label>
            <input
              id="pw-confirm"
              type="password"
              className="input"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              minLength={4}
              maxLength={128}
              required
              autoComplete="new-password"
            />
          </div>

          {error && (
            <p style={{ color: 'var(--danger)', fontSize: '0.84rem', margin: '0 0 0.75rem' }} role="alert">
              {error}
            </p>
          )}

          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '0.5rem', flexWrap: 'wrap' }}>
            {isProtected ? (
              <button
                type="button"
                className="btn btn-danger"
                onClick={handleRemove}
                disabled={submitting}
              >
                Remove password
              </button>
            ) : (
              <span />
            )}
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <button type="button" className="btn" onClick={onClose} disabled={submitting}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={submitting}>
                {submitting ? 'Saving...' : isProtected ? 'Update password' : 'Set password'}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
