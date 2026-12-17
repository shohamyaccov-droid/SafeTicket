import { useCallback, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useDialogA11y } from '../hooks/useDialogA11y';
import { useBodyScrollLock } from '../hooks/useBodyScrollLock';
import './ConfirmDialog.css';

/**
 * Accessible Hebrew/RTL confirmation dialog — replaces window.confirm for destructive actions.
 * Escape / backdrop click / "ביטול" cancel; focus starts on the cancel button (safe default),
 * Tab is trapped, and focus returns to the trigger on close.
 */
export default function ConfirmDialog({
  open,
  title = 'אישור פעולה',
  message,
  confirmLabel = 'אישור',
  cancelLabel = 'ביטול',
  danger = false,
  onConfirm,
  onCancel,
}) {
  const titleId = useId();
  const messageId = useId();
  const dialogRef = useDialogA11y(open, onCancel);
  useBodyScrollLock(open);

  if (!open) return null;

  const dialog = (
    <div
      className="tt-confirm-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel?.();
      }}
    >
      <div
        ref={dialogRef}
        className="tt-confirm-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={message ? messageId : undefined}
        dir="rtl"
      >
        <h2 id={titleId} className="tt-confirm-title">
          {title}
        </h2>
        {message ? (
          <p id={messageId} className="tt-confirm-message">
            {message}
          </p>
        ) : null}
        <div className="tt-confirm-actions">
          <button type="button" className="tt-confirm-btn tt-confirm-btn--cancel" onClick={() => onCancel?.()}>
            {cancelLabel}
          </button>
          <button
            type="button"
            className={`tt-confirm-btn ${danger ? 'tt-confirm-btn--danger' : 'tt-confirm-btn--primary'}`}
            onClick={() => onConfirm?.()}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(dialog, document.body) : dialog;
}

/**
 * Promise-based helper: `const [confirm, confirmDialog] = useConfirmDialog();`
 * render `{confirmDialog}` once, then `if (!(await confirm({ message, danger: true }))) return;`
 */
export function useConfirmDialog() {
  const [state, setState] = useState(null);
  const resolverRef = useRef(null);

  const settle = useCallback((value) => {
    const resolve = resolverRef.current;
    resolverRef.current = null;
    setState(null);
    if (resolve) resolve(value);
  }, []);

  const confirm = useCallback((options = {}) => {
    // A second request while one is open cancels the first.
    if (resolverRef.current) resolverRef.current(false);
    return new Promise((resolve) => {
      resolverRef.current = resolve;
      setState(typeof options === 'string' ? { message: options } : options);
    });
  }, []);

  const element = (
    <ConfirmDialog
      open={state != null}
      {...(state || {})}
      onConfirm={() => settle(true)}
      onCancel={() => settle(false)}
    />
  );

  return [confirm, element];
}
