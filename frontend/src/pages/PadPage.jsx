import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertCircle,
  Check,
  Copy,
  FileText,
  KeyRound,
  Link2,
  Lock,
  LockOpen,
  Paperclip,
  QrCode,
  RefreshCw,
} from 'lucide-react';
import { api, ApiError, setPadToken } from '../utils/api.js';
import { copyText } from '../utils/clipboard.js';
import { prepareFileForUpload, prepareFolderForUpload } from '../utils/compression.js';
import { formatBytes, isValidPadSlug, MAX_PAD_BYTES } from '../utils/format.js';
import { usePadSync } from '../hooks/usePadSync.js';
import { CountdownBadge } from '../components/CountdownBadge.jsx';
import { ConflictBanner } from '../components/ConflictBanner.jsx';
import { FileDropzone } from '../components/FileDropzone.jsx';
import { FileList } from '../components/FileList.jsx';
import { PasswordModal } from '../components/PasswordModal.jsx';
import { ToastContainer } from '../components/Toast.jsx';

const QrModal = lazy(() => import('../components/QrModal.jsx'));
const ImageLightbox = lazy(() => import('../components/ImageLightbox.jsx'));

const PAGE_SIZE = 12;

export default function PadPage({ online }) {
  const { slug: rawSlug = '' } = useParams();
  const slug = rawSlug.trim();
  const slugValid = isValidPadSlug(slug);

  const [toasts, setToasts] = useState([]);
  const [copiedText, setCopiedText] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [showQr, setShowQr] = useState(false);
  const [showPwModal, setShowPwModal] = useState(false);
  const [previewFile, setPreviewFile] = useState(null);

  const [unlockPw, setUnlockPw] = useState('');
  const [unlockError, setUnlockError] = useState('');
  const [unlocking, setUnlocking] = useState(false);

  // Files state
  const [files, setFiles] = useState([]);
  const [filesTotal, setFilesTotal] = useState(0);
  const [filesHasMore, setFilesHasMore] = useState(false);
  const [usedBytes, setUsedBytes] = useState(0);
  const [filesLoading, setFilesLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [deletingId, setDeletingId] = useState(null);
  const [uploads, setUploads] = useState([]);
  const filesLoadedCountRef = useRef(PAGE_SIZE);
  const textareaRef = useRef(null);

  const pushToast = useCallback((message, type = 'success') => {
    const id = `${Date.now()}-${Math.random()}`;
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3400);
  }, []);

  useEffect(() => {
    filesLoadedCountRef.current = PAGE_SIZE;
    setFiles([]);
    setFilesTotal(0);
    setFilesHasMore(false);
    setUsedBytes(0);
    setUnlockPw('');
    setUnlockError('');
    setPreviewFile(null);
    return () => {
      // Clear unlock token on leaving/switching pad so reopening always asks for password
      setPadToken(slug, '');
    };
  }, [slug]);

  const fetchFiles = useCallback(
    async ({ reset = true } = {}) => {
      if (!slugValid) return;
      if (reset) {
        setFilesLoading(true);
      } else {
        setLoadingMore(true);
      }
      try {
        const offset = reset ? 0 : files.length;
        const limit = reset ? Math.max(PAGE_SIZE, filesLoadedCountRef.current) : PAGE_SIZE;
        const data = await api.listFiles(slug, { limit, offset });
        setFiles((prev) => (reset ? data.items : [...prev, ...data.items]));
        setFilesTotal(data.total);
        setFilesHasMore(data.has_more);
        setUsedBytes(data.used_bytes);
        filesLoadedCountRef.current = Math.max(
          PAGE_SIZE,
          reset ? data.items.length : offset + data.items.length
        );
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setFiles([]);
        }
      } finally {
        setFilesLoading(false);
        setLoadingMore(false);
      }
    },
    [slug, slugValid, files.length]
  );

  const handleRemoteFilesChanged = useCallback(() => {
    fetchFiles({ reset: true });
  }, [fetchFiles]);

  const {
    pad,
    setPad,
    content,
    version,
    loading,
    error,
    expired,
    saveStatus,
    conflict,
    wsConnected,
    loadPad,
    handleTextChange,
    flushSave,
    resolveUseRemote,
    resolveKeepMine,
    resolveMergeBoth,
  } = usePadSync(slugValid ? slug : '', online, handleRemoteFilesChanged);

  // Fetch files whenever pad becomes unlocked (skip network call when pad reports 0 files)
  useEffect(() => {
    if (pad?.unlocked && slugValid) {
      if (pad.file_count === 0) {
        setFiles([]);
        setFilesTotal(0);
        setFilesHasMore(false);
        setUsedBytes(0);
      } else {
        fetchFiles({ reset: true });
      }
    } else {
      setFiles([]);
      setFilesTotal(0);
      setFilesHasMore(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pad?.unlocked, slug]);

  // Periodically refresh short-lived signed URLs while tab is visible and files exist
  useEffect(() => {
    if (!pad?.unlocked || !online || expired || filesTotal === 0) return undefined;
    const id = setInterval(() => {
      if (document.visibilityState === 'visible') {
        fetchFiles({ reset: true });
      }
    }, 50000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pad?.unlocked, online, expired, slug, filesTotal]);

  const handleUploadItems = useCallback(
    async ({ looseFiles = [], folders = [] }) => {
      if (!pad?.unlocked || !online) {
        pushToast('You must be online and unlocked to upload files.', 'error');
        return;
      }

      let projectedUsed = usedBytes;
      const maxPad = pad.max_pad_bytes || MAX_PAD_BYTES;

      const jobs = [
        ...looseFiles.map((file) => ({
          label: file.name,
          rawSize: file.size,
          prepare: () => prepareFileForUpload(file),
        })),
        ...folders.map((folder) => ({
          label: `${folder.name}.zip`,
          rawSize: folder.entries.reduce((acc, e) => acc + e.file.size, 0),
          prepare: () => prepareFolderForUpload(folder.name, folder.entries),
        })),
      ];

      const processJob = async (job) => {
        const taskId = `${Date.now()}-${Math.random()}`;
        setUploads((prev) => [
          ...prev,
          {
            id: taskId,
            filename: job.label,
            stage: 'compressing',
            progress: 10,
            beforeSize: job.rawSize,
            afterSize: null,
            summary: '',
          },
        ]);

        try {
          const prepared = await job.prepare();
          if (projectedUsed + prepared.storedSize > maxPad) {
            throw new Error(`Uploading "${job.label}" would exceed the 50 MB pad limit.`);
          }
          projectedUsed += prepared.storedSize;

          setUploads((prev) =>
            prev.map((u) =>
              u.id === taskId
                ? {
                    ...u,
                    filename: prepared.originalFilename,
                    stage: 'uploading',
                    progress: 15,
                    beforeSize: prepared.preOptimizeSize ?? prepared.originalSize,
                    afterSize: prepared.storedSize,
                    summary: prepared.summary,
                  }
                : u
            )
          );

          const created = await api.uploadFileWithProgress(slug, prepared, (pct) => {
            setUploads((prev) =>
              prev.map((u) => (u.id === taskId ? { ...u, progress: Math.max(15, pct) } : u))
            );
          });

          const before = prepared.preOptimizeSize ?? prepared.originalSize;
          const savedLabel =
            prepared.storedSize < before
              ? ` (${formatBytes(before)} → ${formatBytes(prepared.storedSize)})`
              : '';
          pushToast(`Uploaded ${prepared.originalFilename}${savedLabel}`);
          if (created?.id) {
            setFiles((prev) => [created, ...prev.filter((f) => f.id !== created.id)]);
            setFilesTotal((prev) => prev + 1);
            setUsedBytes((prev) => prev + (created.stored_size ?? prepared.storedSize));
            filesLoadedCountRef.current = Math.max(PAGE_SIZE, filesLoadedCountRef.current + 1);
          } else {
            await fetchFiles({ reset: true });
          }
        } catch (err) {
          pushToast(err.message || `Failed to upload ${job.label}`, 'error');
        } finally {
          setTimeout(() => {
            setUploads((prev) => prev.filter((u) => u.id !== taskId));
          }, 1800);
        }
      };

      const concurrency = Math.min(3, jobs.length);
      let cursor = 0;
      await Promise.all(
        Array.from({ length: concurrency }, async () => {
          while (cursor < jobs.length) {
            const idx = cursor++;
            await processJob(jobs[idx]);
          }
        })
      );
    },
    [pad, online, usedBytes, slug, pushToast, fetchFiles]
  );

  // Global paste listener so pasting screenshots/files anywhere on the pad works effortlessly
  useEffect(() => {
    if (!pad?.unlocked) return undefined;
    const onPaste = (e) => {
      const items = e.clipboardData?.files;
      if (items && items.length > 0) {
        e.preventDefault();
        handleUploadItems({ looseFiles: Array.from(items), folders: [] });
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [pad?.unlocked, handleUploadItems]);

  const handleUnlock = async (e) => {
    e.preventDefault();
    setUnlockError('');
    setUnlocking(true);
    try {
      const res = await api.unlockPad(slug, unlockPw);
      if (res.access_token) setPadToken(slug, res.access_token);
      setUnlockPw('');
      await loadPad();
    } catch (err) {
      setUnlockError(err.message || 'Incorrect password.');
    } finally {
      setUnlocking(false);
    }
  };

  const handleSetPassword = async (password, currentPassword) => {
    const res = await api.setPadPassword(slug, {
      password,
      current_password: currentPassword,
    });
    if (res.access_token) setPadToken(slug, res.access_token);
    setPad((prev) => (prev ? { ...prev, protected: true, unlocked: true } : prev));
    pushToast(currentPassword ? 'Password updated.' : 'Pad protected with Argon2 password.');
  };

  const handleRemovePassword = async (currentPassword) => {
    await api.removePadPassword(slug, currentPassword);
    setPadToken(slug, '');
    setPad((prev) => (prev ? { ...prev, protected: false, unlocked: true } : prev));
    pushToast('Password protection removed.');
  };

  const handleLockNow = () => {
    setPadToken(slug, '');
    setFiles([]);
    setPad((prev) => (prev ? { ...prev, unlocked: false, content: null, version: null } : prev));
    pushToast('Pad locked. Password required to re-open.');
  };

  const handleDeleteFile = async (item) => {
    setDeletingId(item.id);
    try {
      await api.deleteFile(slug, item.id);
      pushToast(`Deleted ${item.original_filename}`);
      setFiles((prev) => prev.filter((f) => f.id !== item.id));
      setFilesTotal((prev) => Math.max(0, prev - 1));
      setUsedBytes((prev) => Math.max(0, prev - (item.stored_size || 0)));
    } catch (err) {
      pushToast(err.message || 'Could not delete file.', 'error');
    } finally {
      setDeletingId(null);
    }
  };

  const handleCopyText = async () => {
    const res = await copyText(content);
    if (res.ok) {
      setCopiedText(true);
      pushToast('Copied successfully!');
      setTimeout(() => setCopiedText(false), 1800);
    } else {
      pushToast(res.error || 'Copy failed. Please try again.', 'error');
    }
  };

  const handleCopySelectedText = async () => {
    const el = textareaRef.current;
    const selected = el
      ? content.slice(el.selectionStart || 0, el.selectionEnd || 0)
      : '';
    if (!selected) {
      pushToast('Select text in the editor first.', 'error');
      return;
    }
    const res = await copyText(selected);
    if (res.ok) {
      pushToast('Copied successfully!');
    } else {
      pushToast(res.error || 'Copy failed. Please try again.', 'error');
    }
  };

  const padUrl = useMemo(() => `${window.location.origin}/${slug}`, [slug]);

  const handleCopyLink = async () => {
    const res = await copyText(padUrl);
    if (res.ok) {
      setCopiedLink(true);
      pushToast('Copied successfully!');
      setTimeout(() => setCopiedLink(false), 1800);
    } else {
      pushToast(res.error || 'Copy failed. Please try again.', 'error');
    }
  };

  const lineCount = useMemo(() => (content ? content.split('\n').length : 0), [content]);

  if (!slugValid) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <AlertCircle size={32} color="var(--danger)" />
          <h1 style={{ fontSize: '1.25rem', margin: '0.75rem 0 0.4rem' }}>Invalid pad name</h1>
          <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>
            Pad names must be 1–64 characters using only letters, numbers, hyphens, or underscores.
          </p>
          <Link to="/" className="btn btn-primary">
            Go back home
          </Link>
        </div>
      </main>
    );
  }

  if (loading) {
    return (
      <main className="pad-page">
        <div className="panel loading-state" role="status">
          Opening <strong>/{slug}</strong>...
        </div>
      </main>
    );
  }

  if (expired || (pad?.expires_at && new Date(pad.expires_at).getTime() <= Date.now())) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <AlertCircle size={32} color="var(--warning)" />
          <h1 style={{ fontSize: '1.25rem', margin: '0.75rem 0 0.4rem' }}>Pad expired</h1>
          <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>
            <strong>/{slug}</strong> reached its 24-hour lifetime and its data has been purged.
          </p>
          <div style={{ display: 'flex', justifyContent: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary" onClick={loadPad}>
              <RefreshCw size={15} />
              Create fresh /{slug}
            </button>
            <Link to="/" className="btn">
              Home
            </Link>
          </div>
        </div>
      </main>
    );
  }

  if (error) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <AlertCircle size={32} color="var(--danger)" />
          <h1 style={{ fontSize: '1.25rem', margin: '0.75rem 0 0.4rem' }}>Could not open pad</h1>
          <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>{error}</p>
          <button type="button" className="btn btn-primary" onClick={loadPad}>
            <RefreshCw size={15} />
            Retry
          </button>
        </div>
      </main>
    );
  }

  if (pad?.protected && !pad?.unlocked) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <div style={{ display: 'inline-flex', padding: '0.7rem', borderRadius: '12px', background: 'var(--accent-soft)', color: 'var(--accent)' }}>
            <Lock size={24} />
          </div>
          <h1 style={{ fontSize: '1.25rem', margin: '0.8rem 0 0.3rem' }}>/{pad.slug} is locked</h1>
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginBottom: '0.85rem' }}>
            Enter the password to view notes and files.
          </p>
          <div style={{ marginBottom: '1.1rem' }}>
            <CountdownBadge expiresAt={pad.expires_at} />
          </div>

          <form onSubmit={handleUnlock} style={{ textAlign: 'left' }}>
            <div className="field">
              <label htmlFor="unlock-pw">Password</label>
              <input
                id="unlock-pw"
                type="password"
                className="input"
                value={unlockPw}
                onChange={(e) => setUnlockPw(e.target.value)}
                autoFocus
                required
                autoComplete="current-password"
              />
            </div>
            {unlockError && (
              <p style={{ color: 'var(--danger)', fontSize: '0.84rem', margin: '0 0 0.75rem' }} role="alert">
                {unlockError}
              </p>
            )}
            <button
              type="submit"
              className="btn btn-primary"
              style={{ width: '100%' }}
              disabled={unlocking}
            >
              <KeyRound size={15} />
              <span>{unlocking ? 'Unlocking...' : 'Unlock pad'}</span>
            </button>
          </form>
        </div>
      </main>
    );
  }

  const syncBadgeLabel =
    saveStatus === 'saving'
      ? 'Saving...'
      : saveStatus === 'dirty'
      ? 'Unsaved'
      : saveStatus === 'conflict'
      ? 'Conflict'
      : saveStatus === 'error'
      ? 'Save failed'
      : wsConnected
      ? 'Live'
      : 'Saved';

  const syncBadgeClass =
    saveStatus === 'conflict' || saveStatus === 'error'
      ? 'badge-danger'
      : saveStatus === 'dirty' || saveStatus === 'saving'
      ? 'badge-warning'
      : 'badge-success';

  return (
    <main className="pad-page">
      <section className="pad-toolbar" aria-label="Pad actions">
        <div className="pad-identity">
          <h1 className="pad-slug-title">
            <span style={{ color: 'var(--accent-hover)' }}>/</span>
            {pad.slug}
          </h1>
          <span className={`badge ${syncBadgeClass}`} role="status">
            {wsConnected && saveStatus === 'saved' && <span className="pulse-dot" aria-hidden="true" />}
            <span>{syncBadgeLabel}</span>
          </span>
          <CountdownBadge expiresAt={pad.expires_at} />
        </div>

        <div className="pad-toolbar-actions">
          <button type="button" className="btn btn-sm" onClick={handleCopyText}>
            {copiedText ? <Check size={14} /> : <Copy size={14} />}
            <span>Copy text</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={handleCopyLink}>
            {copiedLink ? <Check size={14} /> : <Link2 size={14} />}
            <span>Copy link</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setShowQr(true)}>
            <QrCode size={14} />
            <span>QR</span>
          </button>
          <button
            type="button"
            className={`btn btn-sm ${pad.protected ? 'btn-primary' : ''}`}
            onClick={() => setShowPwModal(true)}
          >
            {pad.protected ? <Lock size={14} /> : <LockOpen size={14} />}
            <span>{pad.protected ? 'Protected' : 'Password'}</span>
          </button>
          {pad.protected && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={handleLockNow}
              title="Lock pad immediately"
            >
              <Lock size={14} />
              <span>Lock</span>
            </button>
          )}
        </div>
      </section>

      <div className="warning-strip">
        <span>
          {pad.protected
            ? 'Password-protected with Argon2. Pad, text, password, and files auto-delete 24h after creation.'
            : `Anyone who knows /${pad.slug} can view or edit it. Add a password for privacy.`}
        </span>
        <span>Editing does not extend the 24-hour timer.</span>
      </div>

      {!online && (
        <div className="banner banner-danger" role="status">
          <span>
            You are offline. Your edits are kept in this tab and will auto-save once your connection
            returns.
          </span>
        </div>
      )}

      <ConflictBanner
        conflict={conflict}
        onUseRemote={resolveUseRemote}
        onKeepMine={resolveKeepMine}
        onMergeBoth={resolveMergeBoth}
      />

      <div className="pad-grid">
        <section className="panel panel-editor" aria-label="Text pad">
          <div className="panel-header">
            <h2 className="panel-title">
              <FileText size={15} />
              <span>Notes</span>
            </h2>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={handleCopySelectedText}
                title="Copy selected text"
              >
                <Copy size={13} />
                <span>Copy selected</span>
              </button>
              <span style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                Auto-saves &middot; v{version}
              </span>
            </div>
          </div>

          <textarea
            ref={textareaRef}
            className="pad-textarea"
            value={content}
            onChange={(e) => handleTextChange(e.target.value)}
            onBlur={() => {
              if (saveStatus === 'dirty') flushSave();
            }}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                e.preventDefault();
                flushSave();
              }
            }}
            placeholder="Start typing or paste notes here..."
            aria-label="Pad text editor"
            spellCheck
          />

          <div className="panel-footer">
            <span>
              {content.length.toLocaleString()} chars &middot; {lineCount}{' '}
              {lineCount === 1 ? 'line' : 'lines'}
            </span>
            <span>Ctrl+S to force sync &middot; Paste images anywhere</span>
          </div>
        </section>

        <section className="panel" aria-label="Images and files">
          <div className="panel-header">
            <h2 className="panel-title">
              <Paperclip size={15} />
              <span>Images &amp; Files</span>
            </h2>
            <span style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
              Private bucket
            </span>
          </div>

          <FileDropzone
            disabled={!online}
            uploads={uploads}
            onUploadItems={handleUploadItems}
            onNotify={pushToast}
          />

          <FileList
            items={files}
            total={filesTotal}
            usedBytes={usedBytes}
            maxPadBytes={pad.max_pad_bytes || MAX_PAD_BYTES}
            hasMore={filesHasMore}
            loading={filesLoading}
            loadingMore={loadingMore}
            deletingId={deletingId}
            onLoadMore={() => fetchFiles({ reset: false })}
            onPreview={setPreviewFile}
            onDelete={handleDeleteFile}
            onNotify={pushToast}
          />
        </section>
      </div>

      <PasswordModal
        open={showPwModal}
        isProtected={pad.protected}
        onClose={() => setShowPwModal(false)}
        onSetPassword={handleSetPassword}
        onRemovePassword={handleRemovePassword}
      />

      <Suspense fallback={null}>
        {showQr && (
          <QrModal
            url={padUrl}
            slug={pad.slug}
            onClose={() => setShowQr(false)}
            onCopyLink={handleCopyLink}
          />
        )}
        {previewFile && (
          <ImageLightbox
            file={previewFile}
            onClose={() => setPreviewFile(null)}
            onNotify={pushToast}
          />
        )}
      </Suspense>

      <ToastContainer toasts={toasts} />
    </main>
  );
}
