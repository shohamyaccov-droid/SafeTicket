import { render, screen, fireEvent } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { useDialogA11y } from './useDialogA11y';

function Dialog({ onClose }) {
  const ref = useDialogA11y(true, onClose);
  return (
    <div ref={ref} role="dialog" aria-label="דיאלוג">
      <button type="button">ראשון</button>
      <button type="button">אחרון</button>
    </div>
  );
}

function Host({ onClose = () => {} }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>פתח</button>
      {open ? <Dialog onClose={() => { onClose(); setOpen(false); }} /> : null}
    </>
  );
}

describe('useDialogA11y', () => {
  it('moves focus in, closes on Escape and restores focus', () => {
    const onClose = vi.fn();
    render(<Host onClose={onClose} />);
    const opener = screen.getByText('פתח');
    opener.focus();
    fireEvent.click(opener);
    expect(document.activeElement).toBe(screen.getByText('ראשון'));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it('traps Tab inside the dialog', () => {
    render(<Host />);
    fireEvent.click(screen.getByText('פתח'));
    const first = screen.getByText('ראשון');
    const last = screen.getByText('אחרון');
    last.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
  });
});
