import { useState } from 'react';
import { Download, Folder, FolderOpen, RefreshCw, RotateCcw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

const MANAGED_DEPS = [
  { id: 'yt-dlp', label: 'yt-dlp', descKey: 'settings.deps.ytdlp' },
  { id: 'ffmpeg', label: 'ffmpeg + ffprobe', descKey: 'settings.deps.ffmpeg' },
  { id: 'deno', label: 'deno', descKey: 'settings.deps.deno' },
  { id: 'face_landmarker', label: 'MediaPipe Face Landmarker', descKey: 'settings.deps.faceLandmarker' }
] as const;

export function DependenciesManager({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation();
  const runtime = useStudioStore((s) => s.runtime);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [busyDep, setBusyDep] = useState<string | null>(null);
  const [busyAll, setBusyAll] = useState(false);

  const refreshDiagnostics = async (notify = false) => {
    const [engines, gpuReport, binariesDir] = await Promise.all([
      studioApi.probeEngines(),
      studioApi.detectGpuReport(),
      studioApi.getBinariesDir()
    ]);
    setRuntimeSnapshot({
      engines,
      gpuReport,
      gpuEncoders: gpuReport?.encoders ?? [],
      binariesDir
    });
    if (notify) {
      const ready = engines.filter((e) => e.available).length;
      pushToast(
        engines.length
          ? t('settings.diagDoneToast', { ready, total: engines.length })
          : t('common.desktopRequired'),
        engines.length ? 'success' : 'info'
      );
    }
  };

  const handleDownloadOne = async (depId: string) => {
    setBusyDep(depId);
    try {
      const engines = await studioApi.downloadOrUpdateDependency(depId);
      const gpuReport = await studioApi.detectGpuReport();
      setRuntimeSnapshot({
        engines,
        gpuReport,
        gpuEncoders: gpuReport?.encoders ?? []
      });
      pushToast(t('settings.depUpdatedToast', { name: depId }), 'success');
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setBusyDep(null);
    }
  };

  const handleDownloadAll = async () => {
    setBusyAll(true);
    try {
      const engines = await studioApi.downloadAllDependencies();
      const gpuReport = await studioApi.detectGpuReport();
      setRuntimeSnapshot({
        engines,
        gpuReport,
        gpuEncoders: gpuReport?.encoders ?? []
      });
      pushToast(t('settings.depAllDoneToast'), 'success');
    } catch (err) {
      pushToast(String(err), 'danger');
      await refreshDiagnostics(false);
    } finally {
      setBusyAll(false);
    }
  };

  const handleChangeFolder = async () => {
    const picked = await studioApi.pickOutputFolder();
    if (!picked) return;
    try {
      const nextDir = await studioApi.setBinariesDir(picked);
      setRuntimeSnapshot({ binariesDir: nextDir });
      await refreshDiagnostics(false);
      pushToast(t('settings.binariesDirChanged', { path: nextDir }), 'success');
    } catch (err) {
      pushToast(String(err), 'danger');
    }
  };

  const handleResetFolder = async () => {
    try {
      const nextDir = await studioApi.resetBinariesDir();
      setRuntimeSnapshot({ binariesDir: nextDir });
      await refreshDiagnostics(false);
      pushToast(t('settings.binariesDirReset', { path: nextDir }), 'info');
    } catch (err) {
      pushToast(String(err), 'danger');
    }
  };

  return (
    <div className="flex flex-col gap-4">
      {!compact && (
        <p className="muted m-0" style={{ fontSize: 12.5, lineHeight: 1.5 }}>
          {t('settings.engineSubtitle')}
        </p>
      )}

      {runtime.binariesDir && (
        <div className="field">
          <span className="field-label">{t('settings.binariesFolderLabel')}</span>
          <div className="input-group">
            <input className="input input-sm mono" value={runtime.binariesDir} readOnly />
            {!compact && (
              <>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  disabled={busyAll || busyDep !== null}
                  onClick={() => void handleChangeFolder()}
                >
                  <FolderOpen size={13} />
                  {t('render.browse')}
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm btn-pill"
                  title={t('settings.resetDefaultDir')}
                  disabled={busyAll || busyDep !== null}
                  onClick={() => void handleResetFolder()}
                >
                  <RotateCcw size={13} />
                </button>
              </>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-pill"
              onClick={() => void studioApi.openFolder(runtime.binariesDir)}
            >
              <Folder size={13} />
              {t('common.openFolder')}
            </button>
          </div>
        </div>
      )}

      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            className="btn btn-primary btn-sm btn-pill"
            disabled={busyAll || busyDep !== null}
            onClick={() => void handleDownloadAll()}
          >
            <Download size={13} />
            {busyAll ? t('common.downloading') : t('settings.downloadAllBtn')}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm btn-pill"
            disabled={busyAll || busyDep !== null}
            onClick={() => void refreshDiagnostics(true)}
          >
            <RefreshCw size={13} />
            {t('common.rescan')}
          </button>
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>{t('settings.colBinary')}</th>
              <th>{t('settings.colVersion')}</th>
              <th>{t('settings.colStatus')}</th>
              <th>{t('settings.colAction')}</th>
            </tr>
          </thead>
          <tbody>
            {MANAGED_DEPS.map((dep) => {
              const st = runtime.engines.find((e) => e.name === dep.id);
              const ffprobeSt =
                dep.id === 'ffmpeg' ? runtime.engines.find((e) => e.name === 'ffprobe') : null;
              const prog = runtime.depProgress[dep.id];
              const isRunning =
                busyDep === dep.id ||
                (busyAll && prog && (prog.status === 'downloading' || prog.status === 'extracting'));
              const available =
                dep.id === 'ffmpeg'
                  ? Boolean(st?.available && (!ffprobeSt || ffprobeSt.available))
                  : Boolean(st?.available);

              return (
                <tr key={dep.id}>
                  <td>
                    <div className="font-semibold" style={{ fontSize: 13 }}>
                      {dep.label}
                    </div>
                    <div className="muted" style={{ fontSize: 11 }}>
                      {t(dep.descKey)}
                    </div>
                  </td>
                  <td style={{ maxWidth: 220 }}>
                    {isRunning && prog ? (
                      <div className="flex flex-col gap-1">
                        <div className="progress-track">
                          <div className="progress-fill" style={{ width: `${prog.progress}%` }} />
                        </div>
                        <span className="mono muted" style={{ fontSize: 10.5 }}>
                          {prog.message} ({prog.progress}%)
                        </span>
                      </div>
                    ) : (
                      <div className="flex flex-col gap-0.5">
                        <span className="mono truncate" style={{ fontSize: 11.5 }}>
                          {available ? st?.version || '—' : '—'}
                        </span>
                        {available && st?.source && st.source !== 'missing' && (
                          <span className="subtle mono" style={{ fontSize: 10 }}>
                            {st.source.toUpperCase()}
                          </span>
                        )}
                      </div>
                    )}
                  </td>
                  <td>
                    <span
                      className={`badge ${
                        isRunning
                          ? 'badge-accent'
                          : available
                          ? 'badge-success'
                          : 'badge-warning'
                      }`}
                    >
                      {isRunning
                        ? prog?.status === 'extracting'
                          ? t('common.extracting')
                          : `${prog?.progress ?? 0}%`
                        : available
                        ? t('common.ready')
                        : t('common.notInstalled')}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className={`btn btn-sm btn-pill ${available ? 'btn-secondary' : 'btn-primary'}`}
                      disabled={busyAll || busyDep !== null}
                      onClick={() => void handleDownloadOne(dep.id)}
                    >
                      {available ? <RefreshCw size={12} /> : <Download size={12} />}
                      {available ? t('common.update') : t('common.download')}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
