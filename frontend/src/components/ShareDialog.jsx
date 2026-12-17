import { useEffect, useState } from 'react';
import { Check, Copy, Share2, X } from 'lucide-react';
import { driveApi } from '../utils/driveApi.js';

export default function ShareDialog({ target, onClose, onCreated }) {
  const [expiresHours, setExpiresHours] = useState('24');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [createdShare, setCreatedShare] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!target) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [target, onClose]);

  if (!target) return null;

  const shareUrl = createdShare ? `${window.location.origin}/s/${createdShare.token}` : '';

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const payload = {
        resource_type: target.type,
        resource_id: target.id,
        expires_in_hours: expiresHours === 'never' ? null : Number(expiresHours),
        password: password.trim() ? password.trim() : null,
      };
      const res = await driveApi.createShare(payload);
      setCreatedShare(res);
      onCreated?.(res);
    } catch (err) {
      setError(err.message || 'Could not create share link.');
    } finally {
      setBusy(false);
    }
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard failure
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-labelledby="share-dialog-title">
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="share-dialog-title" className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <Share2 size={17} />
            Share {target.type}: {target.name}
          </h2>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        {createdShare ? (
          <div>
            <p style={{ fontSize: '0.86rem', color: 'var(--text-secondary)', marginTop: 0 }}>
              Share link ready. Anyone with this link {createdShare.protected ? 'and password ' : ''}can access it.
            </p>
            <div className="slug-input-wrap" style={{ minHeight: 42, marginBottom: '0.85rem' }}>
              <input type="text" readOnly value={shareUrl} className="slug-input" style={{ fontSize: '0.84rem' }} />
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
              <button type="button" className="btn btn-primary" onClick={handleCopy}>
                {copied ? <Check size={14} /> : <Copy size={14} />}
                <span>{copied ? 'Copied' : 'Copy link'}</span>
              </button>
              <button type="button" className="btn" onClick={onClose}>
                Done
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit}>
            <div className="field">
              <label htmlFor="share-expiry">Link expiration</label>
              <select
                id="share-expiry"
                className="input"
                value={expiresHours}
                onChange={(e) => setExpiresHours(e.target.value)}
              >
                <option value="1">1 hour</option>
                <option value="24">24 hours</option>
                <option value="168">7 days</option>
                <option value="720">30 days</option>
                <option value="never">No expiration</option>
              </select>
            </div>

            <div className="field">
              <label htmlFor="share-password">Optional password (min 4 characters)</label>
              <input
                id="share-password"
                type="password"
                className="input"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                minLength={4}
                maxLength={128}
                placeholder="Leave blank for link-only access"
              />
            </div>

            {error && (
              <p style={{ color: 'var(--danger)', fontSize: '0.84rem', margin: '0 0 0.75rem' }} role="alert">
                {error}
              </p>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
              <button type="button" className="btn" onClick={onClose} disabled={busy}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? 'Creating...' : 'Create share link'}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
