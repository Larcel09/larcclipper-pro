import type { Highlight } from '@/types/domain';
import { fmtSec, formatSrtTimestamp } from '@/lib/format';

export type ExportFormat = 'ts' | 'title' | 'chapters' | 'json' | 'srt' | 'md';

export function exportTimestampsOnly(highlights: Highlight[]): string {
  return highlights.map((h) => `${fmtSec(h.startSec)} - ${fmtSec(h.endSec)}`).join('\n');
}

export function exportTimestampsWithTitles(highlights: Highlight[]): string {
  return highlights
    .map((h, i) => `${i + 1}. [${fmtSec(h.startSec)} - ${fmtSec(h.endSec)}] ${h.title}`)
    .join('\n');
}

export function exportYoutubeChapters(highlights: Highlight[]): string {
  const sorted = [...highlights].sort((a, b) => a.startSec - b.startSec);
  const lines = ['00:00 Intro'];
  for (const h of sorted) {
    lines.push(`${fmtSec(h.startSec)} ${h.title}`);
  }
  return lines.join('\n');
}

export function exportHighlightsJson(highlights: Highlight[]): string {
  const payload = highlights.map((h) => ({
    start_time: formatSrtTimestamp(h.startSec),
    end_time: formatSrtTimestamp(h.endSec),
    title: h.title,
    description: h.description,
    virality_score: h.virality_score,
    hook_text: h.hook_text
  }));
  return JSON.stringify(payload, null, 2);
}

export function exportHighlightsSrt(highlights: Highlight[]): string {
  return highlights
    .map(
      (h, idx) =>
        `${idx + 1}\n${formatSrtTimestamp(h.startSec)} --> ${formatSrtTimestamp(h.endSec)}\n${h.title}\n${h.hook_text}\n`
    )
    .join('\n');
}

export function exportHighlightsMarkdown(highlights: Highlight[]): string {
  const header = `| # | Timestamp | Duration | Score | Title | Hook |\n|---|---|---:|---:|---|---|`;
  const rows = highlights.map(
    (h, idx) =>
      `| ${idx + 1} | \`${fmtSec(h.startSec)}–${fmtSec(h.endSec)}\` | ${h.endSec - h.startSec}s | ${h.virality_score}/10 | ${h.title} | ${h.hook_text} |`
  );
  return [header, ...rows].join('\n');
}

export function formatExportPayload(format: ExportFormat, highlights: Highlight[]): string {
  switch (format) {
    case 'ts':
      return exportTimestampsOnly(highlights);
    case 'title':
      return exportTimestampsWithTitles(highlights);
    case 'chapters':
      return exportYoutubeChapters(highlights);
    case 'json':
      return exportHighlightsJson(highlights);
    case 'srt':
      return exportHighlightsSrt(highlights);
    case 'md':
      return exportHighlightsMarkdown(highlights);
  }
}

export async function copyOrDownloadExport(format: ExportFormat, highlights: Highlight[]): Promise<void> {
  const text = formatExportPayload(format, highlights);
  if (format === 'json' || format === 'srt') {
    const mime = format === 'json' ? 'application/json' : 'text/plain;charset=utf-8';
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `larcclipper_highlights.${format}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Clipboard may be restricted in headless contexts; ignore silently
    }
  }
}
