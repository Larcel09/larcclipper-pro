import { AlertTriangle, Bell, Check, X } from 'lucide-react';
import { useStudioStore } from '@/store/useStudioStore';

export function ToastStack() {
  const toasts = useStudioStore((s) => s.toasts);
  const dismissToast = useStudioStore((s) => s.dismissToast);

  return (
    <div className="toast-stack" aria-live="polite">
      {toasts.map((toast) => (
        <div key={toast.id} className="toast">
          <span
            style={{
              color:
                toast.kind === 'success'
                  ? 'var(--success-text)'
                  : toast.kind === 'danger'
                  ? 'var(--danger)'
                  : 'var(--accent-text)'
            }}
          >
            {toast.kind === 'success' ? (
              <Check className="lc-icon" />
            ) : toast.kind === 'danger' ? (
              <AlertTriangle className="lc-icon" />
            ) : (
              <Bell className="lc-icon" />
            )}
          </span>
          <div className="flex-1 text-sm">{toast.message}</div>
          <button
            type="button"
            className="btn btn-ghost btn-icon-sm"
            aria-label="Close toast"
            onClick={() => dismissToast(toast.id)}
          >
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}
