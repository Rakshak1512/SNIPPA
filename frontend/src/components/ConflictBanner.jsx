import { AlertTriangle } from 'lucide-react';

export function ConflictBanner({ conflict, onUseRemote, onKeepMine, onMergeBoth }) {
  if (!conflict) return null;

  return (
    <div className="banner banner-warning" role="alert">
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem' }}>
        <AlertTriangle size={18} />
        <div>
          <strong>Edit conflict detected.</strong> Another device saved version{' '}
          {conflict.latestVersion} while you had unsaved changes.
        </div>
      </div>
      <div className="banner-actions">
        <button type="button" className="btn btn-sm" onClick={onUseRemote}>
          Load latest
        </button>
        <button type="button" className="btn btn-sm" onClick={onMergeBoth}>
          Merge both
        </button>
        <button type="button" className="btn btn-sm btn-primary" onClick={onKeepMine}>
          Keep mine
        </button>
      </div>
    </div>
  );
}
