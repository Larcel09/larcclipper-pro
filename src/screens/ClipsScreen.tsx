import { useEffect, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { Calendar, Cloud, Download, Film, Folder, Send, Sparkles, Trash2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { shortWords } from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { ClipStatus } from '@/types/domain';

function defaultScheduleDateTime(): string {
  const d = new Date(Date.now() + 24 * 3600 * 1000);
  d.setMinutes(0, 0, 0);
  return d.toISOString().slice(0, 16);
}

const REFRAME_LABEL_KEYS = {
  face_tracking: 'style.modeSpeaker',
  speaker: 'style.modeSpeaker',
  streamer_split: 'style.modeSplit',
  split_screen: 'style.modeSplit',
  split: 'style.modeSplit',
  corner_pip: 'style.modePip',
  pip: 'style.modePip',
  center_blur: 'style.modeCenterBlur',
  center_black: 'style.modeCenterBlack',
  original: 'style.modeOriginal'
} as const;

type ReframeLabelKey = (typeof REFRAME_LABEL_KEYS)[keyof typeof REFRAME_LABEL_KEYS];

function getReframeModeKey(mode?: string): ReframeLabelKey {
  const norm = (mode || '').trim().toLowerCase() as keyof typeof REFRAME_LABEL_KEYS;
  return REFRAME_LABEL_KEYS[norm] ?? 'style.modeSpeaker';
}

export function ClipsScreen() {
  const { t } = useTranslation();
  const lang = useStudioStore((s) => s.lang);
  const clips = useStudioStore((s) => s.clips);
  const projects = useStudioStore((s) => s.projects);
  const replizAccounts = useStudioStore((s) => s.replizAccounts);
  const runtime = useStudioStore((s) => s.runtime);
  const outputFolder = useStudioStore((s) => s.renderConfig.outputFolder);
  const onboarding = useStudioStore((s) => s.onboarding);
  const cf = useStudioStore((s) => s.clipFilter);
  const drawerId = useStudioStore((s) => s.clipDrawerId);

  const patchClipFilter = useStudioStore((s) => s.patchClipFilter);
  const toggleClipSelected = useStudioStore((s) => s.toggleClipSelected);
  const setClipDrawerId = useStudioStore((s) => s.setClipDrawerId);
  const updateClip = useStudioStore((s) => s.updateClip);
  const removeClip = useStudioStore((s) => s.removeClip);
  const toggleClipAccount = useStudioStore((s) => s.toggleClipAccount);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [scheduleDt, setScheduleDt] = useState(defaultScheduleDateTime);
  const [mediaUrlInput, setMediaUrlInput] = useState('');
  const [publishingClipId, setPublishingClipId] = useState<string | null>(null);

  useEffect(() => {
    setMediaUrlInput('');
  }, [drawerId]);

  const s3Ready = Boolean(
    runtime.hasS3Credentials && runtime.s3EndpointUrl.trim() && runtime.s3Bucket.trim()
  );

  const list = clips.filter((c) => {
    if (cf.project !== 'all' && c.projectId !== cf.project) return false;
    if (cf.status !== 'all' && c.status !== cf.status) return false;
    return true;
  });

  const activeClip = clips.find((c) => c.id === drawerId) ?? null;

  const statusChips: { id: 'all' | ClipStatus; label: string }[] = [
    { id: 'all', label: t('clips.statusAll') },
    { id: 'rendered', label: t('clips.statusRendered') },
    { id: 'scheduled', label: t('clips.statusScheduled') },
    { id: 'posted', label: t('clips.statusPosted') }
  ];

  const activeVideoUrl = activeClip?.outputPath ? studioApi.toAssetUrl(activeClip.outputPath) : '';

  async function handlePublishClip(mode: 'now' | 'schedule') {
    if (!activeClip || publishingClipId !== null) return;
    const targetClipId = activeClip.id;
    const manualUrl = mediaUrlInput.trim();
    const canUploadLocal = Boolean(!manualUrl && s3Ready && activeClip.outputPath);

    if (studioApi.isTauriRuntime() && activeClip.accounts.length > 0) {
      if (!manualUrl && !canUploadLocal) {
        pushToast(t('clips.needUrlOrS3Toast'), 'info');
        return;
      }
      setPublishingClipId(targetClipId);
      try {
        if (canUploadLocal) {
          pushToast(t('clips.s3UploadingToast'), 'info');
        }
        const iso =
          mode === 'now'
            ? new Date().toISOString()
            : scheduleDt
            ? new Date(scheduleDt).toISOString()
            : new Date().toISOString();
        const res = await studioApi.scheduleReplizPost({
          accountIds: activeClip.accounts,
          title: activeClip.title,
          description: activeClip.socialDesc,
          videoUrl: manualUrl || undefined,
          localFilePath: canUploadLocal ? activeClip.outputPath : undefined,
          scheduleIso: iso
        });
        const ok = res.filter((r) => r.success).length;
        pushToast(
          t('clips.replizScheduled', { ok, total: res.length }),
          ok > 0 ? 'success' : 'danger'
        );
        if (ok === 0) return;
      } catch (err) {
        pushToast(String(err), 'danger');
        return;
      } finally {
        setPublishingClipId(null);
      }
    } else {
      pushToast(t(mode === 'now' ? 'clips.markedPosted' : 'clips.markedScheduled'), 'success');
    }

    updateClip(targetClipId, { status: mode === 'now' ? 'posted' : 'scheduled' });
    if (useStudioStore.getState().clipDrawerId === targetClipId) {
      setClipDrawerId(null);
    }
  }

  return (
    <div className="page-scroll">
      <div className="page-container flex flex-col gap-5">
        <div className="flex items-end justify-between gap-4 flex-wrap">
          <div>
            <h1 className="h1">{t('clips.title')}</h1>
            <p className="muted mt-1 mb-0" style={{ fontSize: 13.5 }}>
              {t('clips.subtitle')}
            </p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {cf.selectedIds.length > 0 && (
              <>
                <span className="badge badge-accent">
                  {cf.selectedIds.length} {t('clips.bulkSelected')}
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={async () => {
                    const selectedPaths = clips
                      .filter((c) => cf.selectedIds.includes(c.id) && c.outputPath)
                      .map((c) => c.outputPath as string);
                    if (selectedPaths.length === 0) {
                      pushToast(t('clips.noOutputFiles'), 'info');
                      return;
                    }
                    const zipDest = await studioApi.pickZipSavePath('LarcClipper_Selected.zip');
                    if (!zipDest) return;
                    try {
                      const outZip = await studioApi.exportBatchZip(selectedPaths, zipDest);
                      pushToast(t('render.zipCreated', { path: outZip }), 'success');
                    } catch (err) {
                      pushToast(String(err), 'danger');
                    }
                  }}
                >
                  <Download size={14} />
                  {t('clips.bulkZip')}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-pill"
                  onClick={() => navigate('calendar')}
                >
                  <Calendar size={14} />
                  {t('clips.bulkSchedule')}
                </button>
              </>
            )}

            <select
              className="select select-sm"
              style={{ width: 220, borderRadius: 999 }}
              value={cf.project}
              onChange={(e) => patchClipFilter({ project: e.target.value })}
            >
              <option value="all">{t('clips.allProjects')}</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3">
          <div className="chip-row">
            {statusChips.map((st) => (
              <button
                key={st.id}
                type="button"
                className={`chip${cf.status === st.id ? ' is-active' : ''}`}
                onClick={() => patchClipFilter({ status: st.id })}
              >
                {st.label}
              </button>
            ))}
          </div>
          <span className="subtle" style={{ fontSize: 12 }}>
            {list.length} clips
          </span>
        </div>

        {list.length === 0 ? (
          <div className="state-box">
            <div className="state-icon">
              <Film size={22} />
            </div>
            <strong>{t('clips.emptyTitle')}</strong>
            <span className="muted" style={{ fontSize: 12.5 }}>
              {t('clips.emptyDesc')}
            </span>
            <button type="button" className="btn btn-primary btn-sm btn-pill" onClick={() => navigate('create')}>
              {t('create.title')}
            </button>
          </div>
        ) : (
          <div className="clips-poster-grid">
            {list.map((c) => {
              const stCls =
                c.status === 'posted' ? 'badge-success' : c.status === 'scheduled' ? 'badge-info' : '';
              const stLabel =
                c.status === 'posted'
                  ? t('clips.statusPosted')
                  : c.status === 'scheduled'
                  ? t('clips.statusScheduled')
                  : t('clips.statusRendered');
              const checked = cf.selectedIds.includes(c.id);
              return (
                <article key={c.id} className="clip-poster-item">
                  <div className="clip-poster-frame" onClick={() => setClipDrawerId(c.id)}>
                    {c.thumb ? (
                      <img src={c.thumb} style={{ objectPosition: c.cropPos }} alt={c.title} />
                    ) : (
                      <div className="flex items-center justify-center w-full h-full muted">
                        <Film size={24} />
                      </div>
                    )}
                    {!c.thumb && (
                      <>
                        <div className="poster-mini-hook">
                          <span>{shortWords(c.title, 26)}</span>
                        </div>
                        {c.sampleCap && <div className="poster-mini-cap">{c.sampleCap}</div>}
                      </>
                    )}
                    <span className="thumb-duration">{c.duration}</span>
                    <input
                      type="checkbox"
                      className="checkbox"
                      checked={checked}
                      style={{ position: 'absolute', top: 10, right: 10 }}
                      aria-label={`Select ${c.title}`}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleClipSelected(c.id)}
                    />
                  </div>
                  <div className="flex flex-col gap-0.5 min-w-0">
                    <div
                      className="font-semibold truncate cursor-pointer"
                      style={{ fontSize: 13.5, lineHeight: 1.35 }}
                      onClick={() => setClipDrawerId(c.id)}
                    >
                      {c.title}
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="subtle" style={{ fontSize: 11.5 }}>
                        {t(getReframeModeKey(c.reframeMode))}
                      </span>
                      <span className={`badge ${stCls}`} style={{ height: 19, fontSize: 10 }}>
                        {stLabel}
                      </span>
                    </div>
                    <div className="subtle truncate" style={{ fontSize: 11 }}>
                      <span className="mono">#{c.id.slice(-8).toUpperCase()}</span> · {c.project}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Wide Publishing & Real MP4 Playback Drawer */}
      <Dialog.Root open={Boolean(activeClip)} onOpenChange={(o) => !o && setClipDrawerId(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="scrim" />
          {activeClip && (
            <Dialog.Content className="drawer drawer-lg" aria-describedby={undefined}>
              <div className="drawer-header">
                <Dialog.Title className="h3">{t('clips.drawerTitle')}</Dialog.Title>
                <Dialog.Close asChild>
                  <button type="button" className="btn btn-ghost btn-icon" aria-label="Close">
                    <X className="lc-icon" />
                  </button>
                </Dialog.Close>
              </div>

              <div className="drawer-body flex flex-col gap-5">
                <div className="flex gap-4 items-center card-sub">
                  <div
                    style={{
                      width: 150,
                      aspectRatio: '9 / 16',
                      borderRadius: 12,
                      overflow: 'hidden',
                      flexShrink: 0,
                      background: '#000',
                      position: 'relative'
                    }}
                  >
                    {activeVideoUrl ? (
                      <video
                        key={activeVideoUrl}
                        src={activeVideoUrl}
                        controls
                        playsInline
                        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      />
                    ) : activeClip.thumb ? (
                      <img
                        src={activeClip.thumb}
                        style={{
                          width: '100%',
                          height: '100%',
                          objectFit: 'cover',
                          objectPosition: activeClip.cropPos
                        }}
                        alt=""
                      />
                    ) : (
                      <div className="flex items-center justify-center w-full h-full muted">
                        <Film size={20} />
                      </div>
                    )}
                  </div>
                  <div className="flex flex-col gap-2 min-w-0 flex-1">
                    <strong style={{ fontSize: 15, lineHeight: 1.3 }}>{activeClip.title}</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {activeClip.project}
                    </span>
                    <div className="flex gap-2 flex-wrap">
                      <span className="badge mono">{activeClip.duration}</span>
                      <span className="badge badge-success">MP4</span>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-pill"
                        style={{ height: 23, padding: '0 8px' }}
                        onClick={() => void studioApi.openFolder(activeClip.outputPath || outputFolder)}
                      >
                        <Folder size={13} />
                        {t('common.openFolder')}
                      </button>
                      {activeClip.clipDir && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm btn-pill"
                          style={{ height: 23, padding: '0 8px', color: 'var(--danger)' }}
                          onClick={async () => {
                            if (activeClip.clipDir) {
                              await studioApi.deleteClip(activeClip.clipDir);
                            }
                            removeClip(activeClip.id);
                            setClipDrawerId(null);
                            pushToast(t('clips.deletedToast'), 'info');
                          }}
                        >
                          <Trash2 size={13} />
                          {t('clips.deleteClip')}
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="card flex flex-col gap-3" style={{ padding: 16 }}>
                  <div className="flex items-center justify-between gap-2">
                    <strong style={{ fontSize: 13.5 }}>{t('clips.aiSocialTitle')}</strong>
                    <button
                      type="button"
                      className="btn btn-outline btn-sm btn-pill"
                      onClick={async () => {
                        try {
                          const res = await studioApi.generateSocialCopy(activeClip.title, lang, {
                            description: activeClip.socialDesc,
                            transcriptExcerpt: activeClip.transcriptExcerpt,
                            baseUrl: onboarding.baseUrl,
                            model: onboarding.model,
                            apiKey: onboarding.apiKey || undefined
                          });
                          updateClip(activeClip.id, {
                            title: res.title || activeClip.title,
                            socialDesc: res.description
                          });
                          pushToast(t('clips.aiGeneratedToast'), 'success');
                        } catch (err) {
                          pushToast(String(err), 'danger');
                        }
                      }}
                    >
                      <Sparkles size={13} />
                      {t('clips.aiGenerate')}
                    </button>
                  </div>

                  <div className="field">
                    <div className="field-label">
                      <span>{t('clips.postTitle')}</span>
                      <span className="mono subtle">
                        {activeClip.title.length} {t('clips.chars')}
                      </span>
                    </div>
                    <input
                      className="input"
                      value={activeClip.title}
                      onChange={(e) => updateClip(activeClip.id, { title: e.target.value })}
                    />
                  </div>

                  <div className="field">
                    <div className="field-label">
                      <span>{t('clips.postDesc')}</span>
                      <span className="mono subtle">
                        {activeClip.socialDesc.length} {t('clips.chars')}
                      </span>
                    </div>
                    <textarea
                      className="textarea"
                      value={activeClip.socialDesc}
                      onChange={(e) => updateClip(activeClip.id, { socialDesc: e.target.value })}
                    />
                  </div>
                </div>

                <div className="card flex flex-col gap-3" style={{ padding: 16 }}>
                  <strong style={{ fontSize: 13.5 }}>{t('clips.replizAccounts')}</strong>
                  {replizAccounts.length === 0 ? (
                    <div className="card-sub flex items-center justify-between gap-2">
                      <span className="muted" style={{ fontSize: 12 }}>
                        {t('clips.noReplizAccounts')}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={() => {
                          setClipDrawerId(null);
                          navigate('settings', 'repliz');
                        }}
                      >
                        {t('nav.settings')}
                      </button>
                    </div>
                  ) : (
                    <div className="repliz-grid-2x2">
                      {replizAccounts.map((acc) => {
                        const on = activeClip.accounts.includes(acc.id);
                        return (
                          <label key={acc.id} className={`repliz-acc-card${on ? ' is-on' : ''}`}>
                            <div className="min-w-0">
                              <div className="font-semibold truncate" style={{ fontSize: 12.5 }}>
                                {acc.name}
                              </div>
                              <div className="subtle truncate" style={{ fontSize: 11 }}>
                                {acc.handle}
                              </div>
                            </div>
                            <input
                              type="checkbox"
                              className="checkbox"
                              checked={on}
                              onChange={() => toggleClipAccount(activeClip.id, acc.id)}
                            />
                          </label>
                        );
                      })}
                    </div>
                  )}
                  {s3Ready && activeClip.outputPath ? (
                    <div className="card-sub flex items-center gap-2" style={{ fontSize: 12 }}>
                      <span className="badge badge-success shrink-0">
                        <Cloud size={11} />
                        {t('settings.s3ReadyBadge')}
                      </span>
                      <span className="muted">{t('clips.s3AutoUploadReady')}</span>
                    </div>
                  ) : (
                    <div className="card-sub flex items-center justify-between gap-2" style={{ fontSize: 12 }}>
                      <span className="muted">{t('clips.s3AutoUploadHint')}</span>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-pill shrink-0"
                        onClick={() => {
                          setClipDrawerId(null);
                          navigate('settings', 'repliz');
                        }}
                      >
                        {t('calendar.configureS3Btn')}
                      </button>
                    </div>
                  )}
                  <div className="field">
                    <label className="field-label" htmlFor="cd-media-url">
                      {s3Ready && activeClip.outputPath
                        ? t('clips.mediaUrlOptionalLabel')
                        : t('clips.mediaUrlLabel')}
                    </label>
                    <input
                      id="cd-media-url"
                      className="input mono"
                      placeholder={
                        s3Ready && activeClip.outputPath
                          ? t('clips.mediaUrlAutoPh')
                          : t('clips.mediaUrlPh')
                      }
                      value={mediaUrlInput}
                      onChange={(e) => setMediaUrlInput(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="cd-dt">
                      {t('clips.scheduleDateTime')}
                    </label>
                    <input
                      id="cd-dt"
                      type="datetime-local"
                      className="input mono"
                      value={scheduleDt}
                      onChange={(e) => setScheduleDt(e.target.value)}
                    />
                  </div>
                </div>
              </div>

              <div className="drawer-footer">
                <button
                  type="button"
                  className="btn btn-secondary btn-pill"
                  disabled={publishingClipId !== null}
                  onClick={() => void handlePublishClip('now')}
                >
                  <Send size={14} />
                  {publishingClipId !== null ? t('clips.publishingBtn') : t('clips.postNow')}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  disabled={publishingClipId !== null}
                  onClick={() => void handlePublishClip('schedule')}
                >
                  <Calendar size={14} />
                  {publishingClipId !== null ? t('clips.publishingBtn') : t('clips.scheduleBtn')}
                </button>
              </div>
            </Dialog.Content>
          )}
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
