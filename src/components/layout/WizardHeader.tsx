import type { ReactNode } from 'react';
import { ArrowLeft, Check } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useStudioStore } from '@/store/useStudioStore';
import type { AppRoute } from '@/types/domain';

interface WizardHeaderProps {
  activeStep: 'create' | 'highlights' | 'style' | 'render';
  backRoute: AppRoute;
  backLabel: string;
  rightSlot?: ReactNode;
}

export function WizardHeader({ activeStep, backRoute, backLabel, rightSlot }: WizardHeaderProps) {
  const { t } = useTranslation();
  const metadata = useStudioStore((s) => s.create.metadata);
  const localFileName = useStudioStore((s) => s.create.localFileName);
  const navigate = useStudioStore((s) => s.navigate);

  const steps: { id: 'create' | 'highlights' | 'style' | 'render'; num: number; label: string }[] = [
    { id: 'create', num: 1, label: t('stepper.step1') },
    { id: 'highlights', num: 2, label: t('stepper.step2') },
    { id: 'style', num: 3, label: t('stepper.step3') },
    { id: 'render', num: 4, label: t('stepper.step4') }
  ];

  const activeIdx = steps.findIndex((s) => s.id === activeStep);
  const projectTitle = metadata?.title || localFileName || t('create.title');

  return (
    <div className="editor-topbar">
      <div className="editor-crumb">
        <button
          type="button"
          className="btn btn-ghost btn-sm btn-pill"
          onClick={() => navigate(backRoute)}
        >
          <ArrowLeft size={14} />
          <span>{backLabel}</span>
        </button>
        <span className="subtle" aria-hidden="true">
          /
        </span>
        <span className="editor-crumb-title" title={projectTitle}>
          {projectTitle}
        </span>
      </div>

      <div className="inline-steps" role="navigation" aria-label="Wizard Steps">
        {steps.map((s, idx) => {
          const isDone = idx < activeIdx;
          const isActive = idx === activeIdx;
          return (
            <button
              key={s.id}
              type="button"
              className={`inline-step${isActive ? ' is-active' : isDone ? ' is-done' : ''}`}
              onClick={() => navigate(s.id)}
            >
              <span className="inline-step-dot">
                {isDone ? <Check size={11} /> : s.num}
              </span>
              <span>{s.label}</span>
            </button>
          );
        })}
      </div>

      <div className="editor-topbar-actions">{rightSlot}</div>
    </div>
  );
}
