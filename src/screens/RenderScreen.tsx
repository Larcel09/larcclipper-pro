import { useEffect, useState } from 'react';
import { Check, ChevronUp, Cpu, Download, Film, Folder, Layers, RefreshCw, Sparkles } from 'lucide-react';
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
  const gpuEnabled = useStudioStore((s) => s.gpuAccelerationEnabled);
  const highlights = useStudioStore((s) => s.highlights);
  const queue = useStudioStore((s) => s.queue);
  const setRenderMode = useStudioStore((s) => s.setRenderMode);
  const setEncoder = useStudioStore((s) => s.setEncoder);
  const setGpuAccelerationEnabled = useStudioStore((s) => s.setGpuAccelerationEnabled);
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

  const validHardwareIds = new Set<EncoderId>(['nvenc', 'amf', 'qsv', 'videotoolbox']);
  const hardwareReady = runtimeGpuReport?.hardwareReady ?? false;
  const readyHardwareEncoders = detectingGpu
    ? []
    : runtimeGpus.filter((g) => g.detected && g.id !== 'cpu' && validHardwareIds.has(g.id as EncoderId));
  const gpuOn = gpuEnabled && rc.encoder !== 'cpu' && hardwareReady;
  const selectedHw = readyHardwareEncoders.find((g) => g.id === rc.encoder);
  const effectiveEncoder: EncoderId = selectedHw ? (selectedHw.id as EncoderId) : 'auto';

  const handleGpuToggle = (next: boolean) => {
    setGpuAccelerationEnabled(next);
    void studioApi.dbSetSetting('gpu_acceleration_enabled', next ? 'true' : 'false');
    pushToast(next ? t('settings.gpu.enabledToast') : t('settings.gpu.disabledToast'), 'success');
  };

  const selectHardwareEncoder = (encoder: EncoderId) => {
    setEncoder(encoder);
    void studioApi.dbSetSetting('gpu_acceleration_enabled', encoder === 'cpu' ? 'false' : 'true');
  };

  const statusBadgeText = detectingGpu
    ? t('settings.gpu.detectingShort')
    : gpuOn && selectedHw
    ? selectedHw.name
    : gpuOn && runtimeGpuReport
    ? runtimeGpuReport.recommendedLabel
    : 'CPU (libx264)';

  const summaryLine = detectingGpu
    ? t('settings.gpu.detecting')
    : !runtimeGpuReport
    ? t('settings.gpu.notChecked')
    : gpuOn && selectedHw
    ? selectedHw.id === runtimeGpuReport.recommendedEncoderId
      ? `${runtimeGpuReport.primaryGpu.name} · ${selectedHw.ffmpegCodec}`
      : `${selectedHw.name} · ${selectedHw.ffmpegCodec}`
    : gpuOn
    ? `${runtimeGpuReport.primaryGpu.name} · ${runtimeGpuReport.recommendedCodec}`
    : hardwareReady
    ? t('settings.gpu.disabledLine')
    : runtimeGpuReport.reason || t('settings.gpu.noGpu');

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
                <div className="flex items-center gap-2 min-w-0">
                  <Cpu size={16} className="shrink-0" style={{ color: 'var(--accent-text)' }} />
                  <h2 className="h3 m-0">{t('render.encoderTitle')}</h2>
                  <span
                    className={`badge ${
                      detectingGpu ? 'badge-accent' : gpuOn ? 'badge-success' : ''
                    }`}
                  >
                    {statusBadgeText}
                  </span>
                </div>

                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill shrink-0"
                  disabled={detectingGpu}
                  onClick={() => void runGpuRedetect(true)}
                >
                  <RefreshCw size={12} className={detectingGpu ? 'animate-spin' : undefined} />
                  {detectingGpu ? t('settings.gpu.detectingShort') : t('settings.gpu.redetectBtn')}
                </button>
              </div>

              <label
                className="switch-row card-sub"
                style={{ cursor: hardwareReady && !detectingGpu ? 'pointer' : 'not-allowed' }}
              >
                <div className="flex flex-col gap-0.5 pr-3 min-w-0">
                  <strong style={{ fontSize: 13 }}>{t('settings.gpu.toggleTitle')}</strong>
                  <span className="muted truncate" style={{ fontSize: 12, lineHeight: 1.4 }} title={summaryLine}>
                    {summaryLine}
                  </span>
                </div>
                <input
                  type="checkbox"
                  className="switch-input"
                  checked={gpuOn}
                  disabled={!hardwareReady || detectingGpu}
                  onChange={(e) => handleGpuToggle(e.target.checked)}
                />
                <span className="switch-track" />
              </label>

              {gpuOn && readyHardwareEncoders.length > 1 && (
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span className="muted" style={{ fontSize: 12 }}>
                    {t('render.encoderChoiceLabel')}
                  </span>
                  <div className="chip-row">
                    <button
                      type="button"
                      className={`chip${effectiveEncoder === 'auto' ? ' is-active' : ''}`}
                      style={{ height: 28, padding: '0 11px' }}
                      onClick={() => selectHardwareEncoder('auto')}
                    >
                      {t('render.autoShort')}
                    </button>
                    {readyHardwareEncoders.map((enc) => (
                      <button
                        key={enc.id}
                        type="button"
                        className={`chip${effectiveEncoder === enc.id ? ' is-active' : ''}`}
                        style={{ height: 28, padding: '0 11px' }}
                        onClick={() => selectHardwareEncoder(enc.id as EncoderId)}
                      >
                        {enc.name}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="field mt-1">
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
