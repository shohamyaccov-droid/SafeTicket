import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import BecomeSellerModal from './BecomeSellerModal';

describe('BecomeSellerModal', () => {
  it('does not ask for an ID number', () => {
    render(<BecomeSellerModal open onClose={() => {}} />);
    expect(screen.queryByText(/תעודת זהות|מספר זהות/)).not.toBeInTheDocument();
    expect(document.querySelector('input[name="id_number"]')).toBeNull();
  });
});
