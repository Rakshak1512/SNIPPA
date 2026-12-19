import { FolderOpen } from 'lucide-react';
import { formatBytes, MAX_PAD_BYTES } from '../utils/format.js';
import { FileItem } from './FileItem.jsx';

export function FileList({
  items,
  total,
  usedBytes,
  maxPadBytes = MAX_PAD_BYTES,
  hasMore,
  loading,
  loadingMore,
  deletingId,
  nowMs,
  onLoadMore,
  onPreview,
  onDelete,
  onNotify,
}) {
  const pct = Math.min(100, Math.round((usedBytes / maxPadBytes) * 100));

  return (
    <div>
      <div className="quota-bar-wrap">
        <div className="quota-label">
          <span>
            {total} {total === 1 ? 'file' : 'files'}
          </span>
          <span>
            {formatBytes(usedBytes)} / {formatBytes(maxPadBytes)}
          </span>
        </div>
        <div className="progress-track" aria-label="Pad storage usage">
          <div
            className="progress-fill"
            style={{
              width: `${pct}%`,
              background: pct > 90 ? 'var(--danger)' : 'var(--accent)',
            }}
          />
        </div>
      </div>

      {loading && items.length === 0 ? (
        <div className="loading-state">Loading files...</div>
      ) : items.length === 0 ? (
        <div className="empty-state">
          <FolderOpen size={26} color="var(--text-muted)" aria-hidden="true" />
          <p style={{ margin: '0.45rem 0 0', fontSize: '0.86rem' }}>
            No files yet. Drop, pick, or paste an image or document above.
          </p>
        </div>
      ) : (
        <div className="file-list">
          {items.map((item) => (
            <FileItem
              key={item.id}
              item={item}
              nowMs={nowMs}
              onPreview={onPreview}
              onDelete={onDelete}
              onNotify={onNotify}
              deleting={deletingId === item.id}
            />
          ))}

          {hasMore && (
            <button
              type="button"
              className="btn"
              style={{ width: '100%', marginTop: '0.25rem' }}
              onClick={onLoadMore}
              disabled={loadingMore}
            >
              {loadingMore ? 'Loading...' : `Load more (${total - items.length} remaining)`}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
