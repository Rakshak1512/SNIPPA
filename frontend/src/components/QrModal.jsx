import { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { Copy, QrCode, X } from 'lucide-react';

export default function QrModal({ url, slug, onClose, onCopyLink }) {
  const [dataUrl, setDataUrl] = useState('');

  useEffect(() => {
    let active = true;
    QRCode.toDataURL(url, {
      width: 240,
      margin: 2,
      color: { dark: '#111318', light: '#ffffff' },
    })
      .then((res) => {
        if (active) setDataUrl(res);
      })
      .catch(() => {});

    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      active = false;
      window.removeEventListener('keydown', onKey);
    };
  }, [url, onClose]);

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-labelledby="qr-title">
      <div className="modal-card" style={{ textAlign: 'center' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="qr-title" className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <QrCode size={17} />
            Share /{slug}
          </h2>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="qr-frame">
          {dataUrl ? (
            <img src={dataUrl} alt={`QR code for /${slug}`} width={220} height={220} />
          ) : (
            <div style={{ width: 220, height: 220, display: 'grid', placeItems: 'center', color: '#4e5563' }}>
              Generating QR...
            </div>
          )}
        </div>

        <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', wordBreak: 'break-all', margin: '0.5rem 0 1rem' }}>
          {url}
        </p>

        <div style={{ display: 'flex', justifyContent: 'center', gap: '0.5rem' }}>
          <button type="button" className="btn btn-primary" onClick={onCopyLink}>
            <Copy size={15} />
            Copy link
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
