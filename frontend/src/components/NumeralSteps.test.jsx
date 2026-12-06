import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NumeralSteps from './NumeralSteps';

describe('NumeralSteps', () => {
  it('switches the visible panel from the selected step', async () => {
    const user = userEvent.setup();
    render(<NumeralSteps />);
    expect(screen.getByRole('tabpanel')).toHaveTextContent('בחירת כרטיס ומושב');
    await user.click(screen.getByRole('tab', { name: /02/ }));
    expect(screen.getByRole('tabpanel')).toHaveTextContent('קבלת הכרטיס דיגיטלית מיד');
    expect(screen.getByRole('tab', { name: /02/ })).toHaveAttribute('aria-selected', 'true');
  });
});
