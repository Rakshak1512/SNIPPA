import { useEffect, useState } from 'react';
import { Copy, Download, Link2, X } from 'lucide-react';
import { resolveApiUrl } from '../utils/api.js';
import { copyImageFromUrl, copyText } from '../utils/clipboard.js';
import { formatBytes } from '../utils/format.js';

export default function ImageLightbox({ file, onClose, onNotify }) {
  const [copying, setCopying] = useState(false);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  if (!file) return null;

  const handleCopyImage = async () => {
    if (copying) return;
    setCopying(true);
    try {
      const res = await copyImageFromUrl(resolveApiUrl(file.preview_url));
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
    setCopying(true);
    try {
      const rawUrl = file.preview_url || file.download_url;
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

  return (
    <div
      className="modal-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`Preview of ${file.original_filename}`}
    >
      <div className="lightbox-content" onClick={(e) => e.stopPropagation()}>
        <img
          src={resolveApiUrl(file.preview_url)}
          alt={file.original_filename}
          className="lightbox-img"
        />
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.6rem',
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border)',
            borderRadius: 'var(--radius-md)',
            padding: '0.55rem 0.9rem',
          }}
        >
          <span style={{ fontSize: '0.86rem', fontWeight: 550 }}>{file.original_filename}</span>
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
            {formatBytes(file.stored_size)}
          </span>
          <button
            type="button"
            className="btn btn-sm"
            onClick={handleCopyImage}
            disabled={copying}
          >
            <Copy size={14} />
            <span>Copy Image</span>
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={handleCopyLink}
            disabled={copying}
          >
            <Link2 size={14} />
            <span>Copy Image Link</span>
          </button>
          <a
            href={resolveApiUrl(file.download_url)}
            download={file.original_filename}
            className="btn btn-sm btn-primary"
          >
            <Download size={14} />
            Download
          </a>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            <X size={14} />
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
