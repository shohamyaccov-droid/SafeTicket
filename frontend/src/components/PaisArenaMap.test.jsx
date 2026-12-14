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
    // has tickets: colored by price tier (single listing -> tier 1)
    expect(path.getAttribute('fill')).toBe('#c7d5f7');
    expect(path.getAttribute('aria-label')).toBe('גוש 2 תחתון (אולם), החל מ-240 ₪, 2 כרטיסים');
    expect(path.getAttribute('aria-pressed')).toBe('false');
    expect(path.getAttribute('aria-disabled')).toBeNull();
    // no tickets: hatch pattern (not color-only) + aria-disabled
    const empty = container.querySelector('[data-section-id="lower-3"]');
    expect(empty.getAttribute('fill')).toBe('url(#pais-no-tickets)');
    expect(empty.getAttribute('aria-label')).toMatch(/אין כרטיסים$/);
    expect(empty.getAttribute('aria-disabled')).toBe('true');
    expect(container.querySelector('#pais-no-tickets')).toBeTruthy();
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
    expect(inner.classList.contains('is-selected')).toBe(true);
    expect(inner.getAttribute('aria-pressed')).toBe('true');
    expect(outer.classList.contains('is-selected')).toBe(false);
    expect(container.querySelector('[role="status"]').textContent).toMatch(/^נבחר גוש 5 תחתון/);
    await user.click(inner);
    expect(onSectionSelect).toHaveBeenCalledWith('lower-5');
    expect(onSectionSelect).not.toHaveBeenCalledWith('upper-5');
  });

  test('sections are keyboard operable and zoom controls are labelled in Hebrew', async () => {
    const user = userEvent.setup();
    const onSectionSelect = vi.fn();
    const ticket = { status: 'active', section: '5 תחתון', asking_price: 180, currency: 'ILS', available_quantity: 1 };
    const { container, getByLabelText } = render(
      <PaisArenaMap
        rows={[
          { stableId: 'a', group: { available_count: 1, tickets: [ticket] }, firstTicket: ticket, pais: { sectionId: 'lower-5' } },
        ]}
        onSectionSelect={onSectionSelect}
      />,
    );
    const sec = container.querySelector('[data-section-id="lower-5"]');
    expect(sec.getAttribute('role')).toBe('button');
    expect(sec.getAttribute('tabindex')).toBe('0');
    sec.focus();
    await user.keyboard('{Enter}');
    await user.keyboard(' ');
    expect(onSectionSelect).toHaveBeenCalledTimes(2);
    expect(getByLabelText('התקרבות')).toBeTruthy();
    expect(getByLabelText('התרחקות')).toBeTruthy();
    expect(getByLabelText('איפוס תצוגה')).toBeTruthy();
    expect(container.querySelector('.venue-map-legend')).toBeTruthy();
    expect(container.textContent).not.toMatch(/תחתון \(אולם\)עליון/);
    // zoom toolbar must live outside the map drawing
    expect(container.querySelector('svg').contains(container.querySelector('.venue-map-zoom'))).toBe(false);
    expect(container.querySelector('[role="application"]').contains(container.querySelector('.venue-map-zoom'))).toBe(false);
    expect(container.querySelector('.venue-map-legend').closest('[aria-hidden="true"]')).toBeNull();
  });
});
