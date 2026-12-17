import { describe, expect, it } from 'vitest';
import {
  compressionSavingsLabel,
  formatBytes,
  formatCountdown,
  isValidPadSlug,
  normalizePadInput,
} from './format.js';

describe('format and pad slug utilities', () => {
  it('normalizes and validates pad slugs preserving exact case', () => {
    expect(normalizePadInput('  My Project Note!  ')).toBe('My-Project-Note');
    expect(normalizePadInput('RAJ123')).toBe('RAJ123');
    expect(isValidPadSlug('My-Project_1')).toBe(true);
    expect(isValidPadSlug('RAJ123')).toBe(true);
    expect(isValidPadSlug('bad..slug')).toBe(false);
    expect(isValidPadSlug('')).toBe(false);
  });

  it('formats countdowns accurately and marks past timestamps as Expired', () => {
    const base = 1_700_000_000_000;
    const target = new Date(base + (2 * 3600 + 5 * 60 + 9) * 1000).toISOString();
    expect(formatCountdown(target, base)).toBe('02h 05m 09s');
    expect(formatCountdown(new Date(base - 1000).toISOString(), base)).toBe('Expired');
  });

  it('formats byte sizes and compression savings', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(1024)).toBe('1.0 KB');
    expect(compressionSavingsLabel(10240, 2048)).toBe('10 KB → 2.0 KB (-80%)');
    expect(compressionSavingsLabel(100, 120)).toBeNull();
  });
});
