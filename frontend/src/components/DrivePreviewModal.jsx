import { useEffect } from 'react';
import { Download, X } from 'lucide-react';
import { formatBytes } from '../utils/format.js';

export default function DrivePreviewModal({ file, onClose }) {
  useEffect(() => {
    if (!file) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [file, onClose]);

  if (!file) return null;

  const isPdf = file.mime_type === 'application/pdf';
  const url = file.preview_url || file.download_url;

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label={`Preview ${file.file_name}`}>
      <div className="lightbox-content" onClick={(e) => e.stopPropagation()} style={{ width: 'min(94vw, 900px)' }}>
        {file.category === 'image' && (
          <img src={url} alt={file.file_name} className="lightbox-img" />
        )}
        {file.category === 'video' && (
          <video src={url} controls className="lightbox-img" style={{ width: '100%', maxHeight: '75vh' }} />
        )}
        {file.category === 'audio' && (
          <div className="modal-card" style={{ textAlign: 'center' }}>
            <p style={{ margin: '0 0 0.75rem', fontWeight: 600 }}>{file.file_name}</p>
            <audio src={url} controls style={{ width: '100%' }} />
          </div>
        )}
        {isPdf && (
          <iframe
            src={url}
            title={file.file_name}
            style={{
              width: '100%',
              height: '76vh',
              border: '1px solid var(--border)',
              borderRadius: 'var(--radius-md)',
              background: '#fff',
            }}
          />
        )}
        {file.category !== 'image' && file.category !== 'video' && file.category !== 'audio' && !isPdf && (
          <div className="modal-card" style={{ textAlign: 'center' }}>
            <p style={{ margin: '0 0 0.4rem', fontWeight: 600 }}>{file.file_name}</p>
            <p style={{ margin: 0, color: 'var(--text-secondary)', fontSize: '0.88rem' }}>
              Inline preview is available for images, videos, audio, and PDFs. Click Download below to open this file.
            </p>
          </div>
        )}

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
          <span style={{ fontSize: '0.86rem', fontWeight: 550 }}>{file.file_name}</span>
          <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>{formatBytes(file.file_size)}</span>
          {file.download_url && (
            <a href={file.download_url} download={file.file_name} className="btn btn-sm btn-primary" rel="noopener">
              <Download size={14} />
              Download
            </a>
          )}
          <button type="button" className="btn btn-sm" onClick={onClose}>
            <X size={14} />
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
