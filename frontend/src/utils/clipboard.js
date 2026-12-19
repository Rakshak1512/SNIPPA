/**
 * Universal clipboard helpers for SNIPPA:
 * - Text copying with Clipboard API + execCommand fallback for older/insecure contexts
 * - Real image binary copying via ClipboardItem (converts WebP/JPEG -> PNG when needed)
 * - Hierarchical folder text formatting & bulk file-link copying
 * - In-flight guard helper to prevent duplicate rapid clicks
 */

export function fallbackCopyText(text) {
  if (typeof document === 'undefined') return false;
  const textarea = document.createElement('textarea');
  textarea.value = String(text ?? '');
  textarea.setAttribute('readonly', '');
  textarea.style.position = 'fixed';
  textarea.style.top = '-9999px';
  textarea.style.left = '-9999px';
  textarea.style.opacity = '0';
  document.body.appendChild(textarea);
  textarea.select();
  textarea.setSelectionRange(0, textarea.value.length);
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  } finally {
    textarea.remove();
  }
  return ok;
}

export async function copyText(text) {
  const value = String(text ?? '');
  if (!value) {
    return { ok: false, error: 'Nothing to copy.' };
  }

  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText && globalThis.isSecureContext !== false) {
    try {
      await navigator.clipboard.writeText(value);
      return { ok: true };
    } catch (err) {
      // Fallback for Safari/permission edge cases where execCommand may still succeed
      if (fallbackCopyText(value)) {
        return { ok: true };
      }
      return {
        ok: false,
        error: err?.name === 'NotAllowedError'
          ? 'Clipboard permission denied.'
          : 'Copy failed. Please try again.',
      };
    }
  }

  if (fallbackCopyText(value)) {
    return { ok: true };
  }
  return { ok: false, error: 'Copy failed. Please try again.' };
}

async function blobToPngBlob(blob) {
  if (blob.type === 'image/png') return blob;
  if (typeof createImageBitmap !== 'function' && typeof Image !== 'function') {
    throw new Error('Image conversion is not supported in this browser.');
  }

  let source = null;
  let width = 0;
  let height = 0;
  let cleanup = () => {};

  if (typeof createImageBitmap === 'function') {
    const bitmap = await createImageBitmap(blob);
    source = bitmap;
    width = bitmap.width;
    height = bitmap.height;
    cleanup = () => bitmap.close?.();
  } else {
    const objUrl = URL.createObjectURL(blob);
    const img = new Image();
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = () => reject(new Error('Could not decode image for clipboard.'));
      img.src = objUrl;
    });
    source = img;
    width = img.naturalWidth || img.width;
    height = img.naturalHeight || img.height;
    cleanup = () => URL.revokeObjectURL(objUrl);
  }

  try {
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, width);
    canvas.height = Math.max(1, height);
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas context unavailable.');
    ctx.drawImage(source, 0, 0);
    const pngBlob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    if (!pngBlob) throw new Error('PNG encoding failed.');
    return pngBlob;
  } finally {
    cleanup();
  }
}

export async function copyImageFromUrl(imageUrl) {
  if (!imageUrl) {
    return { ok: false, fallbackAvailable: false, error: 'Image URL is unavailable.' };
  }
  if (
    typeof navigator === 'undefined' ||
    !navigator.clipboard?.write ||
    typeof globalThis.ClipboardItem === 'undefined'
  ) {
    return {
      ok: false,
      fallbackAvailable: true,
      error: 'Direct image copying is unsupported in this browser. Use Copy Image Link instead.',
    };
  }

  try {
    const res = await fetch(imageUrl, { mode: 'cors' });
    if (!res.ok) {
      throw new Error(`Failed to fetch image (${res.status})`);
    }
    const rawBlob = await res.blob();
    const pngBlob = await blobToPngBlob(rawBlob);
    await navigator.clipboard.write([
      new globalThis.ClipboardItem({ 'image/png': pngBlob }),
    ]);
    return { ok: true };
  } catch (err) {
    return {
      ok: false,
      fallbackAvailable: true,
      error: err?.name === 'NotAllowedError'
        ? 'Clipboard permission denied for images. Use Copy Image Link instead.'
        : 'Could not copy image binary directly. Use Copy Image Link instead.',
    };
  }
}

/**
 * Format nested folder structure and files into a clean indented text tree:
 * My Documents/
 *   Resume.pdf
 *   Certificates/
 *     Degree.pdf
 */
export function formatFolderHierarchyText(rootFolder, allFolders = [], allFiles = []) {
  if (!rootFolder) return '';
  const childrenByParent = new Map();
  for (const fld of allFolders) {
    const pid = fld.parent_id || null;
    if (!childrenByParent.has(pid)) childrenByParent.set(pid, []);
    childrenByParent.get(pid).push(fld);
  }
  for (const arr of childrenByParent.values()) {
    arr.sort((a, b) => a.name.localeCompare(b.name));
  }

  const filesByFolder = new Map();
  for (const file of allFiles) {
    const fid = file.folder_id || null;
    if (!filesByFolder.has(fid)) filesByFolder.set(fid, []);
    filesByFolder.get(fid).push(file);
  }
  for (const arr of filesByFolder.values()) {
    arr.sort((a, b) => a.file_name.localeCompare(b.file_name));
  }

  const lines = [];
  const walk = (folder, depth) => {
    const indent = '  '.repeat(depth);
    lines.push(`${indent}${folder.name}/`);
    const childFiles = filesByFolder.get(folder.id) || [];
    for (const f of childFiles) {
      lines.push(`${'  '.repeat(depth + 1)}${f.file_name}`);
    }
    const subFolders = childrenByParent.get(folder.id) || [];
    for (const sub of subFolders) {
      walk(sub, depth + 1);
    }
  };

  walk(rootFolder, 0);
  return lines.join('\n');
}
