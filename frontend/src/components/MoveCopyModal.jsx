import { useEffect, useState } from 'react';
import { Folder, X } from 'lucide-react';

export default function MoveCopyModal({ state, folders, onClose, onConfirm }) {
  const [selectedFolderId, setSelectedFolderId] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (state) {
      setSelectedFolderId(state.file.folder_id || '');
    }
  }, [state]);

  useEffect(() => {
    if (!state) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [state, onClose]);

  if (!state) return null;

  const folderMap = new Map(folders.map((f) => [f.id, f]));
  const buildPath = (f) => {
    const parts = [];
    let curr = f;
    let guard = 0;
    while (curr && guard < 20) {
      parts.unshift(curr.name);
      curr = curr.parent_id ? folderMap.get(curr.parent_id) : null;
      guard += 1;
    }
    return parts.join(' / ');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onConfirm(state.mode, state.file, selectedFolderId || null);
      onClose();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-labelledby="move-copy-title">
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="move-copy-title" className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <Folder size={17} />
            {state.mode === 'move' ? 'Move file' : 'Copy file'}: {state.file.file_name}
          </h2>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="dest-folder">Destination folder</label>
            <select
              id="dest-folder"
              className="input"
              value={selectedFolderId}
              onChange={(e) => setSelectedFolderId(e.target.value)}
            >
              <option value="">Drive Root</option>
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {buildPath(f)}
                </option>
              ))}
            </select>
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? 'Working...' : state.mode === 'move' ? 'Move here' : 'Copy here'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
