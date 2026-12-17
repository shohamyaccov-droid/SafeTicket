import { act, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ConfirmDialog, { useConfirmDialog } from './ConfirmDialog';
import { _resetBodyScrollLockForTests } from '../hooks/useBodyScrollLock';

afterEach(() => {
  _resetBodyScrollLockForTests();
});

describe('ConfirmDialog', () => {
  it('renders nothing when closed', () => {
    render(<ConfirmDialog open={false} message="למחוק?" />);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('is an accessible RTL modal with Hebrew defaults and focuses the cancel button first', () => {
    render(<ConfirmDialog open title="ביטול מכירה" message="האם לבטל?" onConfirm={() => {}} onCancel={() => {}} />);
    const dialog = screen.getByRole('alertdialog', { name: 'ביטול מכירה' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveAttribute('dir', 'rtl');
    expect(dialog).toHaveAccessibleDescription('האם לבטל?');
    const cancel = screen.getByRole('button', { name: 'ביטול' });
    expect(screen.getByRole('button', { name: 'אישור' })).toBeInTheDocument();
    expect(cancel).toHaveFocus();
  });

  it('calls onConfirm / onCancel from the buttons, Escape and backdrop', () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog open message="למחוק?" confirmLabel="מחק" danger onConfirm={onConfirm} onCancel={onCancel} />
    );
    const confirmBtn = screen.getByRole('button', { name: 'מחק' });
    expect(confirmBtn.className).toContain('tt-confirm-btn--danger');
    fireEvent.click(confirmBtn);
    expect(onConfirm).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onCancel).toHaveBeenCalledTimes(1);

    const overlay = document.querySelector('.tt-confirm-overlay');
    fireEvent.mouseDown(overlay);
    expect(onCancel).toHaveBeenCalledTimes(2);

    // Clicking inside the dialog must not count as a backdrop click.
    fireEvent.mouseDown(screen.getByRole('alertdialog'));
    expect(onCancel).toHaveBeenCalledTimes(2);
  });

  it('traps Tab focus inside the dialog', () => {
    render(<ConfirmDialog open message="?" onConfirm={() => {}} onCancel={() => {}} />);
    const cancel = screen.getByRole('button', { name: 'ביטול' });
    const ok = screen.getByRole('button', { name: 'אישור' });
    ok.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(cancel).toHaveFocus();
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(ok).toHaveFocus();
  });
});

function Host({ onResult }) {
  const [confirm, confirmDialog] = useConfirmDialog();
  const [busy, setBusy] = useState(false);
  return (
    <>
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          onResult(await confirm({ title: 'דחיית כרטיס', message: 'לדחות?', confirmLabel: 'דחה' }));
          setBusy(false);
        }}
      >
        פתח
      </button>
      {confirmDialog}
    </>
  );
}

describe('useConfirmDialog', () => {
  it('resolves true on confirm and closes', async () => {
    const onResult = vi.fn();
    render(<Host onResult={onResult} />);
    fireEvent.click(screen.getByText('פתח'));
    expect(screen.getByRole('alertdialog', { name: 'דחיית כרטיס' })).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'דחה' }));
    });
    expect(onResult).toHaveBeenCalledWith(true);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('resolves false on Escape and closes', async () => {
    const onResult = vi.fn();
    render(<Host onResult={onResult} />);
    const opener = screen.getByText('פתח');
    opener.focus();
    fireEvent.click(opener);
    await act(async () => {
      fireEvent.keyDown(document, { key: 'Escape' });
    });
    expect(onResult).toHaveBeenCalledWith(false);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });
});
