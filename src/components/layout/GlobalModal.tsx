import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useStudioStore } from '@/store/useStudioStore';

export function GlobalModal() {
  const { t } = useTranslation();
  const modal = useStudioStore((s) => s.modal);
  const closeModal = useStudioStore((s) => s.closeModal);

  return (
    <Dialog.Root open={Boolean(modal)} onOpenChange={(o) => !o && closeModal()}>
      <Dialog.Portal>
        <Dialog.Overlay className="scrim" />
        {modal && (
          <Dialog.Content className="modal" aria-describedby={undefined}>
            <div className="modal-header">
              <Dialog.Title className="h3">{modal.title}</Dialog.Title>
              <Dialog.Close asChild>
                <button type="button" className="btn btn-ghost btn-icon" aria-label={t('common.close')}>
                  <X className="lc-icon" />
                </button>
              </Dialog.Close>
            </div>
            <div className="modal-body">
              <p className="muted m-0 text-sm leading-relaxed">{modal.body}</p>
            </div>
            <div className="modal-footer">
              <button type="button" className="btn btn-secondary btn-pill" onClick={closeModal}>
                {modal.cancelLabel ?? t('common.cancel')}
              </button>
              <button
                type="button"
                className={`btn btn-pill ${modal.danger ? 'btn-danger' : 'btn-primary'}`}
                onClick={() => {
                  modal.onConfirm?.();
                  closeModal();
                }}
              >
                {modal.confirmLabel ?? t('common.confirm')}
              </button>
            </div>
          </Dialog.Content>
        )}
      </Dialog.Portal>
    </Dialog.Root>
  );
}
