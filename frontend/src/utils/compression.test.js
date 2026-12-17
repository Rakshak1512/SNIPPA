import { describe, expect, it } from 'vitest';
import { gunzipSync, unzipSync } from 'fflate';
import {
  compressLosslessGzip,
  isAnimatedGif,
  prepareFileForUpload,
  prepareFolderForUpload,
  readBlobAsUint8Array,
  shouldSkipGzip,
  stripJpegMetadata,
} from './compression.js';
import { MAX_FILE_BYTES } from './format.js';

describe('compression utilities', () => {
  it('skips already compressed formats like zip, mp4, jpg, pdf', () => {
    expect(shouldSkipGzip('archive.zip', 'application/zip')).toBe(true);
    expect(shouldSkipGzip('video.mp4', 'video/mp4')).toBe(true);
    expect(shouldSkipGzip('photo.jpg', 'image/jpeg')).toBe(true);
    expect(shouldSkipGzip('doc.pdf', 'application/pdf')).toBe(true);
    expect(shouldSkipGzip('notes.txt', 'text/plain')).toBe(false);
  });

  it('applies lossless gzip only when it reduces size and preserves exact original bytes', async () => {
    const repeated = new TextEncoder().encode('SNIPPA lossless text line\n'.repeat(100));
    const file = new File([repeated], 'notes.txt', { type: 'text/plain' });
    const prepared = await prepareFileForUpload(file);

    expect(prepared.isCompressed).toBe(true);
    expect(prepared.originalFilename).toBe('notes.txt');
    expect(prepared.originalSize).toBe(repeated.byteLength);
    expect(prepared.storedSize).toBeLessThan(repeated.byteLength);

    const gzBytes = await readBlobAsUint8Array(prepared.uploadBlob);
    const restored = gunzipSync(gzBytes);
    expect(Array.from(restored)).toEqual(Array.from(repeated));
  });

  it('does not gzip tiny incompressible data when gzip makes it larger', () => {
    const tiny = new Uint8Array([1, 2, 3, 4]);
    const res = compressLosslessGzip(tiny, 'tiny.txt', 'text/plain');
    expect(res.compressed).toBe(false);
    expect(res.bytes).toEqual(tiny);
  });

  it('detects animated GIFs and preserves them without flattening to WebP', async () => {
    // Minimal valid GIF89a with two Image Descriptor blocks (0x2C)
    const animatedGif = new Uint8Array([
      0x47, 0x49, 0x46, 0x38, 0x39, 0x61, // GIF89a
      0x01, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, // LSD (no GCT)
      0x2c, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0x02, 0x00, // Frame 1
      0x2c, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0x02, 0x00, // Frame 2
      0x3b, // Trailer
    ]);
    expect(isAnimatedGif(animatedGif)).toBe(true);

    const gifFile = new File([animatedGif], 'anim.gif', { type: 'image/gif' });
    let converterCalled = false;
    const prepared = await prepareFileForUpload(gifFile, {
      imageConverter: async () => {
        converterCalled = true;
        return new Blob([new Uint8Array([1])], { type: 'image/webp' });
      },
    });
    expect(converterCalled).toBe(false);
    expect(prepared.originalMime).toBe('image/gif');
    expect(prepared.originalFilename).toBe('anim.gif');
  });

  it('keeps original image if WebP conversion is larger and strips JPEG EXIF metadata', async () => {
    // Fake JPEG with SOI + APP1 (EXIF GPS) + SOS + EOI
    const jpegWithExif = new Uint8Array([
      0xff, 0xd8, // SOI
      0xff, 0xe1, 0x00, 0x08, 0x45, 0x78, 0x69, 0x66, 0x00, 0x00, // APP1 Exif
      0xff, 0xda, 0x00, 0x02, 0x11, 0x22, // SOS + data
      0xff, 0xd9, // EOI
    ]);
    const stripped = stripJpegMetadata(jpegWithExif);
    expect(stripped.length).toBeLessThan(jpegWithExif.length);
    // APP1 (FF E1) removed
    expect(stripped[2]).toBe(0xff);
    expect(stripped[3]).toBe(0xda);

    const jpgFile = new File([jpegWithExif], 'photo.jpg', { type: 'image/jpeg' });
    const prepared = await prepareFileForUpload(jpgFile, {
      // Simulate WebP being larger than original
      imageConverter: async () => new Blob([new Uint8Array(200)], { type: 'image/webp' }),
    });
    expect(prepared.originalFilename).toBe('photo.jpg');
    expect(prepared.storedSize).toBeLessThan(jpegWithExif.length);
  });

  it('converts raster images to WebP when smaller and updates filename', async () => {
    const bigPng = new File([new Uint8Array(5000)], 'diagram.png', { type: 'image/png' });
    const smallerWebp = new Blob([new Uint8Array(1200)], { type: 'image/webp' });
    const prepared = await prepareFileForUpload(bigPng, {
      imageConverter: async () => smallerWebp,
    });
    expect(prepared.isImage).toBe(true);
    expect(prepared.originalFilename).toBe('diagram.webp');
    expect(prepared.originalMime).toBe('image/webp');
    expect(prepared.storedSize).toBe(1200);
    expect(prepared.preOptimizeSize).toBe(5000);
  });

  it('supports zero-byte files cleanly', async () => {
    const empty = new File([new Uint8Array(0)], '.gitkeep', { type: 'application/octet-stream' });
    const prepared = await prepareFileForUpload(empty);
    expect(prepared.originalFilename).toBe('.gitkeep');
    expect(prepared.storedSize).toBe(0);
    expect(prepared.isCompressed).toBe(false);
  });

  it('compresses a folder with nested files into a zip archive', async () => {
    const textBytes = new TextEncoder().encode('Hello from folder\n'.repeat(50));
    const entries = [
      { path: 'my-folder/readme.txt', file: new File([textBytes], 'readme.txt', { type: 'text/plain' }) },
      { path: 'my-folder/sub/.gitkeep', file: new File([new Uint8Array(0)], '.gitkeep') },
    ];
    const prepared = await prepareFolderForUpload('my-folder', entries);
    expect(prepared.originalFilename).toBe('my-folder.zip');
    expect(prepared.originalMime).toBe('application/zip');
    expect(prepared.storedSize).toBeLessThan(textBytes.byteLength);

    const zipBytes = await readBlobAsUint8Array(prepared.uploadBlob);
    const unzipped = unzipSync(zipBytes);
    expect(Object.keys(unzipped)).toContain('my-folder/readme.txt');
    expect(Object.keys(unzipped)).toContain('my-folder/sub/.gitkeep');
    expect(Array.from(unzipped['my-folder/readme.txt'])).toEqual(Array.from(textBytes));
  });

  it('rejects files over 10 MB on the frontend', async () => {
    const oversized = {
      name: 'huge.bin',
      type: 'application/octet-stream',
      size: MAX_FILE_BYTES + 1,
    };
    await expect(prepareFileForUpload(oversized)).rejects.toThrow(/10 MB/);
  });
});
