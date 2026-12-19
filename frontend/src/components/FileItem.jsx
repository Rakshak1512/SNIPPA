import { useState } from 'react';
import { Copy, Download, Eye, FileArchive, FileText, Image as ImageIcon, Link2, Trash2 } from 'lucide-react';
import { resolveApiUrl } from '../utils/api.js';
import { copyImageFromUrl, copyText } from '../utils/clipboard.js';
import { compressionSavingsLabel, formatBytes } from '../utils/format.js';
import { CountdownBadge } from './CountdownBadge.jsx';

export function FileItem({ item, nowMs, onPreview, onDelete, onNotify, deleting }) {
  const [copying, setCopying] = useState(false);
  const savings = compressionSavingsLabel(item.original_size, item.stored_size);

  const isExpired = item.expires_at && new Date(item.expires_at).getTime() <= (nowMs || Date.now());

  const handleCopyImage = async () => {
    if (copying) return;
    if (isExpired) {
      onNotify?.('This pad has expired and its content has been permanently deleted.', 'error');
      return;
    }
    setCopying(true);
    try {
      const res = await copyImageFromUrl(resolveApiUrl(item.preview_url));
      if (res.ok) {
        onNotify?.('Image copied successfully!');
      } else {
        onNotify?.(res.error || 'Copy failed. Please try again.', 'error');
      }
    } finally {
      setCopying(false);
    }
  };

  const handleCopyLink = async () => {
    if (copying) return;
    if (isExpired) {
      onNotify?.('This pad has expired and its content has been permanently deleted.', 'error');
      return;
    }
    setCopying(true);
    try {
      const rawUrl = item.is_image && item.preview_url ? item.preview_url : item.download_url;
      const fullUrl = resolveApiUrl(rawUrl);
      const absUrl = fullUrl.startsWith('http') ? fullUrl : `${window.location.origin}${fullUrl}`;
      const res = await copyText(absUrl);
      if (res.ok) {
        onNotify?.('File link copied!');
      } else {
        onNotify?.(res.error || 'Copy failed. Please try again.', 'error');
      }
    } finally {
      setCopying(false);
    }
  };

  const handleCopyName = async () => {
    if (copying) return;
    setCopying(true);
    try {
      const res = await copyText(item.original_filename);
      if (res.ok) {
        onNotify?.('Copied successfully!');
      } else {
        onNotify?.(res.error || 'Copy failed. Please try again.', 'error');
      }
    } finally {
      setCopying(false);
    }
  };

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
        {item.is_image && item.preview_url ? (
          <>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={handleCopyImage}
              disabled={copying}
              aria-label={`Copy image ${item.original_filename}`}
              title="Copy image"
            >
              <Copy size={15} />
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={handleCopyLink}
              disabled={copying}
              aria-label={`Copy image link for ${item.original_filename}`}
              title="Copy image link"
            >
              <Link2 size={15} />
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={() => onPreview(item)}
              aria-label={`Preview ${item.original_filename}`}
              title="Preview"
            >
              <Eye size={16} />
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={handleCopyName}
              disabled={copying}
              aria-label={`Copy file name ${item.original_filename}`}
              title="Copy file name"
            >
              <Copy size={15} />
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={handleCopyLink}
              disabled={copying}
              aria-label={`Copy file link for ${item.original_filename}`}
              title="Copy file link"
            >
              <Link2 size={15} />
            </button>
          </>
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
