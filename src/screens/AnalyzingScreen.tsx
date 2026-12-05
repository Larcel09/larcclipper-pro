import { useEffect, useState } from 'react';
import { Check, Clock, Sparkles, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function AnalyzingScreen() {
  const { t } = useTranslation();
  const an = useStudioStore((s) => s.analyzing);
  const toggleAnalyzingLog = useStudioStore((s) => s.toggleAnalyzingLog);
  const navigate = useStudioStore((s) => s.navigate);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setElapsed((s) => s + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  const steps = t('analyzing.steps', { returnObjects: true }) as string[];

  return (
    <div className="page-scroll">
      <div className="analyzing-center">
        <div className="card flex flex-col gap-5">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h1 className="h2">{t('analyzing.title')}</h1>
              <p className="muted mt-1.5 mb-0" style={{ fontSize: 13 }}>
                {t('analyzing.subtitle')}
              </p>
            </div>
            <span className="badge badge-accent mono">{an.progress}%</span>
          </div>

          <div className="flex flex-col gap-2">
            <div className="flex items-center justify-between text-xs muted">
              <span>{t('analyzing.overall')}</span>
              <span className="mono">
                {t('analyzing.elapsed')}: {elapsed}s
              </span>
            </div>
            <div className="progress-track" style={{ height: 8 }}>
              <div className="progress-fill" style={{ width: `${an.progress}%` }} />
            </div>
          </div>

          <div className="pipeline-steps">
            {steps.map((label, idx) => {
              const isDone = idx < an.activeStep;
              const isRun = idx === an.activeStep;
              return (
                <div
                  key={label}
                  className={`pipeline-row${isDone ? ' is-done' : isRun ? ' is-running' : ''}`}
                >
                  <div className="pipeline-icon">
                    {isDone ? (
                      <Check size={14} />
                    ) : isRun ? (
                      <Sparkles size={14} />
                    ) : (
                      <Clock size={14} />
                    )}
                  </div>
                  <div className="flex-1 text-sm font-semibold">{label}</div>
                  <span className="mono subtle" style={{ fontSize: 11.5 }}>
                    {isDone ? '100%' : isRun ? t('common.processing') : t('common.queued')}
                  </span>
                </div>
              );
            })}
          </div>

          <div className="flex items-center justify-between">
            <button
              type="button"
              className="btn btn-ghost btn-sm btn-pill"
              onClick={toggleAnalyzingLog}
            >
              {an.showLog ? t('analyzing.hideLog') : t('analyzing.showLog')}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-pill"
              onClick={() => {
                void studioApi.cancelAnalysis();
                navigate('create');
              }}
            >
              <X size={14} />
              {t('analyzing.cancel')}
            </button>
          </div>

          {an.showLog && (
            <pre className="tech-log m-0">
              {an.logs.length > 0 ? an.logs.join('\n') : t('analyzing.waitingLog')}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
