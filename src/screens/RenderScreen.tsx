import { useEffect, useState } from 'react';
import { Check, ChevronUp, Download, Film, Folder, Layers, RefreshCw, Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { WizardHeader } from '@/components/layout/WizardHeader';
import { fmtSec, sanitizeFilename } from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { EncoderId } from '@/types/domain';

export function RenderScreen() {
  const { t } = useTranslation();
  const rc = useStudioStore((s) => s.renderConfig);
  const createState = useStudioStore((s) => s.create);
  const session = useStudioStore((s) => s.session);
  const padBefore = useStudioStore((s) => s.clipPaddingBefore);
  const padAfter = useStudioStore((s) => s.clipPaddingAfter);
  const styleGlobal = useStudioStore((s) => s.styleGlobal);
  const styleOverrides = useStudioStore((s) => s.styleOverrides);
  const runtimeGpus = useStudioStore((s) => s.runtime.gpuEncoders);
  const runtimeGpuReport = useStudioStore((s) => s.runtime.gpuReport);
  const highlights = useStudioStore((s) => s.highlights);
  const queue = useStudioStore((s) => s.queue);
  const setRenderMode = useStudioStore((s) => s.setRenderMode);
  const setEncoder = useStudioStore((s) => s.setEncoder);
  const patchRenderConfig = useStudioStore((s) => s.patchRenderConfig);
  const moveSelectedHighlightUp = useStudioStore((s) => s.moveSelectedHighlightUp);
  const launchBatchRender = useStudioStore((s) => s.launchBatchRender);
  const finalizeBatchRender = useStudioStore((s) => s.finalizeBatchRender);
  const retryQueueJob = useStudioStore((s) => s.retryQueueJob);
  const cancelQueueJob = useStudioStore((s) => s.cancelQueueJob);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [detectingGpu, setDetectingGpu] = useState(false);

  const runGpuRedetect = async (notify = false) => {
    setDetectingGpu(true);
    setRuntimeSnapshot({ gpuReport: null, gpuEncoders: [] });
    try {
      const report = await studioApi.detectGpuReport();
      if (report) {
        setRuntimeSnapshot({ gpuReport: report, gpuEncoders: report.encoders });
        if (notify) {
          pushToast(
            report.hardwareReady
              ? t('settings.gpu.detectedToast', {
                  gpu: report.primaryGpu.name,
                  codec: report.recommendedCodec
                })
              : report.reason,
            report.hardwareReady ? 'success' : 'info'
          );
        }
      } else if (notify) {
        pushToast(t('common.desktopRequired'), 'info');
      }
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setDetectingGpu(false);
    }
  };

  useEffect(() => {
    if (!runtimeGpuReport && studioApi.isTauriRuntime()) {
      void runGpuRedetect(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selClips = highlights.filter((h) => h.selected);
  const totalSec = selClips.reduce((sum, h) => sum + (h.endSec - h.startSec), 0);

  const validEncoderIds = new Set<EncoderId>(['auto', 'nvenc', 'amf', 'qsv', 'videotoolbox', 'cpu']);
  const detectedEncoders: { id: EncoderId; name: string; sub: string; badge?: string }[] = detectingGpu
    ? []
    : runtimeGpus
        .filter((g) => validEncoderIds.has(g.id as EncoderId))
        .map((g) => ({
          id: g.id as EncoderId,
          name: g.name,
          sub: g.detail || g.ffmpegCodec,
          badge: g.detected ? t('render.detected') : t('settings.gpu.unavailable')
        }));

  const encoders: { id: EncoderId; name: string; sub: string; badge?: string }[] = [
    {
      id: 'auto',
      name: t('render.autoDetect'),
      sub: detectingGpu
        ? t('settings.gpu.detectingShort')
        : runtimeGpuReport?.hardwareReady
        ? `${runtimeGpuReport.primaryGpu.name} (${runtimeGpuReport.recommendedCodec})`
        : t('render.autoDetectSub'),
      badge: !detectingGpu && runtimeGpuReport?.hardwareReady ? runtimeGpuReport.recommendedLabel : undefined
    },
    ...detectedEncoders
  ];

  const baseTitle = selClips[0] ? sanitizeFilename(selClips[0].title, 26) : 'Clip_1';
  const sampleFile = `${rc.filePrefix}${baseTitle}${rc.fileSuffix}.mp4`;

  const startClipsRender = async (targets: typeof selClips) => {
    launchBatchRender(targets);
    pushToast(t('render.renderStarted'), 'info');
    try {
      const res = await studioApi.startBatchRender(targets, rc.encoder, {
        sessionDir: session.dir,
        sourceUrlOrPath:
          createState.sourceTab === 'local' && createState.localFileName
            ? createState.localFileName
            : createState.metadata?.url || createState.url,
        videoTitle: createState.metadata?.title || 'LarcClipper Session',
        channelName: createState.metadata?.channel || '',
        videoDuration: createState.metadata?.durationSec || 0,
        mode: targets.length > 1 ? rc.mode : 'separate',
        quality: rc.quality,
        filePrefix: rc.filePrefix,
        fileSuffix: rc.fileSuffix,
        outputFolder: rc.outputFolder,
        paddingBefore: padBefore,
        paddingAfter: padAfter,
        styleGlobal,
        styleOverrides
      });
      finalizeBatchRender(res.rendered, res.failed);
      if (res.rendered.length > 0) {
        pushToast(
          t('render.batchDoneToast', { ok: res.rendered.length, total: targets.length }),
          res.failed.length === 0 ? 'success' : 'info'
        );
      } else if (res.failed.length > 0) {
        pushToast(res.failed[0].error, 'danger');
      }
    } catch (err) {
      const msg = String(err);
      finalizeBatchRender(
        [],
        targets.map((h) => ({ id: h.id, title: h.title, error: msg }))
      );
      pushToast(msg, 'danger');
    }
  };

  const rightSlot = (
    <>
      <button
        type="button"
        className="btn btn-secondary btn-sm btn-pill"
        onClick={() => navigate('clips')}
      >
        <Film size={14} />
        {t('nav.clips')}
      </button>
      <button
        type="button"
        className="btn btn-primary btn-sm btn-pill"
        disabled={selClips.length === 0}
        onClick={() => void startClipsRender(selClips)}
      >
        <Sparkles size={14} />
        <span>
          {rc.mode === 'merge'
            ? t('render.startMergeRender', { n: selClips.length })
            : t('render.startRender', { n: selClips.length })}
        </span>
      </button>
    </>
  );

  return (
    <>
      <WizardHeader
        activeStep="render"
        backRoute="style"
        backLabel={t('stepper.step3')}
        rightSlot={rightSlot}
      />

      <div className="page-scroll">
        <div className="page-container render-grid">
          {/* Left Configuration Column */}
          <div className="flex flex-col gap-4">
            <div className="card flex flex-col gap-4">
              <h2 className="h3">{t('render.modeTitle')}</h2>
              <div className="flex flex-col gap-2">
                <button
                  type="button"
                  className={`choice-card${rc.mode === 'separate' ? ' is-active' : ''}`}
                  onClick={() => setRenderMode('separate')}
                >
                  <span className="choice-glyph">
                    <Film size={16} />
                  </span>
                  <span className="flex-1">
                    <strong style={{ fontSize: 13 }}>{t('render.modeSeparate')}</strong>
                    <span className="muted block" style={{ fontSize: 12 }}>
                      {t('render.modeSeparateDesc')}
                    </span>
                  </span>
                  <span className="choice-radio">{rc.mode === 'separate' && <Check size={11} />}</span>
                </button>

                <button
                  type="button"
                  className={`choice-card${rc.mode === 'merge' ? ' is-active' : ''}`}
                  onClick={() => setRenderMode('merge')}
                >
                  <span className="choice-glyph">
                    <Layers size={16} />
                  </span>
                  <span className="flex-1">
                    <strong style={{ fontSize: 13 }}>{t('render.modeMerge')}</strong>
                    <span className="muted block" style={{ fontSize: 12 }}>
                      {t('render.modeMergeDesc')}
                    </span>
                  </span>
                  <span className="choice-radio">{rc.mode === 'merge' && <Check size={11} />}</span>
                </button>
              </div>

              {rc.mode === 'merge' && selClips.length > 0 && (
                <div className="card-sub flex flex-col gap-2">
                  <div className="flex items-center justify-between">
                    <strong style={{ fontSize: 12 }}>{t('render.mergeOrderTitle')}</strong>
                    <span className="badge badge-accent mono">
                      {selClips.length} {t('render.segmentsUnit')} · {fmtSec(Math.round(totalSec))}
                    </span>
                  </div>
                  {selClips.map((cl, i) => (
                    <div
                      key={cl.id}
                      className="flex items-center justify-between gap-2"
                      style={{
                        padding: '6px 10px',
                        background: 'var(--surface)',
                        border: '1px solid var(--border)',
                        borderRadius: 8,
                        fontSize: 12
                      }}
                    >
                      <span className="truncate">
                        <strong className="mono">#{i + 1}</strong> {cl.title}
                      </span>
                      <div className="flex items-center gap-1">
                        <span className="mono muted">{Math.round(cl.endSec - cl.startSec)}s</span>
                        <button
                          type="button"
                          className="btn btn-ghost btn-icon-sm"
                          disabled={i === 0}
                          title="Move Up"
                          onClick={() => moveSelectedHighlightUp(cl.id)}
                        >
                          <ChevronUp size={14} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <div className="options-grid-2">
                <div className="field">
                  <label className="field-label" htmlFor="rc-prefix">
                    {t('render.prefixLabel')}
                  </label>
                  <input
                    id="rc-prefix"
                    className="input input-sm mono"
                    placeholder="Larc_"
                    value={rc.filePrefix}
                    onChange={(e) => patchRenderConfig({ filePrefix: e.target.value })}
                  />
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="rc-suffix">
                    {t('render.suffixLabel')}
                  </label>
                  <input
                    id="rc-suffix"
                    className="input input-sm mono"
                    placeholder="_1080p"
                    value={rc.fileSuffix}
                    onChange={(e) => patchRenderConfig({ fileSuffix: e.target.value })}
                  />
                </div>
              </div>

              <div className="card-sub flex items-center justify-between gap-3" style={{ fontSize: 12 }}>
                <span className="muted shrink-0">{t('render.previewName')}</span>
                <span className="mono truncate font-semibold">{sampleFile}</span>
              </div>
            </div>

            <div className="card flex flex-col gap-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h2 className="h3">{t('render.encoderTitle')}</h2>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  disabled={detectingGpu}
                  onClick={() => void runGpuRedetect(true)}
                >
                  <RefreshCw size={12} className={detectingGpu ? 'animate-spin' : undefined} />
                  {detectingGpu ? t('settings.gpu.detectingShort') : t('settings.gpu.redetectBtn')}
                </button>
              </div>
              <div className="encoder-grid">
                {encoders.map((en) => {
                  const on = rc.encoder === en.id;
                  const isUnavailable = en.badge === t('settings.gpu.unavailable');
                  return (
                    <button
                      key={en.id}
                      type="button"
                      className={`choice-card${on ? ' is-active' : ''}`}
                      style={{ padding: '9px 11px' }}
                      onClick={() => {
                        setEncoder(en.id);
                        void studioApi.dbSetSetting('gpu_acceleration_enabled', en.id === 'cpu' ? 'false' : 'true');
                      }}
                    >
                      <span className="flex-1 min-w-0">
                        <span className="flex items-center gap-2">
                          <strong style={{ fontSize: 12.5 }}>{en.name}</strong>
                          {en.badge && (
                            <span
                              className={`badge ${isUnavailable ? '' : 'badge-success'}`}
                              style={{ height: 18, fontSize: 10 }}
                            >
                              {en.badge}
                            </span>
                          )}
                        </span>
                        <span className="muted block mt-0.5" style={{ fontSize: 11 }}>
                          {en.sub}
                        </span>
                      </span>
                    </button>
                  );
                })}
              </div>
              {!detectingGpu && detectedEncoders.length === 0 && (
                <div className="subtle" style={{ fontSize: 11.5 }}>
                  {t('render.encodersEmptyHint')}
                </div>
              )}

              <div className="field">
                <span className="field-label">{t('render.outputFolder')}</span>
                <div className="input-group">
                  <input
                    className="input input-sm mono"
                    placeholder={t('render.outputFolderPh')}
                    value={rc.outputFolder}
                    readOnly
                  />
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm btn-pill"
                    onClick={async () => {
                      const picked = await studioApi.pickOutputFolder();
                      if (picked) {
                        patchRenderConfig({ outputFolder: picked });
                        void studioApi.dbSetSetting('output_folder', picked);
                        pushToast(t('render.outputFolderToast', { path: picked }), 'success');
                      }
                    }}
                  >
                    <Folder size={14} />
                    {t('render.browse')}
                  </button>
                </div>
              </div>
            </div>
          </div>

          {/* Right Live Background Queue Table */}
          <div className="card flex flex-col gap-4 min-w-0">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <h2 className="h3">{t('render.queueTitle')}</h2>
              <button
                type="button"
                className="btn btn-secondary btn-sm btn-pill"
                disabled={queue.filter((q) => q.status === 'done' && q.outputPath).length === 0}
                onClick={async () => {
                  const donePaths = queue
                    .filter((q) => q.status === 'done' && q.outputPath)
                    .map((q) => q.outputPath as string);
                  if (donePaths.length === 0) return;
                  const zipDest = await studioApi.pickZipSavePath('LarcClipper_Batch.zip');
                  if (!zipDest) return;
                  try {
                    const outZip = await studioApi.exportBatchZip(donePaths, zipDest);
                    pushToast(t('render.zipCreated', { path: outZip }), 'success');
                  } catch (err) {
                    pushToast(String(err), 'danger');
                  }
                }}
              >
                <Download size={14} />
                {t('render.dlZip')}
              </button>
            </div>

            <div className="info-banner">{t('render.bgNote')}</div>

            {queue.length === 0 ? (
              <div className="state-box">
                <p className="muted text-sm m-0">{t('queueDrawer.empty')}</p>
              </div>
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>{t('render.colClip')}</th>
                      <th>{t('render.colStage')}</th>
                      <th>{t('render.colProgress')}</th>
                      <th>{t('render.colAction')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {queue.map((job) => {
                      const stBadge =
                        job.status === 'done'
                          ? 'badge-success'
                          : job.status === 'failed'
                          ? 'badge-danger'
                          : job.status === 'waiting'
                          ? ''
                          : 'badge-accent';
                      return (
                        <tr key={job.id}>
                          <td style={{ maxWidth: 165 }}>
                            <div className="font-semibold truncate" style={{ fontSize: 12.5 }}>
                              {job.title}
                            </div>
                            <div className="mono subtle" style={{ fontSize: 11 }}>
                              {job.encoder}
                            </div>
                          </td>
                          <td>
                            <span className={`badge ${stBadge}`} style={{ height: 20, fontSize: 10 }}>
                              {job.status.toUpperCase()}
                            </span>
                            <div className="muted mt-1" style={{ fontSize: 11, lineHeight: 1.35 }}>
                              {job.stage}
                            </div>
                          </td>
                          <td style={{ minWidth: 82 }}>
                            <div className="progress-track">
                              <div className="progress-fill" style={{ width: `${job.progress}%` }} />
                            </div>
                            <div className="mono muted mt-1" style={{ fontSize: 11 }}>
                              {job.progress}%
                            </div>
                          </td>
                          <td>
                            {job.status === 'failed' ? (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm btn-pill"
                                onClick={() => {
                                  const hl = highlights.find(
                                    (h) => h.id === job.highlightId || `j_${h.id}` === job.id
                                  );
                                  if (hl) {
                                    void startClipsRender([hl]);
                                  } else {
                                    retryQueueJob(job.id);
                                  }
                                }}
                              >
                                {t('render.retry')}
                              </button>
                            ) : job.status === 'done' ? (
                              <button
                                type="button"
                                className="btn btn-ghost btn-icon-sm"
                                aria-label={t('render.openFolder')}
                                onClick={async () => {
                                  await studioApi.openFolder(job.outputPath || rc.outputFolder);
                                }}
                              >
                                <Folder size={14} />
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm btn-pill"
                                onClick={() => {
                                  void studioApi.cancelRenderJob(job.id);
                                  cancelQueueJob(job.id);
                                }}
                              >
                                {t('render.cancel')}
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
