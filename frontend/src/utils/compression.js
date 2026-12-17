import { gzipSync, zipSync } from 'fflate';
import { MAX_FILE_BYTES } from './format.js';

const ALREADY_COMPRESSED_EXTENSIONS = new Set([
  'zip',
  'mp4',
  'jpg',
  'jpeg',
  'pdf',
  'gz',
  'tgz',
  'bz2',
  'xz',
  '7z',
  'rar',
  'png',
  'webp',
  'gif',
  'avif',
  'heic',
  'webm',
  'mov',
  'mkv',
  'mp3',
  'aac',
  'm4a',
  'ogg',
  'flac',
  'woff',
  'woff2',
]);

const RASTER_IMAGE_EXTENSIONS = new Set(['jpg', 'jpeg', 'png', 'webp', 'gif', 'bmp', 'avif']);
const RASTER_IMAGE_MIMES = new Set([
  'image/jpeg',
  'image/png',
  'image/webp',
  'image/gif',
  'image/bmp',
  'image/avif',
]);

export function getFileExtension(filename) {
  const idx = String(filename || '').lastIndexOf('.');
  if (idx <= 0 || idx === filename.length - 1) return '';
  return filename.slice(idx + 1).toLowerCase();
}

export function isRasterImageFile(file) {
  const ext = getFileExtension(file.name);
  const mime = String(file.type || '').split(';')[0].trim().toLowerCase();
  // Explicitly never treat SVG as a raster previewable image
  if (ext === 'svg' || mime === 'image/svg+xml') return false;
  return RASTER_IMAGE_MIMES.has(mime) || RASTER_IMAGE_EXTENSIONS.has(ext);
}

export function shouldSkipGzip(filename, mimeType) {
  const ext = getFileExtension(filename);
  if (ALREADY_COMPRESSED_EXTENSIONS.has(ext)) return true;
  const mime = String(mimeType || '').split(';')[0].trim().toLowerCase();
  if (
    mime === 'application/pdf' ||
    mime === 'application/zip' ||
    mime === 'application/x-zip-compressed' ||
    mime === 'application/gzip' ||
    mime === 'video/mp4' ||
    mime === 'image/jpeg' ||
    mime === 'image/png' ||
    mime === 'image/webp'
  ) {
    return true;
  }
  return false;
}

/**
 * Parse GIF87a/89a structure to detect whether the GIF contains more than one frame.
 */
export function isAnimatedGif(bytes) {
  if (!bytes || bytes.length < 14) return false;
  const header = String.fromCharCode(
    bytes[0],
    bytes[1],
    bytes[2],
    bytes[3],
    bytes[4],
    bytes[5]
  );
  if (header !== 'GIF87a' && header !== 'GIF89a') return false;

  let offset = 13;
  const packed = bytes[10];
  if (packed & 0x80) {
    const gctSize = 3 * (1 << ((packed & 0x07) + 1));
    offset += gctSize;
  }

  let frames = 0;
  const skipSubBlocks = () => {
    while (offset < bytes.length) {
      const size = bytes[offset++];
      if (size === 0) break;
      offset += size;
    }
  };

  while (offset < bytes.length) {
    const block = bytes[offset++];
    if (block === 0x3b) break; // Trailer
    if (block === 0x2c) {
      // Image Descriptor
      frames += 1;
      if (frames > 1) return true;
      if (offset + 9 > bytes.length) break;
      const imgPacked = bytes[offset + 8];
      offset += 9;
      if (imgPacked & 0x80) {
        const lctSize = 3 * (1 << ((imgPacked & 0x07) + 1));
        offset += lctSize;
      }
      offset += 1; // LZW minimum code size
      skipSubBlocks();
    } else if (block === 0x21) {
      // Extension block
      if (offset >= bytes.length) break;
      offset += 1; // Extension label
      skipSubBlocks();
    } else {
      break;
    }
  }
  return false;
}

/**
 * Remove EXIF / XMP / IPTC metadata segments (APP1 / APP13) from JPEG bytes
 * so location metadata is stripped even when keeping the original JPEG.
 */
export function stripJpegMetadata(bytes) {
  if (!bytes || bytes.length < 4 || bytes[0] !== 0xff || bytes[1] !== 0xd8) {
    return bytes;
  }
  const chunks = [bytes.slice(0, 2)];
  let offset = 2;

  while (offset + 1 < bytes.length) {
    if (bytes[offset] !== 0xff) break;
    const marker = bytes[offset + 1];
    // Start of Scan (0xDA) or EOI (0xD9): copy remainder untouched
    if (marker === 0xda || marker === 0xd9) {
      chunks.push(bytes.slice(offset));
      break;
    }
    // Standalone markers without length
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) {
      chunks.push(bytes.slice(offset, offset + 2));
      offset += 2;
      continue;
    }
    if (offset + 3 >= bytes.length) {
      chunks.push(bytes.slice(offset));
      break;
    }
    const segLen = (bytes[offset + 2] << 8) | bytes[offset + 3];
    if (segLen < 2 || offset + 2 + segLen > bytes.length) {
      chunks.push(bytes.slice(offset));
      break;
    }
    // Strip APP1 (EXIF/XMP: 0xE1) and APP13 (IPTC: 0xED)
    if (marker !== 0xe1 && marker !== 0xed) {
      chunks.push(bytes.slice(offset, offset + 2 + segLen));
    }
    offset += 2 + segLen;
  }

  const totalLen = chunks.reduce((acc, c) => acc + c.length, 0);
  const out = new Uint8Array(totalLen);
  let pos = 0;
  for (const c of chunks) {
    out.set(c, pos);
    pos += c.length;
  }
  return out;
}

function replaceExtension(filename, newExt) {
  const idx = filename.lastIndexOf('.');
  if (idx <= 0) return `${filename}.${newExt}`;
  return `${filename.slice(0, idx)}.${newExt}`;
}

async function decodeImageDimensionsAndDraw(file, maxDim = 2000) {
  let width = 0;
  let height = 0;
  let source = null;
  let cleanup = () => {};

  if (typeof createImageBitmap === 'function') {
    const bitmap = await createImageBitmap(file);
    width = bitmap.width;
    height = bitmap.height;
    source = bitmap;
    cleanup = () => bitmap.close?.();
  } else {
    const url = URL.createObjectURL(file);
    const img = new Image();
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = () => reject(new Error('Failed to decode image.'));
      img.src = url;
    });
    width = img.naturalWidth || img.width;
    height = img.naturalHeight || img.height;
    source = img;
    cleanup = () => URL.revokeObjectURL(url);
  }

  try {
    const largest = Math.max(width, height);
    const scale = largest > maxDim ? maxDim / largest : 1;
    const targetW = Math.max(1, Math.round(width * scale));
    const targetH = Math.max(1, Math.round(height * scale));

    const canvas = document.createElement('canvas');
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(source, 0, 0, targetW, targetH);

    const webpBlob = await new Promise((resolve) =>
      canvas.toBlob((blob) => resolve(blob), 'image/webp', 0.8)
    );
    return webpBlob;
  } finally {
    cleanup();
  }
}

export function compressLosslessGzip(bytes, filename, mimeType) {
  if (shouldSkipGzip(filename, mimeType)) {
    return { compressed: false, bytes };
  }
  const gzipped = gzipSync(bytes, { level: 9 });
  if (gzipped.byteLength < bytes.byteLength) {
    return { compressed: true, bytes: gzipped };
  }
  return { compressed: false, bytes };
}

export async function readBlobAsUint8Array(blob) {
  if (typeof blob.arrayBuffer === 'function') {
    return new Uint8Array(await blob.arrayBuffer());
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result));
    reader.onerror = () => reject(reader.error || new Error('Failed to read file.'));
    reader.readAsArrayBuffer(blob);
  });
}

/**
 * Prepare a file for upload according to SNIPPA compression & size policies:
 * - Reject files > 10 MB
 * - Images: resize to max 2000px & convert to WebP ~80% (stripping EXIF/location);
 *   keep original if WebP is larger, and keep animated GIFs intact.
 * - Other files: lossless gzip only when smaller, skipping zip/mp4/jpg/pdf/etc.
 */
export async function prepareFileForUpload(file, { imageConverter } = {}) {
  if (!file) throw new Error('No file selected.');
  if (file.size > MAX_FILE_BYTES) {
    throw new Error(`"${file.name}" exceeds the 10 MB per-file limit.`);
  }

  const originalName = file.name || 'file';
  const originalMime = file.type || 'application/octet-stream';

  if (isRasterImageFile(file)) {
    const ext = getFileExtension(originalName);
    if (ext === 'gif' || originalMime === 'image/gif') {
      const gifBytes = await readBlobAsUint8Array(file);
      if (isAnimatedGif(gifBytes)) {
        return {
          uploadBlob: file,
          uploadFilename: originalName,
          originalFilename: originalName,
          originalMime: 'image/gif',
          originalSize: file.size,
          storedSize: file.size,
          preOptimizeSize: file.size,
          isCompressed: false,
          isImage: true,
          summary: 'Animated GIF preserved',
        };
      }
    }

    let webpBlob = null;
    try {
      const converter = imageConverter || decodeImageDimensionsAndDraw;
      webpBlob = await converter(file, 2000);
    } catch {
      webpBlob = null;
    }

    if (webpBlob && webpBlob.size > 0 && webpBlob.size < file.size) {
      const webpName = replaceExtension(originalName, 'webp');
      return {
        uploadBlob: webpBlob,
        uploadFilename: webpName,
        originalFilename: webpName,
        originalMime: 'image/webp',
        originalSize: webpBlob.size,
        storedSize: webpBlob.size,
        preOptimizeSize: file.size,
        isCompressed: false,
        isImage: true,
        summary: 'Resized/WebP optimized (metadata stripped)',
      };
    }

    // Keeping original because WebP was larger: strip JPEG EXIF/location metadata if JPEG
    const isJpeg = ext === 'jpg' || ext === 'jpeg' || originalMime === 'image/jpeg';
    const cleanBlob = isJpeg
      ? new Blob([stripJpegMetadata(await readBlobAsUint8Array(file))], { type: originalMime })
      : file;
    return {
      uploadBlob: cleanBlob,
      uploadFilename: originalName,
      originalFilename: originalName,
      originalMime,
      originalSize: cleanBlob.size,
      storedSize: cleanBlob.size,
      preOptimizeSize: file.size,
      isCompressed: false,
      isImage: true,
      summary: 'Original kept (metadata stripped)',
    };
  }

  // Non-image files: lossless gzip only when smaller
  const originalBytes = await readBlobAsUint8Array(file);
  const { compressed, bytes } = compressLosslessGzip(originalBytes, originalName, originalMime);
  if (compressed) {
    return {
      uploadBlob: new Blob([bytes], { type: 'application/gzip' }),
      uploadFilename: `${originalName}.gz`,
      originalFilename: originalName,
      originalMime,
      originalSize: file.size,
      storedSize: bytes.byteLength,
      preOptimizeSize: file.size,
      isCompressed: true,
      isImage: false,
      summary: 'Lossless gzip compressed',
    };
  }

  return {
    uploadBlob: file,
    uploadFilename: originalName,
    originalFilename: originalName,
    originalMime,
    originalSize: file.size,
    storedSize: file.size,
    preOptimizeSize: file.size,
    isCompressed: false,
    isImage: false,
    summary: 'Uploaded as original',
  };
}

/**
 * Bundle and compress a folder (array of { path, file }) into a single .zip archive.
 * Uses store (level 0) for already-compressed files and deflate level 6 for others.
 */
export async function prepareFolderForUpload(folderName, entries) {
  if (!entries || entries.length === 0) {
    throw new Error(`Folder "${folderName}" has no files to upload.`);
  }

  const cleanFolder = (folderName || 'folder').replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').trim() || 'folder';
  const zipTree = {};
  let rawTotalSize = 0;
  let includedCount = 0;
  let skippedCount = 0;

  for (const entry of entries) {
    const relPath = String(entry.path || entry.file.name)
      .replace(/\\/g, '/')
      .replace(/^\/+/, '');
    let bytes;
    try {
      bytes = await readBlobAsUint8Array(entry.file);
    } catch {
      skippedCount += 1;
      continue;
    }
    rawTotalSize += bytes.byteLength;
    // Cap raw folder input at 40 MB before compression to avoid browser OOM
    if (rawTotalSize > 40 * 1024 * 1024) {
      throw new Error(`Folder "${cleanFolder}" exceeds 40 MB raw size limit.`);
    }
    const level = shouldSkipGzip(entry.file.name, entry.file.type) ? 0 : 9;
    zipTree[relPath] = [bytes, { level }];
    includedCount += 1;
  }

  if (includedCount === 0) {
    throw new Error(
      `Could not read any files from "${cleanFolder}". Check folder permissions or avoid broken symlinks.`
    );
  }

  const zipped = zipSync(zipTree);
  if (zipped.byteLength > MAX_FILE_BYTES) {
    throw new Error(`Compressed folder "${cleanFolder}.zip" exceeds the 10 MB per-file limit.`);
  }

  const zipFilename = `${cleanFolder}.zip`;
  const zipBlob = new Blob([zipped], { type: 'application/zip' });
  const skipNote = skippedCount > 0 ? `, ${skippedCount} unreadable skipped` : '';
  return {
    uploadBlob: zipBlob,
    uploadFilename: zipFilename,
    originalFilename: zipFilename,
    originalMime: 'application/zip',
    originalSize: zipBlob.size,
    storedSize: zipBlob.size,
    preOptimizeSize: rawTotalSize,
    isCompressed: false,
    isImage: false,
    summary: `Folder compressed (${includedCount} ${includedCount === 1 ? 'file' : 'files'}${skipNote})`,
  };
}

async function readDirectoryEntryRecursive(dirEntry, prefix) {
  const reader = dirEntry.createReader();
  const collected = [];

  const readBatch = () =>
    new Promise((resolve, reject) => {
      reader.readEntries(resolve, reject);
    });

  while (true) {
    const batch = await readBatch();
    if (!batch || batch.length === 0) break;
    for (const child of batch) {
      if (child.isFile) {
        try {
          const file = await new Promise((resolve, reject) => child.file(resolve, reject));
          collected.push({ path: `${prefix}/${child.name}`, file });
        } catch {
          // Skip unreadable or broken symlink entries
        }
      } else if (child.isDirectory) {
        try {
          const nested = await readDirectoryEntryRecursive(child, `${prefix}/${child.name}`);
          collected.push(...nested);
        } catch {
          // Skip unreadable subdirectory
        }
      }
    }
  }
  return collected;
}

/**
 * Recursively collect files from a FileSystemDirectoryHandle (showDirectoryPicker).
 */
export async function readDirectoryHandleRecursive(dirHandle, prefix = dirHandle.name) {
  const collected = [];
  for await (const [name, handle] of dirHandle.entries()) {
    if (handle.kind === 'file') {
      try {
        const file = await handle.getFile();
        collected.push({ path: `${prefix}/${name}`, file });
      } catch {
        // Skip unreadable entry
      }
    } else if (handle.kind === 'directory') {
      try {
        const nested = await readDirectoryHandleRecursive(handle, `${prefix}/${name}`);
        collected.push(...nested);
      } catch {
        // Skip unreadable directory
      }
    }
  }
  return collected;
}

/**
 * Extract both loose files and folders from a drag-and-drop DataTransfer.
 * Captures all DataTransferItem entries synchronously before awaiting async reads.
 */
export async function extractDroppedItems(dataTransfer) {
  const items = Array.from(dataTransfer?.items || []);
  const supportsEntries = items.some((item) => typeof item.webkitGetAsEntry === 'function');

  if (!supportsEntries) {
    return {
      looseFiles: Array.from(dataTransfer?.files || []),
      folders: [],
    };
  }

  // Must extract all entries synchronously before any await because Chrome clears DataTransferItemList on yield
  const syncSnapshots = items
    .filter((item) => item.kind === 'file')
    .map((item) => ({
      entry: item.webkitGetAsEntry(),
      fallbackFile: item.getAsFile(),
    }));

  const looseFiles = [];
  const folders = [];

  for (const { entry, fallbackFile } of syncSnapshots) {
    if (!entry) {
      if (fallbackFile) looseFiles.push(fallbackFile);
      continue;
    }
    if (entry.isFile) {
      try {
        const f = await new Promise((resolve, reject) => entry.file(resolve, reject));
        looseFiles.push(f);
      } catch {
        if (fallbackFile) looseFiles.push(fallbackFile);
      }
    } else if (entry.isDirectory) {
      const entries = await readDirectoryEntryRecursive(entry, entry.name);
      folders.push({ name: entry.name, entries });
    }
  }

  return { looseFiles, folders };
}
