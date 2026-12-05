import { useEffect, useState } from 'react';
import { Cpu, RefreshCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function GpuAccelerationCard() {
  const { t } = useTranslation();
  const gpuEnabled = useStudioStore((s) => s.gpuAccelerationEnabled);
  const gpuReport = useStudioStore((s) => s.runtime.gpuReport);
  const setGpuAccelerationEnabled = useStudioStore((s) => s.setGpuAccelerationEnabled);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [detecting, setDetecting] = useState(false);

  const runDetect = async (notify = false) => {
    setDetecting(true);
    setRuntimeSnapshot({ gpuReport: null, gpuEncoders: [] });
    try {
      const report = await studioApi.detectGpuReport();
      if (report) {
        setRuntimeSnapshot({
          gpuReport: report,
          gpuEncoders: report.encoders
        });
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
      setDetecting(false);
    }
  };

  useEffect(() => {
    if (!gpuReport && studioApi.isTauriRuntime()) {
      void runDetect(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hardwareReady = gpuReport?.hardwareReady ?? false;
  const gpuOn = gpuEnabled && hardwareReady;

  const handleToggle = async (next: boolean) => {
    setGpuAccelerationEnabled(next);
    void studioApi.dbSetSetting('gpu_acceleration_enabled', next ? 'true' : 'false');
    pushToast(next ? t('settings.gpu.enabledToast') : t('settings.gpu.disabledToast'), 'success');
  };

  const gpuStatusLine = detecting
    ? t('settings.gpu.detecting')
    : !gpuReport
    ? t('settings.gpu.notChecked')
    : gpuReport.primaryGpu.available
    ? t('settings.gpu.detectedGpu', {
        name: gpuReport.allGpus.map((g) => g.name).join(' · ')
      })
    : t('settings.gpu.noGpu');

  const activeEncoderLine = gpuOn && gpuReport
    ? `${gpuReport.recommendedCodec} (${gpuReport.recommendedLabel})`
    : t('settings.gpu.cpuFallback');

  return (
    <div className="card flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2">
          <Cpu size={17} style={{ color: 'var(--accent-text)' }} />
          <h2 className="h3">{t('settings.gpu.title')}</h2>
        </div>
        <span
          className={`badge ${
            detecting ? 'badge-accent' : gpuOn ? 'badge-success' : 'badge-warning'
          }`}
        >
          {detecting
            ? t('settings.gpu.detectingShort')
            : gpuOn
            ? gpuReport?.recommendedCodec
            : 'CPU (libx264)'}
        </span>
      </div>

      <label className="switch-row card-sub" style={{ cursor: hardwareReady ? 'pointer' : 'not-allowed' }}>
        <div className="flex flex-col gap-0.5 pr-3">
          <strong style={{ fontSize: 13 }}>{t('settings.gpu.toggleTitle')}</strong>
          <span className="muted" style={{ fontSize: 12, lineHeight: 1.45 }}>
            {t('settings.gpu.toggleDesc')}
          </span>
        </div>
        <input
          type="checkbox"
          className="switch-input"
          checked={gpuOn}
          disabled={!hardwareReady || detecting}
          onChange={(e) => void handleToggle(e.target.checked)}
        />
        <span className="switch-track" />
      </label>

      <div
        className="flex items-center justify-between gap-3 flex-wrap pt-2"
        style={{ borderTop: '1px solid var(--border-subtle)' }}
      >
        <div className="flex flex-col gap-1 min-w-0 flex-1" style={{ fontSize: 12 }}>
          <div className="font-medium">{gpuStatusLine}</div>
          <div className="muted">
            {t('settings.gpu.usingLabel', { encoder: activeEncoderLine })}
          </div>
          {gpuReport?.reason && (
            <div className="subtle" style={{ fontSize: 11.5, lineHeight: 1.4 }}>
              {gpuReport.reason}
            </div>
          )}
        </div>

        <button
          type="button"
          className="btn btn-secondary btn-sm btn-pill shrink-0"
          disabled={detecting}
          onClick={() => void runDetect(true)}
        >
          <RefreshCw size={13} className={detecting ? 'animate-spin' : undefined} />
          {detecting ? t('settings.gpu.detectingShort') : t('settings.gpu.redetectBtn')}
        </button>
      </div>

      {!detecting && gpuReport && gpuReport.encoders.length > 0 ? (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2 flex-wrap">
            {gpuReport.encoders.map((enc) => (
              <span
                key={enc.id}
                title={enc.detail}
                className={`badge ${enc.detected ? 'badge-success' : ''}`}
                style={{ fontSize: 11 }}
              >
                {enc.name} · {enc.detected ? t('common.ready') : t('settings.gpu.unavailable')}
              </span>
            ))}
          </div>
          {gpuReport.encoders
            .filter((enc) => !enc.detected && enc.id !== 'cpu' && enc.detail)
            .map((enc) => (
              <div key={`err_${enc.id}`} className="subtle" style={{ fontSize: 11.5, lineHeight: 1.4 }}>
                <strong>{enc.name}:</strong> {enc.detail}
              </div>
            ))}
        </div>
      ) : (
        !detecting && (
          <div className="subtle" style={{ fontSize: 11.5 }}>
            {t('settings.gpu.emptyListHint')}
          </div>
        )
      )}
    </div>
  );
}
