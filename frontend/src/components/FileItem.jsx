import { Download, Eye, FileArchive, FileText, Image as ImageIcon, Trash2 } from 'lucide-react';
import { resolveApiUrl } from '../utils/api.js';
import { compressionSavingsLabel, formatBytes } from '../utils/format.js';
import { CountdownBadge } from './CountdownBadge.jsx';

export function FileItem({ item, nowMs, onPreview, onDelete, deleting }) {
  const savings = compressionSavingsLabel(item.original_size, item.stored_size);

  return (
    <article className="file-card">
      {item.is_image && item.preview_url ? (
        <button
          type="button"
          className="file-thumb-btn"
          onClick={() => onPreview(item)}
          aria-label={`Preview ${item.original_filename}`}
          title="Click to preview image"
        >
          <img
            src={resolveApiUrl(item.preview_url)}
            alt={item.original_filename}
            className="file-thumb-img"
            loading="lazy"
            decoding="async"
          />
        </button>
      ) : (
        <div className="file-thumb-btn" style={{ cursor: 'default' }} aria-hidden="true">
          {item.is_image ? (
            <ImageIcon size={20} color="var(--accent-hover)" />
          ) : /\.(zip|7z|rar|tar|gz|tgz)$/i.test(item.original_filename || '') ? (
            <FileArchive size={20} color="var(--warning)" />
          ) : (
            <FileText size={20} color="var(--text-secondary)" />
          )}
        </div>
      )}

      <div className="file-meta">
        <div className="file-name" title={item.original_filename}>
          {item.original_filename}
        </div>
        <div className="file-sub">
          {savings ? (
            <span className="badge badge-success" style={{ padding: '0.1rem 0.45rem', fontSize: '0.72rem' }}>
              {savings}
              {item.is_compressed ? ' · gzip' : ''}
            </span>
          ) : (
            <span>
              {formatBytes(item.original_size)}
              {item.is_compressed ? ' · gzip' : ''}
            </span>
          )}
          <CountdownBadge expiresAt={item.expires_at} nowMs={nowMs} prefix="" compact />
        </div>
      </div>

      <div className="file-actions">
        {item.is_image && item.preview_url && (
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            onClick={() => onPreview(item)}
            aria-label={`Preview ${item.original_filename}`}
            title="Preview"
          >
            <Eye size={16} />
          </button>
        )}
        <a
          href={resolveApiUrl(item.download_url)}
          download={item.original_filename}
          className="btn btn-ghost btn-icon"
          aria-label={`Download ${item.original_filename}`}
          title="Download original file"
          rel="noopener"
        >
          <Download size={16} />
        </a>
        <button
          type="button"
          className="btn btn-ghost btn-icon btn-danger"
          onClick={() => onDelete(item)}
          disabled={deleting}
          aria-label={`Delete ${item.original_filename}`}
          title="Delete file"
        >
          <Trash2 size={16} />
        </button>
      </div>
    </article>
  );
}
