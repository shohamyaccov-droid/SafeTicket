import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import CheckoutLegalAcceptance, { validateLegalAcceptance } from './CheckoutLegalAcceptance';

describe('validateLegalAcceptance', () => {
  it('blocks when unchecked and passes when checked', () => {
    expect(validateLegalAcceptance(false)).toMatch(/תקנון/);
    expect(validateLegalAcceptance(true)).toBe('');
  });
});

describe('CheckoutLegalAcceptance', () => {
  it('requires checkbox before success path and links open in new tab', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const { rerender } = render(
      <CheckoutLegalAcceptance checked={false} onChange={onChange} error="" />
    );

    const terms = screen.getAllByRole('link', { name: 'התקנון' });
    const refunds = screen.getAllByRole('link', { name: 'מדיניות ההחזרים' });
    const privacy = screen.getAllByRole('link', { name: 'מדיניות הפרטיות' });
    expect(terms[0]).toHaveAttribute('href', '/terms');
    expect(terms[0]).toHaveAttribute('target', '_blank');
    expect(refunds[0]).toHaveAttribute('href', '/refunds');
    expect(privacy[0]).toHaveAttribute('href', '/privacy');
    expect(screen.getByText(/מוחזר 100% מהסכום ששולם, כולל דמי הניהול/)).toBeInTheDocument();
    expect(screen.getByText(/דחיית תאריך \(לא שינוי שעה באותו יום\)/)).toBeInTheDocument();
    expect(screen.getByText(/לא חלה חובה חוקית/)).toBeInTheDocument();
    expect(screen.getByText(/מסירת הכרטיס/)).toBeInTheDocument();

    expect(validateLegalAcceptance(false)).not.toBe('');

    const checkbox = screen.getByRole('checkbox');
    await user.click(checkbox);
    expect(onChange).toHaveBeenCalledWith(true);

    rerender(<CheckoutLegalAcceptance checked onChange={onChange} error="" />);
    expect(validateLegalAcceptance(true)).toBe('');
  });

  it('shows error message when provided', () => {
    render(
      <CheckoutLegalAcceptance
        checked={false}
        onChange={() => {}}
        error="יש לאשר את התקנון ומדיניות ההחזרים לפני המשך לתשלום."
      />
    );
    expect(screen.getByRole('alert')).toHaveTextContent('יש לאשר');
  });
});
