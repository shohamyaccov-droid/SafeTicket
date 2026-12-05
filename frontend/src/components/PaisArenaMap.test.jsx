import { describe, expect, test, vi } from 'vitest';
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PaisArenaMap from '../components/PaisArenaMap';

describe('PaisArenaMap', () => {
  test('turns גוש 2 green and draws a price pill over that path', () => {
    const ticket = {
      status: 'active',
      section: 'גוש 2',
      asking_price: 240,
      currency: 'ILS',
      available_quantity: 2,
    };
    const rows = [
      {
        stableId: 'listing-2',
        group: { available_count: 2, tickets: [ticket] },
        firstTicket: ticket,
        pais: { sectionId: 'lower-2' },
      },
    ];
    const { container } = render(<PaisArenaMap rows={rows} />);
    const path = container.querySelector('[data-section-id="lower-2"]');
    expect(path).toBeTruthy();
    expect(path.getAttribute('fill')).toBe('#22c55e');
    const empty = container.querySelector('[data-section-id="lower-3"]');
    expect(empty.getAttribute('fill')).toBe('#f3f4f6');
    expect(container.textContent).toMatch(/240/);
    expect(container.querySelector('foreignObject')).toBeTruthy();
  });

  test('highlights only the inner ring for 5 תחתון and filters that section on click', async () => {
    const user = userEvent.setup();
    const onSectionSelect = vi.fn();
    const lower = {
      status: 'active',
      section: '5 תחתון',
      asking_price: 180,
      currency: 'ILS',
      available_quantity: 1,
    };
    const upper = {
      status: 'active',
      section: '5 עליון',
      asking_price: 220,
      currency: 'ILS',
      available_quantity: 1,
    };
    const { container } = render(
      <PaisArenaMap
        rows={[
          {
            stableId: 'lower',
            group: { available_count: 1, tickets: [lower] },
            firstTicket: lower,
            pais: { sectionId: 'lower-5' },
          },
          {
            stableId: 'upper',
            group: { available_count: 1, tickets: [upper] },
            firstTicket: upper,
            pais: { sectionId: 'upper-5' },
          },
        ]}
        selectedSectionId="lower-5"
        onSectionSelect={onSectionSelect}
      />,
    );
    const inner = container.querySelector('[data-section-id="lower-5"]');
    const outer = container.querySelector('[data-section-id="upper-5"]');
    expect(inner.getAttribute('data-section-label')).toBe('גוש 5 תחתון (אולם)');
    expect(outer.getAttribute('data-section-label')).toBe('גוש 5 עליון (יציע)');
    expect(inner.getAttribute('stroke')).toBe('#15803d');
    expect(outer.getAttribute('stroke')).not.toBe('#15803d');
    await user.click(inner);
    expect(onSectionSelect).toHaveBeenCalledWith('lower-5');
    expect(onSectionSelect).not.toHaveBeenCalledWith('upper-5');
  });
});
