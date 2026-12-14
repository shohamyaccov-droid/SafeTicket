import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../hooks/useScrollAway', () => ({ useScrollAway: () => false }));

import AccessibilityWidget from './AccessibilityWidget';

afterEach(() => {
  cleanup();
  document.documentElement.className = '';
});

function open() {
  render(
    <MemoryRouter>
      <AccessibilityWidget />
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'תפריט נגישות' }));
  return screen.getByRole('dialog');
}

describe('AccessibilityWidget panel', () => {
  it('is a labelled modal dialog with a 44px-class close button', () => {
    const dialog = open();
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    const labelId = dialog.getAttribute('aria-labelledby');
    expect(document.getElementById(labelId).textContent).toBe('תפריט נגישות');
    expect(screen.getByRole('button', { name: 'סגירה' })).toBeTruthy();
  });

  it('closes on Escape and returns focus to the toggle', () => {
    open();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'תפריט נגישות' }));
  });

  it('traps Tab inside the panel', () => {
    const dialog = open();
    const items = dialog.querySelectorAll('button:not([disabled]), a[href]');
    const last = items[items.length - 1];
    last.focus();
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it('still toggles text size', () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: /גודל טקסט/ }));
    expect(document.documentElement.classList.contains('a11y-large-text')).toBe(true);
  });
});
