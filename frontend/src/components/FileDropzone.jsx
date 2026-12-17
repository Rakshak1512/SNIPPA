import { useRef, useState } from 'react';
import { FileUp, FolderUp, UploadCloud } from 'lucide-react';
import { extractDroppedItems, readDirectoryHandleRecursive } from '../utils/compression.js';
import { formatBytes } from '../utils/format.js';

export function FileDropzone({ disabled, uploads, onUploadItems, onNotify }) {
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const [dragging, setDragging] = useState(false);

  const handleLooseFiles = async (inputEl) => {
    const fileList = inputEl?.files;
    if (!fileList || fileList.length === 0 || disabled) return;
    const files = Array.from(fileList);
    try {
      await onUploadItems({ looseFiles: files, folders: [] });
    } finally {
      if (inputEl) inputEl.value = '';
    }
  };

  const handleFolderPicked = async (inputEl) => {
    const fileList = inputEl?.files;
    if (!fileList || disabled) return;
    const files = Array.from(fileList);
    if (files.length === 0) {
      onNotify?.('Selected folder is empty or contains no readable files.', 'error');
      if (inputEl) inputEl.value = '';
      return;
    }
    const firstRel = (files[0]?.webkitRelativePath || '').replace(/\\/g, '/');
    const folderName = firstRel.split('/')[0] || 'folder';
    const entries = files.map((file) => ({
      path: (file.webkitRelativePath || `${folderName}/${file.name}`).replace(/\\/g, '/'),
      file,
    }));
    try {
      await onUploadItems({ looseFiles: [], folders: [{ name: folderName, entries }] });
    } finally {
      if (inputEl) inputEl.value = '';
    }
  };

  const handleAddFolderClick = async () => {
    if (disabled) return;

    // Prefer File System Access API on Chromium desktop for reliable folder reads
    if (typeof window.showDirectoryPicker === 'function') {
      try {
        const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
        const entries = await readDirectoryHandleRecursive(dirHandle, dirHandle.name);
        if (entries.length === 0) {
          onNotify?.(`Folder "${dirHandle.name}" is empty or contains no readable files.`, 'error');
          return;
        }
        await onUploadItems({
          looseFiles: [],
          folders: [{ name: dirHandle.name, entries }],
        });
        return;
      } catch (err) {
        if (err?.name === 'AbortError') return;
        // Fall through to webkitdirectory input if SecurityError or unsupported in context
      }
    }

    const input = folderInputRef.current;
    if (!input) return;
    if (!('webkitdirectory' in input)) {
      onNotify?.(
        'This browser does not support folder selection. Please drag-and-drop or upload a .zip file.',
        'error'
      );
      return;
    }
    input.click();
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    setDragging(false);
    if (disabled) return;
    const extracted = await extractDroppedItems(e.dataTransfer);
    if (extracted.looseFiles.length === 0 && extracted.folders.length === 0) {
      onNotify?.('No readable files or folders found in drop.', 'error');
      return;
    }
    await onUploadItems(extracted);
  };

  return (
    <div>
      <div
        role="region"
        aria-label="Upload files, images, or folders"
        className={`dropzone ${dragging ? 'is-dragging' : ''}`}
        onClick={() => !disabled && fileInputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          disabled={disabled}
          onChange={(e) => handleLooseFiles(e.target)}
        />
        <input
          ref={folderInputRef}
          type="file"
          webkitdirectory=""
          multiple
          hidden
          disabled={disabled}
          onChange={(e) => handleFolderPicked(e.target)}
        />

        <div className="dropzone-icon-wrap" aria-hidden="true">
          <UploadCloud size={22} color="var(--accent-hover)" />
        </div>
        <p className="dropzone-title">Drop any file or folder here, or paste images</p>
        <p className="dropzone-sub">
          Max 10 MB per upload &middot; 50 MB per pad &middot; Auto-compressed before saving
        </p>

        <div
          style={{
            display: 'flex',
            justifyContent: 'center',
            gap: '0.55rem',
            marginTop: '0.85rem',
            flexWrap: 'wrap',
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={disabled}
            onClick={() => fileInputRef.current?.click()}
          >
            <FileUp size={14} />
            <span>Add files</span>
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={disabled}
            onClick={handleAddFolderClick}
          >
            <FolderUp size={14} />
            <span>Add folder</span>
          </button>
        </div>
      </div>

      {uploads.length > 0 && (
        <div className="upload-queue" aria-live="polite">
          {uploads.map((u) => (
            <div key={u.id} className="upload-task">
              <div className="upload-task-top">
                <span style={{ fontWeight: 550, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {u.filename}
                </span>
                <span style={{ color: 'var(--text-muted)', flexShrink: 0 }}>
                  {u.stage === 'compressing' ? 'Compressing...' : `${u.progress}%`}
                </span>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${u.progress}%` }} />
              </div>
              {u.beforeSize != null && u.afterSize != null && (
                <div style={{ marginTop: '0.3rem', fontSize: '0.73rem', color: 'var(--text-muted)' }}>
                  Size: {formatBytes(u.beforeSize)} &rarr; {formatBytes(u.afterSize)}
                  {u.summary ? ` (${u.summary})` : ''}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
