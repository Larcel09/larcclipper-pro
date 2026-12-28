import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Calendar as CalendarIcon,
  ExternalLink,
  Flame,
  Loader2,
  Youtube
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  canStartYouTubeUpload,
  deriveYouTubeUploadUiState,
  formatLocalDateTimeInput,
  resolveDayScheduleDate,
  resolveTomorrowScheduleDate,
  shouldClearYouTubeUploadProgress,
  validateYouTubePublishPreconditions
} from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function CalendarScreen() {
  const { t } = useTranslation();
  const lang = useStudioStore((s) => s.lang);
  const clips = useStudioStore((s) => s.clips);
  const youtubeAccounts = useStudioStore((s) => s.youtubeAccounts);
  const youtubeUploadProgress = useStudioStore((s) => s.youtubeUploadProgress);
  const youtubeDefaultPublishTime = useStudioStore((s) => s.youtubeDefaultPublishTime);
  const youtubeDefaultVisibility = useStudioStore((s) => s.youtubeDefaultVisibility);
  const calendarTargetAccountId = useStudioStore((s) => s.calendarTargetAccountId);
  const view = useStudioStore((s) => s.calendarView);
  const posts = useStudioStore((s) => s.calendarPosts);
  const setCalendarView = useStudioStore((s) => s.setCalendarView);
  const setCalendarTargetAccountId = useStudioStore((s) => s.setCalendarTargetAccountId);
  const setYouTubePublishDefaults = useStudioStore((s) => s.setYouTubePublishDefaults);
  const setYouTubeUploadProgress = useStudioStore((s) => s.setYouTubeUploadProgress);
  const recordClipYouTubePublish = useStudioStore((s) => s.recordClipYouTubePublish);
  const setClipDrawerId = useStudioStore((s) => s.setClipDrawerId);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [dragOverDay, setDragOverDay] = useState<number | null>(null);
  const [schedulingClipId, setSchedulingClipId] = useState<string | null>(null);

  const defaultAccount = youtubeAccounts.find((a) => a.isDefault) ?? youtubeAccounts[0];
  const effectiveAccountId = youtubeAccounts.some((a) => a.id === calendarTargetAccountId)
    ? calendarTargetAccountId
    : defaultAccount?.id ?? '';
  const targetAccount = youtubeAccounts.find((a) => a.id === effectiveAccountId) ?? null;

  const now = new Date();
  const todayDay = now.getDate();
  const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  const monthLabel = now.toLocaleDateString(lang === 'en' ? 'en-US' : 'id-ID', {
    month: 'long',
    year: 'numeric'
  });

  const isEn = lang === 'en';
  const unscheduled = useMemo(() => clips.filter((c) => c.status === 'rendered'), [clips]);
  const postsByDay = useMemo(() => {
    const map = new Map<number, typeof posts>();
    for (const p of posts) {
      const arr = map.get(p.day);
      if (arr) arr.push(p);
      else map.set(p.day, [p]);
    }
    return map;
  }, [posts]);
  const days = isEn
    ? ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
    : ['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min'];
  const cells = Array.from({ length: daysInMonth }, (_, i) => i + 1);
  // Monday-first leading offset (0 = Mon .. 6 = Sun)
  const firstDayOffset = (new Date(now.getFullYear(), now.getMonth(), 1).getDay() + 6) % 7;
  const weekStart = Math.max(0, Math.min(daysInMonth - 7, todayDay - ((now.getDay() + 6) % 7) - 1));
  const visibleCells = view === 'week' ? cells.slice(weekStart, weekStart + 7) : cells;
  const leadingBlanks = view === 'month' ? firstDayOffset : 0;

  const {
    activeUploadClipId,
    isAnyUploadRunning,
    bannerProgress: activeProgress
  } = deriveYouTubeUploadUiState(schedulingClipId, youtubeUploadProgress);
  const isAuthPause = activeProgress?.stage === 'waiting_user_auth';
  const isActionPause = activeProgress?.stage === 'waiting_user_action';
  const uploadingClip = activeUploadClipId
    ? clips.find((c) => c.id === activeUploadClipId) ?? null
    : null;

  async function scheduleClipForDate(clipId: string, targetDate: Date) {
    if (!canStartYouTubeUpload(schedulingClipId, useStudioStore.getState().youtubeUploadProgress)) {
      return;
    }
    const clip = clips.find((c) => c.id === clipId);
    if (!clip) return;

    const check = validateYouTubePublishPreconditions({
      hasAccounts: youtubeAccounts.length > 0,
      targetAccountId: effectiveAccountId,
      mode: 'schedule',
      scheduleDate: targetDate,
      hasOutputFile: Boolean(clip.outputPath && clip.outputPath.trim())
    });

    if (!check.ok) {
      if (check.reason === 'no_account') {
        pushToast(t('calendar.connectRequiredHint'), 'info');
        return;
      }
      if (check.reason === 'no_output_file') {
        pushToast(t('clips.noOutputFiles'), 'danger');
        return;
      }
      pushToast(t('calendar.pastDateToast'), 'danger');
      return;
    }

    if (!studioApi.isTauriRuntime()) {
      pushToast(t('common.desktopRequired'), 'info');
      return;
    }

    const scheduleStr = formatLocalDateTimeInput(targetDate);
    const timeStr = `${String(targetDate.getHours()).padStart(2, '0')}:${String(
      targetDate.getMinutes()
    ).padStart(2, '0')}`;
    const channelLabel = targetAccount?.channelName || 'YouTube';

    setSchedulingClipId(clipId);
    setYouTubeUploadProgress({
      clipId,
      stage: 'starting',
      percent: 5,
      message: t('calendar.uploadingAndSchedulingToast', {
        title: clip.title,
        channel: channelLabel
      })
    });
    pushToast(
      t('calendar.uploadingAndSchedulingToast', {
        title: clip.title,
        channel: channelLabel
      }),
      'info'
    );

    try {
      const res = await studioApi.uploadClipToYouTube({
        accountId: effectiveAccountId,
        localFilePath: clip.outputPath!,
        title: clip.title,
        description: clip.socialDesc,
        mode: 'schedule',
        visibility: youtubeDefaultVisibility,
        scheduleAt: scheduleStr,
        clipDir: clip.clipDir,
        clipId: clip.id
      });
      recordClipYouTubePublish(clip.id, res);
      const effectiveDt = res.scheduledAt ? new Date(res.scheduledAt) : targetDate;
      const effectiveDay = Number.isNaN(effectiveDt.getTime())
        ? targetDate.getDate()
        : effectiveDt.getDate();
      const effectiveTime = Number.isNaN(effectiveDt.getTime())
        ? timeStr
        : `${String(effectiveDt.getHours()).padStart(2, '0')}:${String(
            effectiveDt.getMinutes()
          ).padStart(2, '0')}`;
      pushToast(
        t('calendar.scheduledToast', {
          title: clip.title,
          day: effectiveDay,
          time: effectiveTime
        }),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    } finally {
      setSchedulingClipId((prev) => (prev === clipId ? null : prev));
      if (shouldClearYouTubeUploadProgress(useStudioStore.getState().youtubeUploadProgress, clipId)) {
        setYouTubeUploadProgress(null);
      }
    }
  }

  return (
    <div className="calendar-workspace">
      <aside className="calendar-sidebar" aria-label="Unscheduled clips">
        <div className="editor-rail-head">
          <div className="flex items-center justify-between">
            <strong style={{ fontSize: 13 }}>{t('calendar.unscheduled')}</strong>
            <span className="badge badge-accent">{unscheduled.length}</span>
          </div>
          <span className="muted" style={{ fontSize: 11.5 }}>
            {t('calendar.dragHint')}
          </span>
        </div>

        <div className="editor-rail-scroll" style={{ gap: 8 }}>
          {unscheduled.length === 0 ? (
            <div className="p-4 text-center muted" style={{ fontSize: 12 }}>
              {t('calendar.unscheduledEmpty')}
            </div>
          ) : (
            unscheduled.map((c) => (
              <div
                key={c.id}
                className="card-sub flex flex-col gap-2 cursor-grab"
                draggable={!isAnyUploadRunning}
                onDragStart={() => setDraggedId(c.id)}
                onDragEnd={() => {
                  setDraggedId(null);
                  setDragOverDay(null);
                }}
              >
                <div className="flex items-center justify-between">
                  <span className="badge mono">{c.duration}</span>
                  <span className="score-inline score-high">
                    <Flame size={13} />
                    {c.score}
                  </span>
                </div>
                <div className="font-semibold" style={{ fontSize: 12.5, lineHeight: 1.35 }}>
                  {c.title}
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  disabled={isAnyUploadRunning}
                  onClick={() =>
                    void scheduleClipForDate(
                      c.id,
                      resolveTomorrowScheduleDate(new Date(), youtubeDefaultPublishTime)
                    )
                  }
                >
                  {activeUploadClipId === c.id ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <CalendarIcon size={13} />
                  )}
                  {activeUploadClipId === c.id ? t('calendar.schedulingBtn') : t('calendar.scheduleTomorrow')}
                </button>
              </div>
            ))
          )}
        </div>
      </aside>

      <section className="calendar-main">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="min-w-0">
            <h1 className="h1">
              {t('calendar.title')} · {monthLabel}
            </h1>
            <p className="muted mt-1 mb-0" style={{ fontSize: 13 }}>
              {t('calendar.subtitle')}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0 flex-wrap">
            {youtubeAccounts.length > 0 ? (
              <>
                <label className="youtube-inline-control">
                  <span className="subtle" style={{ fontSize: 11.5 }}>
                    {t('calendar.targetChannelLabel')}
                  </span>
                  <select
                    className="select select-sm"
                    style={{ width: 'auto', minWidth: 165, maxWidth: 230, borderRadius: 999 }}
                    value={effectiveAccountId}
                    disabled={isAnyUploadRunning}
                    onChange={(e) => setCalendarTargetAccountId(e.target.value)}
                  >
                    {youtubeAccounts.map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        {acc.channelName}
                        {acc.isDefault ? ` (${t('settings.youtubeDefaultBadge')})` : ''}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="youtube-inline-control">
                  <span className="subtle" style={{ fontSize: 11.5 }}>
                    {t('calendar.defaultTimeLabel')}
                  </span>
                  <input
                    type="time"
                    className="input input-sm mono"
                    style={{ width: 'auto', minWidth: 128, borderRadius: 999 }}
                    value={youtubeDefaultPublishTime}
                    disabled={isAnyUploadRunning}
                    onChange={(e) => {
                      const nextTime = e.target.value;
                      if (!/^\d{2}:\d{2}$/.test(nextTime)) return;
                      setYouTubePublishDefaults(nextTime, youtubeDefaultVisibility);
                      void studioApi
                        .patchConfig({ youtube_default_publish_time: nextTime })
                        .catch((err) =>
                          pushToast(err instanceof Error ? err.message : String(err), 'danger')
                        );
                    }}
                  />
                </label>
              </>
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-sm btn-pill"
                onClick={() => navigate('settings', 'youtube')}
              >
                <Youtube size={13} />
                {t('calendar.connectYoutube')}
              </button>
            )}
            <div className="segmented">
              <button
                type="button"
                className={`segmented-btn${view === 'month' ? ' is-active' : ''}`}
                onClick={() => setCalendarView('month')}
              >
                {t('calendar.monthView')}
              </button>
              <button
                type="button"
                className={`segmented-btn${view === 'week' ? ' is-active' : ''}`}
                onClick={() => setCalendarView('week')}
              >
                {t('calendar.weekView')}
              </button>
            </div>
          </div>
        </div>

        {youtubeAccounts.length === 0 && (
          <div className="card-sub flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-center gap-2 muted" style={{ fontSize: 12.5 }}>
              <Youtube size={15} style={{ color: '#FF0033' }} />
              <span>{t('calendar.connectRequiredHint')}</span>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-pill shrink-0"
              onClick={() => navigate('settings', 'youtube')}
            >
              {t('calendar.connectYoutube')}
            </button>
          </div>
        )}

        {isAnyUploadRunning && (
          <div
            className={`youtube-progress-banner${
              isAuthPause || isActionPause ? ' is-attention' : ''
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-semibold min-w-0" style={{ fontSize: 12.5 }}>
                {isAuthPause || isActionPause ? (
                  <AlertTriangle size={15} className="shrink-0" />
                ) : (
                  <Loader2 size={15} className="animate-spin shrink-0" />
                )}
                <span className="truncate">
                  {isAuthPause
                    ? t('calendar.waitingUserAuth')
                    : isActionPause
                    ? t('calendar.waitingUserAction')
                    : activeProgress?.message || t('calendar.schedulingBtn')}
                </span>
              </div>
              <span className="mono shrink-0" style={{ fontSize: 11.5 }}>
                {Math.round(activeProgress?.percent ?? 5)}%
              </span>
            </div>
            {uploadingClip && (
              <div style={{ fontSize: 11.5, opacity: 0.9 }}>
                {uploadingClip.title}
              </div>
            )}
            {(isAuthPause || isActionPause) && activeProgress?.message && (
              <div style={{ fontSize: 11.5, opacity: 0.9 }}>
                {activeProgress.message}
              </div>
            )}
            <div className="progress-track">
              <div
                className="progress-fill"
                style={{ width: `${Math.max(4, Math.min(100, activeProgress?.percent ?? 5))}%` }}
              />
            </div>
          </div>
        )}

        <div className="calendar-month-grid">
          {days.map((d) => (
            <div key={d} className="cal-day-head">
              {d}
            </div>
          ))}
          {Array.from({ length: leadingBlanks }).map((_, i) => (
            <div key={`blank_${i}`} className="cal-cell" style={{ opacity: 0.35, pointerEvents: 'none' }} />
          ))}
          {visibleCells.map((day) => {
            const dayPosts = postsByDay.get(day) ?? [];
            return (
              <div
                key={day}
                className={`cal-cell${dragOverDay === day ? ' is-dragover' : ''}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  if (dragOverDay !== day) setDragOverDay(day);
                }}
                onDragLeave={(e) => {
                  if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                    setDragOverDay(null);
                  }
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOverDay(null);
                  if (draggedId) {
                    const droppedClipId = draggedId;
                    setDraggedId(null);
                    void scheduleClipForDate(
                      droppedClipId,
                      resolveDayScheduleDate(new Date(), day, youtubeDefaultPublishTime)
                    );
                  }
                }}
              >
                <div className="flex items-center justify-between font-bold" style={{ fontSize: 11.5 }}>
                  <span
                    className={day === todayDay ? 'badge badge-accent' : undefined}
                    style={day === todayDay ? { height: 19 } : undefined}
                  >
                    {day}
                    {day === todayDay ? ` · ${t('calendar.today')}` : ''}
                  </span>
                </div>
                {dayPosts.map((p) => (
                  <div
                    key={p.id}
                    className="cal-post-chip flex items-center justify-between gap-1 cursor-pointer"
                    style={{
                      background: `${p.color}22`,
                      color: 'var(--text)',
                      borderLeft: `3px solid ${p.color}`
                    }}
                    title={p.channelName ? `${p.time} · ${p.title} (${p.channelName})` : `${p.time} · ${p.title}`}
                    onClick={() => {
                      if (p.clipId) {
                        setClipDrawerId(p.clipId);
                        navigate('clips');
                      } else if (p.youtubeUrl) {
                        void studioApi
                          .openYouTubeUrl(p.youtubeUrl)
                          .catch((err) =>
                            pushToast(err instanceof Error ? err.message : String(err), 'danger')
                          );
                      }
                    }}
                  >
                    <span className="truncate">
                      <span className="mono" style={{ fontSize: 10 }}>
                        {p.time}
                      </span>{' '}
                      {p.title}
                    </span>
                    {p.youtubeUrl && (
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ height: 16, width: 16, padding: 0, flexShrink: 0 }}
                        aria-label={t('clips.youtubeOpenUrlBtn')}
                        onClick={(e) => {
                          e.stopPropagation();
                          void studioApi
                            .openYouTubeUrl(p.youtubeUrl!)
                            .catch((err) =>
                              pushToast(err instanceof Error ? err.message : String(err), 'danger')
                            );
                        }}
                      >
                        <ExternalLink size={10} />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
