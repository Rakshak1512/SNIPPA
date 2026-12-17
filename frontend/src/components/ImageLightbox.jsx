import { useEffect } from 'react';
import { Download, X } from 'lucide-react';
import { resolveApiUrl } from '../utils/api.js';
import { formatBytes } from '../utils/format.js';

export default function ImageLightbox({ file, onClose }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  if (!file) return null;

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
