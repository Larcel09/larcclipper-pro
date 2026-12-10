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

function parseTimeHHMM(timeHHMM: string): [number, number] {
  const match = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(String(timeHHMM ?? ''));
  if (!match) return [19, 0];
  const hh = Math.max(0, Math.min(23, Number(match[1])));
  const mm = Math.max(0, Math.min(59, Number(match[2])));
  return [hh, mm];
}

export function formatLocalDateTimeInput(date: Date): string {
  if (Number.isNaN(date.getTime())) return '';
  const yyyy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  const hh = String(date.getHours()).padStart(2, '0');
  const min = String(date.getMinutes()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd}T${hh}:${min}`;
}

export function resolveTomorrowScheduleDate(now: Date, timeHHMM: string): Date {
  const [hh, mm] = parseTimeHHMM(timeHHMM);
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, hh, mm, 0, 0);
}

export function resolveDayScheduleDate(now: Date, dayOfMonth: number, timeHHMM: string): Date {
  const [hh, mm] = parseTimeHHMM(timeHHMM);
  return new Date(now.getFullYear(), now.getMonth(), dayOfMonth, hh, mm, 0, 0);
}

export function validateYouTubePublishPreconditions(opts: {
  hasAccounts: boolean;
  targetAccountId: string;
  mode: 'now' | 'schedule';
  scheduleDate?: Date | null;
  now?: Date;
  hasOutputFile: boolean;
}): { ok: true } | { ok: false; reason: 'no_account' | 'no_output_file' | 'invalid_schedule' | 'past_schedule' } {
  if (!opts.hasAccounts || !opts.targetAccountId.trim()) {
    return { ok: false, reason: 'no_account' };
  }
  if (!opts.hasOutputFile) {
    return { ok: false, reason: 'no_output_file' };
  }
  if (opts.mode === 'schedule') {
    if (!opts.scheduleDate || Number.isNaN(opts.scheduleDate.getTime())) {
      return { ok: false, reason: 'invalid_schedule' };
    }
    const refNow = opts.now ?? new Date();
    if (opts.scheduleDate.getTime() <= refNow.getTime()) {
      return { ok: false, reason: 'past_schedule' };
    }
  }
  return { ok: true };
}

export interface YouTubeProgressLike {
  clipId: string;
  stage: string;
  percent: number;
  message: string;
}

export interface YouTubeUploadUiState {
  activeUploadClipId: string | null;
  isAnyUploadRunning: boolean;
  isTargetClipUploading: boolean;
  bannerProgress: YouTubeProgressLike | null;
}

export function canStartYouTubeUpload(
  localClipId: string | null,
  globalProgress: YouTubeProgressLike | null | undefined
): boolean {
  return localClipId === null && !globalProgress;
}

export function shouldClearYouTubeUploadProgress(
  globalProgress: YouTubeProgressLike | null | undefined,
  ownClipId: string
): boolean {
  return Boolean(globalProgress && globalProgress.clipId === ownClipId);
}

export function deriveYouTubeUploadUiState(
  localClipId: string | null,
  globalProgress: YouTubeProgressLike | null | undefined,
  targetClipId?: string | null
): YouTubeUploadUiState {
  const activeUploadClipId = localClipId ?? globalProgress?.clipId ?? null;
  const isAnyUploadRunning = Boolean(localClipId || globalProgress);
  const isTargetClipUploading = Boolean(
    targetClipId && activeUploadClipId && activeUploadClipId === targetClipId
  );
  return {
    activeUploadClipId,
    isAnyUploadRunning,
    isTargetClipUploading,
    bannerProgress: globalProgress ?? null
  };
}
