export function fmtSec(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
  }
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

export function formatSrtTimestamp(sec: number): string {
  const totalMs = Math.max(0, Math.round(sec * 1000));
  const h = Math.floor(totalMs / 3_600_000);
  const m = Math.floor((totalMs % 3_600_000) / 60_000);
  const s = Math.floor((totalMs % 60_000) / 1000);
  const ms = totalMs % 1000;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')},${String(ms).padStart(3, '0')}`;
}

export function shortWords(str: string, maxLen: number): string {
  const s = String(str ?? '').trim();
  if (s.length <= maxLen) return s;
  const cut = s.slice(0, maxLen).replace(/\s+\S*$/, '').trim();
  return cut.length >= Math.floor(maxLen * 0.5) ? cut : s.slice(0, maxLen).trim();
}

export function sanitizeFilename(title: string, maxLen = 28): string {
  const trimmed = shortWords(title, maxLen);
  const clean = trimmed.replace(/[^a-zA-Z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  return clean || 'Clip';
}
