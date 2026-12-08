import { useState } from 'react';
import { Calendar as CalendarIcon, Check, Cloud, Flame } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function CalendarScreen() {
  const { t } = useTranslation();
  const lang = useStudioStore((s) => s.lang);
  const clips = useStudioStore((s) => s.clips);
  const replizAccounts = useStudioStore((s) => s.replizAccounts);
  const runtime = useStudioStore((s) => s.runtime);
  const view = useStudioStore((s) => s.calendarView);
  const posts = useStudioStore((s) => s.calendarPosts);
  const setCalendarView = useStudioStore((s) => s.setCalendarView);
  const scheduleClipToDay = useStudioStore((s) => s.scheduleClipToDay);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [dragOverDay, setDragOverDay] = useState<number | null>(null);
  const [schedulingClipId, setSchedulingClipId] = useState<string | null>(null);

  const s3Ready = Boolean(
    runtime.hasS3Credentials && runtime.s3EndpointUrl.trim() && runtime.s3Bucket.trim()
  );

  const now = new Date();
  const todayDay = now.getDate();
  const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  const monthLabel = now.toLocaleDateString(lang === 'en' ? 'en-US' : 'id-ID', {
    month: 'long',
    year: 'numeric'
  });

  const isEn = lang === 'en';
  const unscheduled = clips.filter((c) => c.status === 'rendered');
  const days = isEn
    ? ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
    : ['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min'];
  const cells = Array.from({ length: daysInMonth }, (_, i) => i + 1);
  // Monday-first leading offset (0 = Mon .. 6 = Sun)
  const firstDayOffset = (new Date(now.getFullYear(), now.getMonth(), 1).getDay() + 6) % 7;
  const weekStart = Math.max(0, Math.min(daysInMonth - 7, todayDay - ((now.getDay() + 6) % 7) - 1));
  const visibleCells = view === 'week' ? cells.slice(weekStart, weekStart + 7) : cells;
  const leadingBlanks = view === 'month' ? firstDayOffset : 0;
  const tomorrowDay = Math.min(daysInMonth, todayDay + 1);

  async function handleScheduleClip(clipId: string, day: number, time: string) {
    if (schedulingClipId !== null) return;
    const clip = clips.find((c) => c.id === clipId);
    if (!clip) return;

    const targetAccountIds =
      clip.accounts.length > 0
        ? clip.accounts
        : replizAccounts.filter((a) => a.connected).map((a) => a.id);
    const effectiveAccountIds =
      targetAccountIds.length > 0 ? targetAccountIds : replizAccounts.map((a) => a.id);

    if (studioApi.isTauriRuntime() && effectiveAccountIds.length > 0 && s3Ready && clip.outputPath) {
      setSchedulingClipId(clipId);
      pushToast(t('calendar.uploadingAndSchedulingToast', { title: clip.title }), 'info');
      try {
        const [hh, mm] = time.split(':').map((n) => Number(n) || 0);
        const targetDate = new Date(now.getFullYear(), now.getMonth(), day, hh, mm, 0, 0);
        const res = await studioApi.scheduleReplizPost({
          accountIds: effectiveAccountIds,
          title: clip.title,
          description: clip.socialDesc,
          localFilePath: clip.outputPath,
          scheduleIso: targetDate.toISOString()
        });
        const ok = res.filter((r) => r.success).length;
        if (ok === 0) {
          const firstErr = res.find((r) => !r.success)?.message || 'Repliz schedule failed';
          pushToast(firstErr, 'danger');
          return;
        }
        const primaryAcc = replizAccounts.find((a) => a.id === effectiveAccountIds[0]);
        scheduleClipToDay(clipId, day, time, primaryAcc?.platform, primaryAcc?.color);
        pushToast(
          t('calendar.replizScheduledToast', { day, time, ok, total: res.length }),
          'success'
        );
      } catch (err) {
        pushToast(String(err), 'danger');
      } finally {
        setSchedulingClipId(null);
      }
      return;
    }

    scheduleClipToDay(clipId, day, time);
    if (studioApi.isTauriRuntime() && effectiveAccountIds.length > 0 && !s3Ready) {
      pushToast(t('calendar.localOnlyHintToast', { day, time }), 'info');
    } else {
      pushToast(t('calendar.scheduledToast', { day, time }), 'success');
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
                draggable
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
                  disabled={schedulingClipId !== null}
                  onClick={() => void handleScheduleClip(c.id, tomorrowDay, '19:00')}
                >
                  <CalendarIcon size={13} />
                  {schedulingClipId === c.id ? t('calendar.schedulingBtn') : t('calendar.scheduleTomorrow')}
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
            {replizAccounts.length > 0 ? (
              <span className="badge badge-success">
                <Check size={12} />
                {t('calendar.replizConnected')} ({replizAccounts.length})
              </span>
            ) : (
              <button
                type="button"
                className="btn btn-secondary btn-sm btn-pill"
                onClick={() => navigate('settings', 'repliz')}
              >
                {t('calendar.connectRepliz')}
              </button>
            )}
            {s3Ready ? (
              <span className="badge badge-accent">
                <Cloud size={12} />
                {t('calendar.s3ReadyBadge')}
              </span>
            ) : (
              <button
                type="button"
                className="btn btn-ghost btn-sm btn-pill"
                onClick={() => navigate('settings', 'repliz')}
              >
                <Cloud size={12} />
                {t('calendar.configureS3Btn')}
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
            const dayPosts = posts.filter((p) => p.day === day);
            return (
              <div
                key={day}
                className={`cal-cell${dragOverDay === day ? ' is-dragover' : ''}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOverDay(day);
                }}
                onDragLeave={() => setDragOverDay(null)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOverDay(null);
                  if (draggedId) {
                    const droppedClipId = draggedId;
                    setDraggedId(null);
                    void handleScheduleClip(droppedClipId, day, '19:30');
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
                    className="cal-post-chip"
                    style={{
                      background: `${p.color}22`,
                      color: 'var(--text)',
                      borderLeft: `3px solid ${p.color}`
                    }}
                  >
                    <span className="mono" style={{ fontSize: 10 }}>
                      {p.time}
                    </span>{' '}
                    {p.title}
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
