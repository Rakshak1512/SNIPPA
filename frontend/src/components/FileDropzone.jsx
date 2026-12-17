import { useRef, useState } from 'react';
import { FileUp, FolderUp, UploadCloud } from 'lucide-react';
import { extractDroppedItems } from '../utils/compression.js';
import { formatBytes } from '../utils/format.js';

export function FileDropzone({ disabled, uploads, onUploadItems }) {
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const [dragging, setDragging] = useState(false);

  const handleLooseFiles = (fileList) => {
    if (!fileList || fileList.length === 0 || disabled) return;
    onUploadItems({ looseFiles: Array.from(fileList), folders: [] });
  };

  const handleFolderPicked = (fileList) => {
    if (!fileList || fileList.length === 0 || disabled) return;
    const files = Array.from(fileList);
    const firstRel = files[0]?.webkitRelativePath || '';
    const folderName = firstRel.split('/')[0] || 'folder';
    const entries = files.map((file) => ({
      path: file.webkitRelativePath || `${folderName}/${file.name}`,
      file,
    }));
    onUploadItems({ looseFiles: [], folders: [{ name: folderName, entries }] });
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    setDragging(false);
    if (disabled) return;
    const extracted = await extractDroppedItems(e.dataTransfer);
    if (extracted.looseFiles.length > 0 || extracted.folders.length > 0) {
      onUploadItems(extracted);
    }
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
          onChange={(e) => {
            handleLooseFiles(e.target.files);
            e.target.value = '';
          }}
        />
        <input
          ref={folderInputRef}
          type="file"
          webkitdirectory=""
          directory=""
          multiple
          hidden
          disabled={disabled}
          onChange={(e) => {
            handleFolderPicked(e.target.files);
            e.target.value = '';
          }}
        />

        <UploadCloud size={24} color="var(--accent)" aria-hidden="true" />
        <p className="dropzone-title">Drop any file or folder here, or paste images</p>
        <p className="dropzone-sub">
          Max 10 MB per upload &middot; 50 MB per pad &middot; Auto-compressed before saving
        </p>

        <div
          style={{
            display: 'flex',
            justifyContent: 'center',
            gap: '0.5rem',
            marginTop: '0.75rem',
            flexWrap: 'wrap',
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="btn btn-sm"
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
            onClick={() => folderInputRef.current?.click()}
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
