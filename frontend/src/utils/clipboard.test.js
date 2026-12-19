import { afterEach, describe, expect, it, vi } from 'vitest';
import { copyImageFromUrl, copyText, formatFolderHierarchyText } from './clipboard.js';

describe('clipboard utilities', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('copies text using navigator.clipboard.writeText', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    vi.stubGlobal('isSecureContext', true);

    const res = await copyText('hello snippa');
    expect(res).toEqual({ ok: true });
    expect(writeText).toHaveBeenCalledWith('hello snippa');
  });

  it('reports permission denied when clipboard writeText rejects with NotAllowedError and fallback fails', async () => {
    const err = new Error('Denied');
    err.name = 'NotAllowedError';
    const writeText = vi.fn().mockRejectedValue(err);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    vi.stubGlobal('isSecureContext', true);
    document.execCommand = vi.fn().mockReturnValue(false);

    const res = await copyText('secret');
    expect(res.ok).toBe(false);
    expect(res.error).toBe('Clipboard permission denied.');
  });

  it('uses execCommand fallback when Clipboard API is unavailable', async () => {
    vi.stubGlobal('navigator', {});
    document.execCommand = vi.fn().mockReturnValue(true);

    const res = await copyText('fallback text');
    expect(res).toEqual({ ok: true });
    expect(document.execCommand).toHaveBeenCalledWith('copy');
  });

  it('copies PNG image via ClipboardItem', async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    class MockClipboardItem {
      constructor(items) {
        this.items = items;
      }
    }
    vi.stubGlobal('ClipboardItem', MockClipboardItem);
    vi.stubGlobal('navigator', { clipboard: { write } });

    const pngBlob = new Blob(['png-bytes'], { type: 'image/png' });
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        blob: async () => pngBlob,
      }),
    );

    const res = await copyImageFromUrl('https://example.com/photo.png');
    expect(res).toEqual({ ok: true });
    expect(write).toHaveBeenCalledTimes(1);
    const writtenArg = write.mock.calls[0][0];
    expect(writtenArg[0]).toBeInstanceOf(MockClipboardItem);
    expect(writtenArg[0].items['image/png']).toBe(pngBlob);
  });

  it('returns fallbackAvailable=true when ClipboardItem is unsupported', async () => {
    vi.stubGlobal('ClipboardItem', undefined);
    vi.stubGlobal('navigator', { clipboard: {} });

    const res = await copyImageFromUrl('https://example.com/photo.png');
    expect(res.ok).toBe(false);
    expect(res.fallbackAvailable).toBe(true);
  });

  it('formats nested folder hierarchy preserving indentation', () => {
    const root = { id: 'f1', name: 'My Documents', parent_id: null };
    const allFolders = [
      root,
      { id: 'f2', name: 'Certificates', parent_id: 'f1' },
      { id: 'f3', name: 'Photos', parent_id: 'f1' },
    ];
    const allFiles = [
      { id: 'a1', folder_id: 'f1', file_name: 'Resume.pdf' },
      { id: 'a2', folder_id: 'f2', file_name: 'Degree.pdf' },
      { id: 'a3', folder_id: 'f2', file_name: 'Marksheets.pdf' },
      { id: 'a4', folder_id: 'f3', file_name: 'Profile.png' },
    ];

    const formatted = formatFolderHierarchyText(root, allFolders, allFiles);
    expect(formatted).toBe(
      [
        'My Documents/',
        '  Resume.pdf',
        '  Certificates/',
        '    Degree.pdf',
        '    Marksheets.pdf',
        '  Photos/',
        '    Profile.png',
      ].join('\n'),
    );
  });
});
