import { describe, expect, it } from 'vitest';
import {
  exportHighlightsJson,
  exportHighlightsMarkdown,
  exportHighlightsSrt,
  exportTimestampsOnly,
  exportYoutubeChapters
} from '@/lib/exporters';
import type { Highlight } from '@/types/domain';

const SAMPLE: Highlight[] = [
  {
    id: 'h2',
    startSec: 2180,
    endSec: 2274,
    startTime: '00:36:20,000',
    endTime: '00:37:54,000',
    aiStartSec: 2180,
    aiEndSec: 2274,
    title: 'Debat Panas Utang Modal',
    description: 'Nadia memotong argumen Raka.',
    virality_score: 9,
    hook_text: "Nadia: 'Kalau lu pinjam di awal, lu kerja buat bank!'",
    selected: true,
    speakerPreset: 'dual',
    words: ['Kalau', 'lu', 'pinjam']
  },
  {
    id: 'h1',
    startSec: 735,
    endSec: 823,
    startTime: '00:12:15,000',
    endTime: '00:13:43,000',
    aiStartSec: 735,
    aiEndSec: 823,
    title: 'Bangkrut 3 Kali',
    description: 'Cerita Raka tutup tiga toko.',
    virality_score: 9,
    hook_text: "Raka: 'Gue terlalu percaya diri'",
    selected: true,
    speakerPreset: 'a',
    words: ['Gue', 'terlalu', 'percaya']
  }
];

describe('Highlight Exporters', () => {
  it('exports timestamps only', () => {
    expect(exportTimestampsOnly(SAMPLE)).toBe('36:20 - 37:54\n12:15 - 13:43');
  });

  it('exports YouTube chapters chronologically starting with 00:00 Intro', () => {
    expect(exportYoutubeChapters(SAMPLE)).toBe(
      '00:00 Intro\n12:15 Bangkrut 3 Kali\n36:20 Debat Panas Utang Modal'
    );
  });

  it('exports strict 6-field JSON matching Cuplik schema', () => {
    const parsed = JSON.parse(exportHighlightsJson([SAMPLE[1]]));
    expect(Object.keys(parsed[0])).toEqual([
      'start_time',
      'end_time',
      'title',
      'description',
      'virality_score',
      'hook_text'
    ]);
    expect(parsed[0].start_time).toBe('00:12:15,000');
    expect(parsed[0].virality_score).toBe(9);
  });

  it('exports valid SRT and Markdown table', () => {
    expect(exportHighlightsSrt([SAMPLE[1]])).toContain('00:12:15,000 --> 00:13:43,000');
    expect(exportHighlightsMarkdown([SAMPLE[1]])).toContain('| 1 | `12:15–13:43` | 88s | 9/10 |');
  });
});
