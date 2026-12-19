import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertCircle, Copy, Download, Eye, FileText, Folder, Image as ImageIcon, KeyRound, Link2, Lock, StickyNote } from 'lucide-react';
import { shareApi } from '../utils/driveApi.js';
import { copyImageFromUrl, copyText, formatFolderHierarchyText } from '../utils/clipboard.js';
import { formatBytes } from '../utils/format.js';

const DrivePreviewModal = lazy(() => import('../components/DrivePreviewModal.jsx'));

export default function SharePage() {
  const { token = '' } = useParams();
  const [meta, setMeta] = useState(null);
  const [data, setData] = useState(null);
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(true);
  const [unlocking, setUnlocking] = useState(false);
  const [error, setError] = useState('');
  const [pwError, setPwError] = useState('');
  const [previewFile, setPreviewFile] = useState(null);
  const [copyMessage, setCopyMessage] = useState('');
  const [copyError, setCopyError] = useState('');
  const [copying, setCopying] = useState(false);

  const showCopyNotice = useCallback((ok, successMsg, errMsg = 'Copy failed. Please try again.') => {
    if (ok) {
      setCopyError('');
      setCopyMessage(successMsg);
      setTimeout(() => setCopyMessage(''), 2400);
    } else {
      setCopyMessage('');
      setCopyError(errMsg);
      setTimeout(() => setCopyError(''), 3000);
    }
  }, []);

  const handleCopyTextAction = useCallback(
    async (value, successMsg = 'Copied successfully!') => {
      if (copying) return;
      setCopying(true);
      try {
        const res = await copyText(value);
        showCopyNotice(res.ok, successMsg, res.error || 'Copy failed. Please try again.');
      } finally {
        setCopying(false);
      }
    },
    [copying, showCopyNotice],
  );

  const handleCopyImageAction = useCallback(
    async (fileObj) => {
      if (copying || !fileObj?.preview_url) return;
      setCopying(true);
      try {
        const res = await copyImageFromUrl(fileObj.preview_url);
        if (res.ok) {
          showCopyNotice(true, 'Image copied successfully!');
        } else {
          showCopyNotice(
            false,
            '',
            res.fallbackAvailable
              ? 'Direct image copy unavailable here. Use Copy Image Link instead.'
              : res.error || 'Copy failed. Please try again.',
          );
        }
      } finally {
        setCopying(false);
      }
    },
    [copying, showCopyNotice],
  );

  const loadShare = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const m = await shareApi.getMetadata(token);
      setMeta(m);
      if (!m.protected) {
        const content = await shareApi.access(token, null);
        setData(content);
      }
    } catch (err) {
      setError(err.message || 'Share link unavailable.');
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    loadShare();
  }, [loadShare]);

  const handleUnlock = async (e) => {
    e.preventDefault();
    setPwError('');
    setUnlocking(true);
    try {
      const content = await shareApi.access(token, password);
      setData(content);
    } catch (err) {
      setPwError(err.message || 'Incorrect password.');
    } finally {
      setUnlocking(false);
    }
  };

  if (loading) {
    return (
      <main className="pad-page">
        <div className="panel loading-state">Loading shared item...</div>
      </main>
    );
  }

  if (error) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <AlertCircle size={32} color="var(--danger)" />
          <h1 style={{ fontSize: '1.25rem', margin: '0.75rem 0 0.4rem' }}>Share Unavailable</h1>
          <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>{error}</p>
          <Link to="/" className="btn btn-primary">
            Go to SNIPPA
          </Link>
        </div>
      </main>
    );
  }

  if (meta?.protected && !data) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <Lock size={28} color="var(--accent)" />
          <h1 style={{ fontSize: '1.25rem', margin: '0.75rem 0 0.35rem' }}>Password-Protected Share</h1>
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginBottom: '1rem' }}>
            Enter the password to access this shared {meta.resource_type}.
          </p>
          <form onSubmit={handleUnlock} style={{ textAlign: 'left' }}>
            <div className="field">
              <label htmlFor="share-pw-input">Password</label>
              <input
                id="share-pw-input"
                type="password"
                className="input"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoFocus
                required
              />
            </div>
            {pwError && (
              <p style={{ color: 'var(--danger)', fontSize: '0.84rem', margin: '0 0 0.75rem' }} role="alert">
                {pwError}
              </p>
            )}
            <button type="submit" className="btn btn-primary" style={{ width: '100%' }} disabled={unlocking}>
              <KeyRound size={15} />
              <span>{unlocking ? 'Unlocking...' : 'Unlock share'}</span>
            </button>
          </form>
        </div>
      </main>
    );
  }

  return (
    <main className="pad-page">
      {(copyMessage || copyError) && (
        <div
          className={`toast ${copyError ? 'toast-error' : 'toast-success'}`}
          role="status"
          style={{ position: 'fixed', bottom: '1.25rem', right: '1.25rem', zIndex: 60 }}
        >
          {copyMessage || copyError}
        </div>
      )}

      {data?.resource_type === 'file' && data.file && (
        <div className="panel" style={{ maxWidth: 680, margin: '1rem auto', width: '100%' }}>
          <div className="panel-header">
            <h1 className="panel-title">
              <FileText size={16} />
              <span>Shared File</span>
            </h1>
            {data.expires_at && (
              <span className="badge">Expires {new Date(data.expires_at).toLocaleString()}</span>
            )}
          </div>
          <div style={{ padding: '1.25rem', display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
            <div>
              <h2 style={{ margin: '0 0 0.2rem', fontSize: '1.1rem' }}>{data.file.file_name}</h2>
              <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--text-secondary)' }}>
                {formatBytes(data.file.file_size)} &middot; {data.file.category}
              </p>
            </div>
            <div style={{ display: 'flex', gap: '0.55rem', flexWrap: 'wrap' }}>
              <button type="button" className="btn" onClick={() => setPreviewFile(data.file)}>
                <Eye size={15} />
                <span>Preview</span>
              </button>
              {data.file.category === 'image' && data.file.preview_url && (
                <button
                  type="button"
                  className="btn"
                  disabled={copying}
                  onClick={() => handleCopyImageAction(data.file)}
                >
                  <ImageIcon size={15} />
                  <span>Copy Image</span>
                </button>
              )}
              <button
                type="button"
                className="btn"
                disabled={copying}
                onClick={() => handleCopyTextAction(data.file.file_name, 'Copied successfully!')}
              >
                <Copy size={15} />
                <span>Copy File Name</span>
              </button>
              <button
                type="button"
                className="btn"
                disabled={copying}
                onClick={() =>
                  handleCopyTextAction(
                    data.file.download_url || window.location.href,
                    'File link copied!',
                  )
                }
              >
                <Link2 size={15} />
                <span>{data.file.category === 'image' ? 'Copy Image Link' : 'Copy File Link'}</span>
              </button>
              <a href={data.file.download_url} download={data.file.file_name} className="btn btn-primary" rel="noopener">
                <Download size={15} />
                <span>Download file</span>
              </a>
            </div>
          </div>
        </div>
      )}

      {data?.resource_type === 'folder' && data.folder && (
        <div className="panel" style={{ maxWidth: 820, margin: '1rem auto', width: '100%' }}>
          <div className="panel-header" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
            <h1 className="panel-title">
              <Folder size={16} color="var(--accent)" />
              <span>Shared Folder: {data.folder.name}</span>
            </h1>
            <div style={{ display: 'flex', gap: '0.45rem', flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-sm"
                disabled={copying}
                onClick={() => handleCopyTextAction(data.folder.name, 'Copied successfully!')}
              >
                <Copy size={13} />
                <span>Copy Folder Name</span>
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={copying}
                onClick={() => {
                  const text = formatFolderHierarchyText(data.folder, [], data.folder_files || []);
                  handleCopyTextAction(text, 'Folder contents copied!');
                }}
              >
                <Copy size={13} />
                <span>Copy Folder Contents</span>
              </button>
              {(data.folder_files || []).length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={copying}
                  onClick={() => {
                    const links = (data.folder_files || [])
                      .map((f) => `${f.file_name}: ${f.download_url}`)
                      .join('\n');
                    handleCopyTextAction(links, 'File link copied!');
                  }}
                >
                  <Link2 size={13} />
                  <span>Copy All File Links</span>
                </button>
              )}
              <a
                href={shareApi.folderZipUrl(token, password)}
                className="btn btn-sm btn-primary"
                download={`${data.folder.name}.zip`}
                rel="noopener"
              >
                <Download size={14} />
                <span>Download folder ZIP</span>
              </a>
            </div>
          </div>
          <div className="file-list" style={{ paddingTop: '0.75rem' }}>
            {data.folder_files.length === 0 ? (
              <div className="empty-state">This shared folder has no files.</div>
            ) : (
              data.folder_files.map((f) => (
                <div key={f.id} className="file-card">
                  <button type="button" className="file-thumb-btn" onClick={() => setPreviewFile(f)}>
                    {f.category === 'image' && f.preview_url ? (
                      <img src={f.preview_url} alt={f.file_name} className="file-thumb-img" loading="lazy" />
                    ) : (
                      <FileText size={18} color="var(--text-muted)" />
                    )}
                  </button>
                  <div className="file-meta">
                    <div className="file-name">{f.file_name}</div>
                    <div className="file-sub">{formatBytes(f.file_size)}</div>
                  </div>
                  <div className="file-actions">
                    <button type="button" className="btn btn-ghost btn-icon" onClick={() => setPreviewFile(f)} title="Preview">
                      <Eye size={15} />
                    </button>
                    {f.category === 'image' && f.preview_url && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-icon"
                        disabled={copying}
                        onClick={() => handleCopyImageAction(f)}
                        title="Copy Image"
                      >
                        <ImageIcon size={15} />
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon"
                      disabled={copying}
                      onClick={() => handleCopyTextAction(f.download_url, 'File link copied!')}
                      title="Copy File Link"
                    >
                      <Link2 size={15} />
                    </button>
                    <a href={f.download_url} download={f.file_name} className="btn btn-ghost btn-icon" title="Download" rel="noopener">
                      <Download size={15} />
                    </a>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {data?.resource_type === 'snippet' && data.snippet && (
        <div className="panel" style={{ maxWidth: 760, margin: '1rem auto', width: '100%' }}>
          <div className="panel-header">
            <h1 className="panel-title">
              <StickyNote size={16} color="var(--accent)" />
              <span>{data.snippet.title}</span>
            </h1>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={copying}
              onClick={() => handleCopyTextAction(data.snippet.content, 'Copied successfully!')}
            >
              <Copy size={14} />
              <span>Copy text</span>
            </button>
          </div>
          <pre style={{ margin: 0, padding: '1rem', fontFamily: 'var(--font-mono)', fontSize: '0.9rem', whiteSpace: 'pre-wrap' }}>
            {data.snippet.content}
          </pre>
        </div>
      )}

      <Suspense fallback={null}>
        {previewFile && <DrivePreviewModal file={previewFile} onClose={() => setPreviewFile(null)} />}
      </Suspense>
    </main>
  );
}
