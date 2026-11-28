import { describe, expect, it } from 'vitest';
import { buildCaptionLine } from '@/lib/captionEngine';

describe('Local Caption Engine (Emoji & Keyword Highlighter)', () => {
  it('highlights dictionary power keywords and picks matching emoji locally', () => {
    const res = buildCaptionLine(['Gue', 'terlalu', 'percaya'], {
      captionCase: 'caps',
      highlightKeywords: true,
      autoEmoji: true
    });
    expect(res.tokens).toEqual([
      { text: 'GUE', isKeyword: false },
      { text: 'TERLALU', isKeyword: false },
      { text: 'PERCAYA', isKeyword: true }
    ]);
    expect(res.emoji).toBe('🔥');
  });

  it('detects financial keywords and disables emoji when autoEmoji is false', () => {
    const res = buildCaptionLine(['Omzet', 'bulan', 'pertama'], {
      captionCase: 'title',
      highlightKeywords: true,
      autoEmoji: false
    });
    expect(res.tokens[0]).toEqual({ text: 'Omzet', isKeyword: true });
    expect(res.emoji).toBeNull();
  });

  it('supports lowercase formatting without highlights', () => {
    const res = buildCaptionLine(['Clutch', 'Boss'], {
      captionCase: 'lower',
      highlightKeywords: false,
      autoEmoji: true
    });
    expect(res.tokens.map((t) => t.text)).toEqual(['clutch', 'boss']);
    expect(res.tokens.every((t) => !t.isKeyword)).toBe(true);
    expect(res.emoji).toBe('⚡');
  });
});
