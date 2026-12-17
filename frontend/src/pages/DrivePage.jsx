import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Activity,
  Archive,
  ChevronRight,
  Clock,
  Copy,
  Download,
  Edit3,
  Eye,
  FileText,
  FileUp,
  Folder,
  FolderPlus,
  FolderUp,
  HardDrive,
  Image as ImageIcon,
  LogOut,
  Move,
  Music,
  Plus,
  Search,
  Share2,
  StickyNote,
  Trash2,
  UploadCloud,
  Video,
  XCircle,
} from 'lucide-react';
import {
  authApi,
  DRIVE_ALLOWED_ACCEPT,
  DRIVE_MAX_FILE_BYTES,
  driveApi,
  getStoredSession,
} from '../utils/driveApi.js';
import { extractDroppedItems, readDirectoryHandleRecursive } from '../utils/compression.js';
import { formatBytes } from '../utils/format.js';
import { ToastContainer } from '../components/Toast.jsx';

const DrivePreviewModal = lazy(() => import('../components/DrivePreviewModal.jsx'));
const ShareDialog = lazy(() => import('../components/ShareDialog.jsx'));
const MoveCopyModal = lazy(() => import('../components/MoveCopyModal.jsx'));

const PAGE_SIZE = 24;

const NAV_TABS = [
  { id: 'all', label: 'All Files', icon: HardDrive },
  { id: 'recent', label: 'Recent Files', icon: Clock },
  { id: 'image', label: 'Images', icon: ImageIcon },
  { id: 'documents', label: 'Documents', icon: FileText },
  { id: 'video', label: 'Videos', icon: Video },
  { id: 'audio', label: 'Audio', icon: Music },
  { id: 'archive', label: 'Archives', icon: Archive },
  { id: 'folders', label: 'My Folders', icon: Folder },
  { id: 'snippets', label: 'Text Snippets', icon: StickyNote },
  { id: 'shares', label: 'Shared Links', icon: Share2 },
  { id: 'activity', label: 'Activity', icon: Activity },
];

export default function DrivePage() {
  const navigate = useNavigate();
  const [session, setSession] = useState(() => getStoredSession());
  const [activeTab, setActiveTab] = useState('all');
  const [currentFolderId, setCurrentFolderId] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sortOption, setSortOption] = useState('created_at:desc');

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(searchQuery), 280);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const [overview, setOverview] = useState(null);
  const [allFolders, setAllFolders] = useState([]);
  const [files, setFiles] = useState([]);
  const [filesTotal, setFilesTotal] = useState(0);
  const [filesHasMore, setFilesHasMore] = useState(false);
  const [snippets, setSnippets] = useState([]);
  const [shares, setShares] = useState([]);
  const [activities, setActivities] = useState([]);

  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [uploads, setUploads] = useState([]);
  const [toasts, setToasts] = useState([]);

  const [previewFile, setPreviewFile] = useState(null);
  const [shareTarget, setShareTarget] = useState(null);
  const [moveCopyState, setMoveCopyState] = useState(null);

  const [showNewFolder, setShowNewFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [renamingFolder, setRenamingFolder] = useState(null);
  const [renameValue, setRenameValue] = useState('');

  const [editingSnippet, setEditingSnippet] = useState(null);
  const [snippetTitle, setSnippetTitle] = useState('');
  const [snippetContent, setSnippetContent] = useState('');

  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);

  const pushToast = useCallback((message, type = 'success') => {
    const id = `${Date.now()}-${Math.random()}`;
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3600);
  }, []);

  useEffect(() => {
    const syncAuth = () => setSession(getStoredSession());
    window.addEventListener('snippa-auth-change', syncAuth);
    return () => window.removeEventListener('snippa-auth-change', syncAuth);
  }, []);

  const loadDashboard = useCallback(async () => {
    if (!session?.access_token) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const scope =
        activeTab === 'all' && !debouncedSearch.trim()
          ? 'folder'
          : 'all';
      const categoryFilter = ['image', 'documents', 'video', 'audio', 'archive'].includes(activeTab)
        ? activeTab
        : '';
      const [sortBy, sortDir] = sortOption.split(':');

      const [ov, flds, filesRes, snips, shs, acts] = await Promise.all([
        driveApi.overview(),
        driveApi.listFolders({ allFolders: true }),
        driveApi.listFiles({
          folderId: currentFolderId,
          scope,
          category: categoryFilter,
          search: debouncedSearch,
          sortBy,
          sortDir,
          limit: PAGE_SIZE,
          offset: 0,
        }),
        driveApi.listSnippets({ search: debouncedSearch }),
        driveApi.listShares(),
        driveApi.listActivity(30),
      ]);

      setOverview(ov);
      setAllFolders(flds);
      setFiles(filesRes.items);
      setFilesTotal(filesRes.total);
      setFilesHasMore(filesRes.has_more);
      setSnippets(snips);
      setShares(shs);
      setActivities(acts);
    } catch (err) {
      if (err?.status === 401) {
        authApi.logout();
        navigate('/auth', { replace: true });
      } else {
        pushToast(err.message || 'Failed to load SNIPPA Drive.', 'error');
      }
    } finally {
      setLoading(false);
    }
  }, [session?.access_token, activeTab, currentFolderId, debouncedSearch, sortOption, navigate, pushToast]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const handleLoadMoreFiles = async () => {
    setLoadingMore(true);
    try {
      const scope = activeTab === 'all' && !debouncedSearch.trim() ? 'folder' : 'all';
      const categoryFilter = ['image', 'documents', 'video', 'audio', 'archive'].includes(activeTab)
        ? activeTab
        : '';
      const [sortBy, sortDir] = sortOption.split(':');
      const res = await driveApi.listFiles({
        folderId: currentFolderId,
        scope,
        category: categoryFilter,
        search: debouncedSearch,
        sortBy,
        sortDir,
        limit: PAGE_SIZE,
        offset: files.length,
      });
      setFiles((prev) => [...prev, ...res.items]);
      setFilesTotal(res.total);
      setFilesHasMore(res.has_more);
    } catch (err) {
      pushToast(err.message || 'Could not load more files.', 'error');
    } finally {
      setLoadingMore(false);
    }
  };

  const folderMap = useMemo(() => new Map(allFolders.map((f) => [f.id, f])), [allFolders]);

  const breadcrumbs = useMemo(() => {
    const chain = [];
    let curr = currentFolderId ? folderMap.get(currentFolderId) : null;
    let guard = 0;
    while (curr && guard < 25) {
      chain.unshift(curr);
      curr = curr.parent_id ? folderMap.get(curr.parent_id) : null;
      guard += 1;
    }
    return chain;
  }, [currentFolderId, folderMap]);

  const childFolders = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (activeTab === 'folders') {
      return allFolders.filter((f) => !q || f.name.toLowerCase().includes(q));
    }
    return allFolders.filter(
      (f) =>
        (f.parent_id || null) === (currentFolderId || null) &&
        (!q || f.name.toLowerCase().includes(q))
    );
  }, [allFolders, currentFolderId, activeTab, searchQuery]);

  const uploadEntries = useCallback(
    async (items) => {
      if (!items.length) return;
      for (const entry of items) {
        const taskId = `${Date.now()}-${Math.random()}`;
        const label = entry.relativePath || entry.file.name;
        setUploads((prev) => [
          ...prev,
          { id: taskId, name: label, progress: 5, status: 'uploading' },
        ]);
        try {
          if (entry.file.size > DRIVE_MAX_FILE_BYTES) {
            throw new Error(`"${label}" exceeds the 50 MB per-file limit.`);
          }
          await driveApi.uploadFileWithProgress(
            entry.file,
            {
              folderId: currentFolderId,
              relativePath: entry.relativePath || null,
              onDuplicate: 'reject',
            },
            (pct) => {
              setUploads((prev) =>
                prev.map((u) => (u.id === taskId ? { ...u, progress: Math.max(5, pct) } : u))
              );
            }
          );
          setUploads((prev) =>
            prev.map((u) => (u.id === taskId ? { ...u, progress: 100, status: 'done' } : u))
          );
          pushToast(`Uploaded ${label}`);
        } catch (err) {
          pushToast(err.message || `Failed to upload ${label}`, 'error');
        } finally {
          setTimeout(() => {
            setUploads((prev) => prev.filter((u) => u.id !== taskId));
          }, 1600);
        }
      }
      await loadDashboard();
    },
    [currentFolderId, loadDashboard, pushToast]
  );

  const handleFileInput = async (inputEl) => {
    const list = inputEl?.files;
    if (!list || list.length === 0) return;
    const entries = Array.from(list).map((file) => ({ file, relativePath: null }));
    try {
      await uploadEntries(entries);
    } finally {
      if (inputEl) inputEl.value = '';
    }
  };

  const handleFolderInput = async (inputEl) => {
    const list = inputEl?.files;
    if (!list || list.length === 0) {
      pushToast('Selected folder is empty.', 'error');
      if (inputEl) inputEl.value = '';
      return;
    }
    const entries = Array.from(list).map((file) => ({
      file,
      relativePath: (file.webkitRelativePath || file.name).replace(/\\/g, '/'),
    }));
    try {
      await uploadEntries(entries);
    } finally {
      if (inputEl) inputEl.value = '';
    }
  };

  const handleAddFolderUpload = async () => {
    if (typeof window.showDirectoryPicker === 'function') {
      try {
        const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
        const collected = await readDirectoryHandleRecursive(dirHandle, dirHandle.name);
        if (!collected.length) {
          pushToast(`Folder "${dirHandle.name}" is empty.`, 'error');
          return;
        }
        await uploadEntries(collected.map((c) => ({ file: c.file, relativePath: c.path })));
        return;
      } catch (err) {
        if (err?.name === 'AbortError') return;
      }
    }
    folderInputRef.current?.click();
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    setDragging(false);
    const extracted = await extractDroppedItems(e.dataTransfer);
    const entries = [
      ...extracted.looseFiles.map((file) => ({ file, relativePath: null })),
      ...extracted.folders.flatMap((fld) =>
        fld.entries.map((item) => ({ file: item.file, relativePath: item.path }))
      ),
    ];
    if (!entries.length) {
      pushToast('No readable files or folders found in drop.', 'error');
      return;
    }
    await uploadEntries(entries);
  };

  const handleCreateFolder = async (e) => {
    e.preventDefault();
    if (!newFolderName.trim()) return;
    try {
      await driveApi.createFolder(newFolderName.trim(), currentFolderId);
      setNewFolderName('');
      setShowNewFolder(false);
      pushToast('Folder created.');
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not create folder.', 'error');
    }
  };

  const handleRenameFolder = async (e) => {
    e.preventDefault();
    if (!renamingFolder || !renameValue.trim()) return;
    try {
      await driveApi.renameFolder(renamingFolder.id, renameValue.trim());
      setRenamingFolder(null);
      setRenameValue('');
      pushToast('Folder renamed.');
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not rename folder.', 'error');
    }
  };

  const handleDeleteFolder = async (folder) => {
    try {
      await driveApi.deleteFolder(folder.id);
      if (currentFolderId === folder.id) setCurrentFolderId(folder.parent_id || null);
      pushToast(`Deleted folder "${folder.name}".`);
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not delete folder.', 'error');
    }
  };

  const handleMoveOrCopy = async (mode, file, targetFolderId) => {
    try {
      if (mode === 'move') {
        await driveApi.moveFile(file.id, targetFolderId);
        pushToast(`Moved "${file.file_name}".`);
      } else {
        await driveApi.copyFile(file.id, targetFolderId);
        pushToast(`Copied "${file.file_name}".`);
      }
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || `Could not ${mode} file.`, 'error');
      throw err;
    }
  };

  const handleDeleteFile = async (file) => {
    try {
      await driveApi.deleteFile(file.id);
      pushToast(`Deleted "${file.file_name}".`);
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not delete file.', 'error');
    }
  };

  const handleSaveSnippet = async (e) => {
    e.preventDefault();
    if (!snippetTitle.trim()) return;
    try {
      if (editingSnippet?.id) {
        await driveApi.updateSnippet(editingSnippet.id, {
          title: snippetTitle.trim(),
          content: snippetContent,
        });
        pushToast('Snippet updated.');
      } else {
        await driveApi.createSnippet(snippetTitle.trim(), snippetContent, currentFolderId);
        pushToast('Snippet saved.');
      }
      setEditingSnippet(null);
      setSnippetTitle('');
      setSnippetContent('');
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not save snippet.', 'error');
    }
  };

  const handleDeleteSnippet = async (sn) => {
    try {
      await driveApi.deleteSnippet(sn.id);
      pushToast(`Deleted "${sn.title}".`);
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not delete snippet.', 'error');
    }
  };

  const handleRevokeShare = async (share) => {
    try {
      await driveApi.revokeShare(share.id);
      pushToast('Share link revoked.');
      await loadDashboard();
    } catch (err) {
      pushToast(err.message || 'Could not revoke link.', 'error');
    }
  };

  if (!session?.access_token) {
    return (
      <main className="pad-page">
        <div className="locked-card">
          <HardDrive size={30} color="var(--accent)" />
          <h1 style={{ fontSize: '1.25rem', margin: '0.75rem 0 0.4rem' }}>SNIPPA Drive</h1>
          <p style={{ color: 'var(--text-secondary)', marginBottom: '1.25rem' }}>
            Sign in with your Supabase account to manage private files, folders, snippets, and secure expiring shares.
          </p>
          <Link to="/auth" className="btn btn-primary">
            Sign in / Create account
          </Link>
        </div>
      </main>
    );
  }

  const displayedFiles = activeTab === 'recent' ? overview?.recent_files || [] : files;
  const showFoldersBlock = (activeTab === 'all' || activeTab === 'folders') && childFolders.length > 0;
  const showFilesBlock = ['all', 'image', 'documents', 'video', 'audio', 'archive', 'recent'].includes(activeTab);

  return (
    <main className="pad-page">
      <section className="pad-toolbar">
        <div className="pad-identity">
          <HardDrive size={18} color="var(--accent)" />
          <h1 className="pad-slug-title" style={{ fontFamily: 'var(--font-sans)' }}>
            SNIPPA Drive
          </h1>
          <span className="badge">{session.user?.email}</span>
          {overview && (
            <span className="badge badge-accent">
              {formatBytes(overview.storage_used_bytes)} used &middot; {overview.total_files} files
            </span>
          )}
        </div>

        <div className="pad-toolbar-actions">
          <button type="button" className="btn btn-sm btn-primary" onClick={() => fileInputRef.current?.click()}>
            <FileUp size={14} />
            <span>Upload files</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={handleAddFolderUpload}>
            <FolderUp size={14} />
            <span>Upload folder</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setShowNewFolder(true)}>
            <FolderPlus size={14} />
            <span>New folder</span>
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setEditingSnippet({});
              setSnippetTitle('');
              setSnippetContent('');
            }}
          >
            <Plus size={14} />
            <span>New snippet</span>
          </button>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => {
              authApi.logout();
              navigate('/auth', { replace: true });
            }}
            title="Sign out"
          >
            <LogOut size={14} />
            <span>Sign out</span>
          </button>
        </div>
      </section>

      <input
        ref={fileInputRef}
        type="file"
        accept={DRIVE_ALLOWED_ACCEPT}
        multiple
        hidden
        onChange={(e) => handleFileInput(e.target)}
      />
      <input
        ref={folderInputRef}
        type="file"
        webkitdirectory=""
        multiple
        hidden
        onChange={(e) => handleFolderInput(e.target)}
      />

      <div className="drive-layout">
        <aside className="panel drive-sidebar" aria-label="Drive sections">
          <div style={{ padding: '0.65rem', display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
            {NAV_TABS.map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  className={`btn btn-ghost ${active ? 'is-active-nav' : ''}`}
                  style={{
                    justifyContent: 'flex-start',
                    width: '100%',
                    background: active ? 'var(--accent-soft)' : undefined,
                    color: active ? 'var(--accent)' : undefined,
                  }}
                  onClick={() => setActiveTab(tab.id)}
                >
                  <Icon size={15} />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>
        </aside>

        <section className="drive-main">
          <div className="panel" style={{ padding: '0.75rem 0.9rem', gap: '0.65rem' }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.6rem', alignItems: 'center', justifyContent: 'space-between' }}>
              <div className="breadcrumbs" aria-label="Folder breadcrumbs">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setActiveTab('all');
                    setCurrentFolderId(null);
                  }}
                >
                  Drive Root
                </button>
                {breadcrumbs.map((b) => (
                  <span key={b.id} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.2rem' }}>
                    <ChevronRight size={14} color="var(--text-muted)" />
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        setActiveTab('all');
                        setCurrentFolderId(b.id);
                      }}
                    >
                      {b.name}
                    </button>
                  </span>
                ))}
              </div>

              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
                <div className="slug-input-wrap" style={{ minHeight: 38, minWidth: 200, flex: '0 1 240px' }}>
                  <Search size={14} color="var(--text-muted)" style={{ marginRight: '0.45rem' }} />
                  <input
                    type="search"
                    className="slug-input"
                    style={{ fontFamily: 'var(--font-sans)', fontSize: '0.88rem', padding: '0.35rem 0' }}
                    placeholder="Search files & snippets..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                </div>
                <select
                  aria-label="Sort files"
                  className="input"
                  style={{ width: 'auto', minHeight: 38, padding: '0.35rem 0.65rem', fontSize: '0.85rem' }}
                  value={sortOption}
                  onChange={(e) => setSortOption(e.target.value)}
                >
                  <option value="created_at:desc">Newest first</option>
                  <option value="created_at:asc">Oldest first</option>
                  <option value="file_name:asc">Name A–Z</option>
                  <option value="file_name:desc">Name Z–A</option>
                  <option value="file_size:desc">Largest first</option>
                  <option value="file_size:asc">Smallest first</option>
                </select>
              </div>
            </div>

            {showFilesBlock && (
              <div
                className={`dropzone ${dragging ? 'is-dragging' : ''}`}
                style={{ margin: 0, padding: '0.9rem' }}
                onClick={() => fileInputRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
              >
                <UploadCloud size={20} color="var(--accent)" />
                <p className="dropzone-title" style={{ margin: '0.25rem 0 0.1rem' }}>
                  Drag &amp; drop files or entire folders here (max 50 MB per file)
                </p>
                <p className="dropzone-sub">
                  Stored privately in Supabase Storage with PostgreSQL folder hierarchy
                </p>
              </div>
            )}

            {uploads.length > 0 && (
              <div className="upload-queue" style={{ padding: 0 }}>
                {uploads.map((u) => (
                  <div key={u.id} className="upload-task">
                    <div className="upload-task-top">
                      <span>{u.name}</span>
                      <span>{u.progress}%</span>
                    </div>
                    <div className="progress-track">
                      <div className="progress-fill" style={{ width: `${u.progress}%` }} />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {loading ? (
            <div className="panel loading-state">Loading your SNIPPA Drive...</div>
          ) : (
            <>
              {showFoldersBlock && (
                <div className="panel">
                  <div className="panel-header">
                    <h2 className="panel-title">
                      <Folder size={15} />
                      <span>Folders ({childFolders.length})</span>
                    </h2>
                  </div>
                  <div className="file-list" style={{ paddingTop: '0.75rem' }}>
                    {childFolders.map((fld) => (
                      <div key={fld.id} className="file-card">
                        <button
                          type="button"
                          className="file-thumb-btn"
                          onClick={() => {
                            setActiveTab('all');
                            setCurrentFolderId(fld.id);
                          }}
                          title="Open folder"
                        >
                          <Folder size={20} color="var(--accent)" />
                        </button>
                        <div
                          className="file-meta"
                          style={{ cursor: 'pointer' }}
                          onClick={() => {
                            setActiveTab('all');
                            setCurrentFolderId(fld.id);
                          }}
                        >
                          <div className="file-name">{fld.name}</div>
                          <div className="file-sub">Folder</div>
                        </div>
                        <div className="file-actions">
                          <button
                            type="button"
                            className="btn btn-ghost btn-icon"
                            title="Download folder as ZIP"
                            onClick={() => driveApi.downloadFolderZip(fld.id, fld.name)}
                          >
                            <Download size={15} />
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-icon"
                            title="Share folder"
                            onClick={() => setShareTarget({ type: 'folder', id: fld.id, name: fld.name })}
                          >
                            <Share2 size={15} />
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-icon"
                            title="Rename folder"
                            onClick={() => {
                              setRenamingFolder(fld);
                              setRenameValue(fld.name);
                            }}
                          >
                            <Edit3 size={15} />
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-icon btn-danger"
                            title="Delete folder"
                            onClick={() => handleDeleteFolder(fld)}
                          >
                            <Trash2 size={15} />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {showFilesBlock && (
                <div className="panel">
                  <div className="panel-header">
                    <h2 className="panel-title">
                      <FileText size={15} />
                      <span>
                        {activeTab === 'recent' ? 'Recent Uploads' : `Files (${activeTab === 'all' ? filesTotal : displayedFiles.length})`}
                      </span>
                    </h2>
                  </div>

                  {displayedFiles.length === 0 ? (
                    <div className="empty-state">
                      No files in this view yet. Upload files or folders above.
                    </div>
                  ) : (
                    <div className="file-list" style={{ paddingTop: '0.75rem' }}>
                      {displayedFiles.map((f) => (
                        <div key={f.id} className="file-card">
                          {f.category === 'image' && f.preview_url ? (
                            <button type="button" className="file-thumb-btn" onClick={() => setPreviewFile(f)}>
                              <img src={f.preview_url} alt={f.file_name} className="file-thumb-img" loading="lazy" />
                            </button>
                          ) : (
                            <button type="button" className="file-thumb-btn" onClick={() => setPreviewFile(f)}>
                              <FileText size={19} color="var(--text-muted)" />
                            </button>
                          )}

                          <div className="file-meta">
                            <div className="file-name" title={f.file_name}>
                              {f.file_name}
                            </div>
                            <div className="file-sub">
                              <span>{formatBytes(f.file_size)}</span>
                              <span>&middot; {f.category}</span>
                              <span>&middot; {new Date(f.created_at).toLocaleDateString()}</span>
                            </div>
                          </div>

                          <div className="file-actions">
                            <button type="button" className="btn btn-ghost btn-icon" title="Preview" onClick={() => setPreviewFile(f)}>
                              <Eye size={15} />
                            </button>
                            {f.download_url && (
                              <a href={f.download_url} download={f.file_name} className="btn btn-ghost btn-icon" title="Download" rel="noopener">
                                <Download size={15} />
                              </a>
                            )}
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              title="Move to folder"
                              onClick={() => setMoveCopyState({ mode: 'move', file: f })}
                            >
                              <Move size={15} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              title="Copy to folder"
                              onClick={() => setMoveCopyState({ mode: 'copy', file: f })}
                            >
                              <Copy size={15} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              title="Share file"
                              onClick={() => setShareTarget({ type: 'file', id: f.id, name: f.file_name })}
                            >
                              <Share2 size={15} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon btn-danger"
                              title="Delete file"
                              onClick={() => handleDeleteFile(f)}
                            >
                              <Trash2 size={15} />
                            </button>
                          </div>
                        </div>
                      ))}

                      {activeTab !== 'recent' && filesHasMore && (
                        <button type="button" className="btn" onClick={handleLoadMoreFiles} disabled={loadingMore}>
                          {loadingMore ? 'Loading...' : `Load more (${filesTotal - files.length} remaining)`}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )}

              {activeTab === 'snippets' && (
                <div className="panel">
                  <div className="panel-header">
                    <h2 className="panel-title">
                      <StickyNote size={15} />
                      <span>Text Snippets ({snippets.length})</span>
                    </h2>
                  </div>
                  {snippets.length === 0 ? (
                    <div className="empty-state">No saved text snippets yet.</div>
                  ) : (
                    <div className="file-list" style={{ paddingTop: '0.75rem' }}>
                      {snippets.map((sn) => (
                        <div key={sn.id} className="file-card" style={{ alignItems: 'start' }}>
                          <div className="file-thumb-btn" style={{ cursor: 'default' }}>
                            <StickyNote size={18} color="var(--accent)" />
                          </div>
                          <div className="file-meta">
                            <div className="file-name">{sn.title}</div>
                            <pre style={{ margin: '0.35rem 0 0', fontSize: '0.8rem', color: 'var(--text-secondary)', whiteSpace: 'pre-wrap', maxHeight: 120, overflow: 'auto', fontFamily: 'var(--font-mono)' }}>
                              {sn.content}
                            </pre>
                          </div>
                          <div className="file-actions">
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              title="Copy text"
                              onClick={async () => {
                                await navigator.clipboard.writeText(sn.content);
                                pushToast('Snippet text copied.');
                              }}
                            >
                              <Copy size={15} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              title="Share snippet"
                              onClick={() => setShareTarget({ type: 'snippet', id: sn.id, name: sn.title })}
                            >
                              <Share2 size={15} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              title="Edit snippet"
                              onClick={() => {
                                setEditingSnippet(sn);
                                setSnippetTitle(sn.title);
                                setSnippetContent(sn.content);
                              }}
                            >
                              <Edit3 size={15} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon btn-danger"
                              title="Delete snippet"
                              onClick={() => handleDeleteSnippet(sn)}
                            >
                              <Trash2 size={15} />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {activeTab === 'shares' && (
                <div className="panel">
                  <div className="panel-header">
                    <h2 className="panel-title">
                      <Share2 size={15} />
                      <span>Shared Links ({shares.length})</span>
                    </h2>
                  </div>
                  {shares.length === 0 ? (
                    <div className="empty-state">No share links created yet.</div>
                  ) : (
                    <div className="file-list" style={{ paddingTop: '0.75rem' }}>
                      {shares.map((sh) => {
                        const url = `${window.location.origin}/s/${sh.token}`;
                        const revoked = Boolean(sh.revoked_at);
                        return (
                          <div key={sh.id} className="file-card">
                            <div className="file-thumb-btn" style={{ cursor: 'default' }}>
                              <Share2 size={18} color={revoked ? 'var(--text-muted)' : 'var(--accent)'} />
                            </div>
                            <div className="file-meta">
                              <div className="file-name">
                                {sh.resource_name || sh.resource_type} ({sh.resource_type})
                              </div>
                              <div className="file-sub">
                                <span>{revoked ? 'Revoked' : sh.expires_at ? `Expires ${new Date(sh.expires_at).toLocaleString()}` : 'No expiry'}</span>
                                <span>&middot; {sh.protected ? 'Password protected' : 'Link access'}</span>
                                <span>&middot; {sh.access_count} views</span>
                              </div>
                            </div>
                            <div className="file-actions">
                              {!revoked && (
                                <>
                                  <button
                                    type="button"
                                    className="btn btn-ghost btn-icon"
                                    title="Copy share link"
                                    onClick={async () => {
                                      await navigator.clipboard.writeText(url);
                                      pushToast('Share link copied.');
                                    }}
                                  >
                                    <Copy size={15} />
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-ghost btn-icon btn-danger"
                                    title="Revoke share link"
                                    onClick={() => handleRevokeShare(sh)}
                                  >
                                    <XCircle size={15} />
                                  </button>
                                </>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {activeTab === 'activity' && (
                <div className="panel">
                  <div className="panel-header">
                    <h2 className="panel-title">
                      <Activity size={15} />
                      <span>Recent Activity</span>
                    </h2>
                  </div>
                  {activities.length === 0 ? (
                    <div className="empty-state">No activity recorded yet.</div>
                  ) : (
                    <div className="file-list" style={{ paddingTop: '0.75rem' }}>
                      {activities.map((a) => (
                        <div key={a.id} className="file-card" style={{ gridTemplateColumns: 'minmax(0, 1fr) auto' }}>
                          <div className="file-meta">
                            <div className="file-name">
                              {a.action.replace('_', ' ')}: {a.resource_name}
                            </div>
                            <div className="file-sub">
                              <span>{a.resource_type}</span>
                            </div>
                          </div>
                          <span style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                            {new Date(a.created_at).toLocaleString()}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      </div>

      {showNewFolder && (
        <div className="modal-backdrop" onClick={() => setShowNewFolder(false)} role="dialog" aria-modal="true">
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2 className="modal-title">Create Folder</h2>
            </div>
            <form onSubmit={handleCreateFolder}>
              <div className="field">
                <label htmlFor="new-folder-name">Folder name</label>
                <input
                  id="new-folder-name"
                  type="text"
                  className="input"
                  value={newFolderName}
                  onChange={(e) => setNewFolderName(e.target.value)}
                  autoFocus
                  required
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
                <button type="button" className="btn" onClick={() => setShowNewFolder(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {renamingFolder && (
        <div className="modal-backdrop" onClick={() => setRenamingFolder(null)} role="dialog" aria-modal="true">
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2 className="modal-title">Rename Folder</h2>
            </div>
            <form onSubmit={handleRenameFolder}>
              <div className="field">
                <label htmlFor="rename-folder-name">New name</label>
                <input
                  id="rename-folder-name"
                  type="text"
                  className="input"
                  value={renameValue}
                  onChange={(e) => setRenameValue(e.target.value)}
                  autoFocus
                  required
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
                <button type="button" className="btn" onClick={() => setRenamingFolder(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Save
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {editingSnippet && (
        <div className="modal-backdrop" onClick={() => setEditingSnippet(null)} role="dialog" aria-modal="true">
          <div className="modal-card" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2 className="modal-title">{editingSnippet.id ? 'Edit Text Snippet' : 'New Text Snippet'}</h2>
            </div>
            <form onSubmit={handleSaveSnippet}>
              <div className="field">
                <label htmlFor="snip-title">Title</label>
                <input
                  id="snip-title"
                  type="text"
                  className="input"
                  value={snippetTitle}
                  onChange={(e) => setSnippetTitle(e.target.value)}
                  autoFocus
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="snip-content">Content</label>
                <textarea
                  id="snip-content"
                  className="input"
                  style={{ minHeight: 180, fontFamily: 'var(--font-mono)', fontSize: '0.88rem' }}
                  value={snippetContent}
                  onChange={(e) => setSnippetContent(e.target.value)}
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
                <button type="button" className="btn" onClick={() => setEditingSnippet(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Save snippet
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <Suspense fallback={null}>
        {previewFile && <DrivePreviewModal file={previewFile} onClose={() => setPreviewFile(null)} />}
        {shareTarget && (
          <ShareDialog
            target={shareTarget}
            onClose={() => setShareTarget(null)}
            onCreated={() => loadDashboard()}
          />
        )}
        {moveCopyState && (
          <MoveCopyModal
            state={moveCopyState}
            folders={allFolders}
            onClose={() => setMoveCopyState(null)}
            onConfirm={handleMoveOrCopy}
          />
        )}
      </Suspense>

      <ToastContainer toasts={toasts} />
    </main>
  );
}
