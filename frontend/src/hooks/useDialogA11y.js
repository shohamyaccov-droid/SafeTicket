import { useEffect, useRef } from 'react';

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Basic dialog accessibility: Escape closes, focus moves into the dialog on open,
 * Tab is trapped inside, and focus returns to the previously focused element on close.
 * Attach the returned ref to the element with role="dialog".
 */
export function useDialogA11y(active, onClose) {
  const dialogRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!active) return undefined;
    const previous = document.activeElement;
    const getFocusable = () =>
      dialogRef.current
        ? Array.from(dialogRef.current.querySelectorAll(FOCUSABLE)).filter((el) => !el.hasAttribute('hidden'))
        : [];

    const node = dialogRef.current;
    if (node && !node.contains(document.activeElement)) {
      const [first] = getFocusable();
      if (first) {
        first.focus();
      } else {
        if (!node.hasAttribute('tabindex')) node.setAttribute('tabindex', '-1');
        node.focus();
      }
    }

    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        if (typeof onCloseRef.current === 'function') onCloseRef.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const items = getFocusable();
      if (!items.length) {
        e.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const current = document.activeElement;
      if (e.shiftKey && (current === first || !dialogRef.current?.contains(current))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (current === last || !dialogRef.current?.contains(current))) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (previous && typeof previous.focus === 'function' && document.contains(previous)) {
        previous.focus();
      }
    };
  }, [active]);

  return dialogRef;
}

export default useDialogA11y;
