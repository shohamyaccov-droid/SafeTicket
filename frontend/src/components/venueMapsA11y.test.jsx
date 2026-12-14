import { describe, expect, test, vi } from 'vitest';
import { render, fireEvent } from '@testing-library/react';
import BloomfieldConcertMap from './BloomfieldConcertMap';
import BloomfieldStadiumMap from './BloomfieldStadiumMap';
import CaesareaMap from './CaesareaMap';
import InteractiveMenoraMap from './InteractiveMenoraMap';
import InteractiveStadiumMap from './InteractiveStadiumMap';
import JerusalemArenaMap from './JerusalemArenaMap';
import { SECTION_WEDGES } from '../utils/bloomfieldSectionGeometry';
import { SECTION_WEDGES as JA_WEDGES } from '../utils/jerusalemArenaGeometry';
import { CONCERT_BLOCKS } from '../utils/bloomfieldConcertGeometry';

function row(stableId, blockKey, blockId, price, count = 2) {
  const ticket = { status: 'active', asking_price: price, currency: 'ILS', available_quantity: count };
  return {
    stableId,
    group: { available_count: count, tickets: [ticket] },
    firstTicket: ticket,
    [blockKey]: { blockId },
  };
}

function expectChrome(container) {
  expect(container.querySelector('svg').contains(container.querySelector('.venue-map-zoom'))).toBe(false);
  expect(container.querySelector('.venue-map-legend')).toBeTruthy();
  expect(container.querySelector('.venue-map-legend').closest('[aria-hidden="true"]')).toBeNull();
  expect(container.querySelector('[role="status"][aria-live="polite"]')).toBeTruthy();
  const zoomLabels = [...container.querySelectorAll('.venue-map-zoom button')].map((b) =>
    b.getAttribute('aria-label')
  );
  expect(zoomLabels).toEqual(['התקרבות', 'התרחקות', 'איפוס תצוגה']);
}

describe('venue maps accessibility and states', () => {
  test('BloomfieldStadiumMap: Hebrew labels, tiers, hatch, single best badge, selection announcement', () => {
    const [a, b, c, empty] = SECTION_WEDGES.map((w) => w.id);
    const onSelectGroup = vi.fn();
    const rows = [row('r1', 'bloomfield', a, 100), row('r2', 'bloomfield', b, 200), row('r3', 'bloomfield', c, 400, 1)];
    const { container } = render(
      <BloomfieldStadiumMap rows={rows} highlightStableId="r2" onSelectGroup={onSelectGroup} />
    );
    expectChrome(container);
    const pa = container.querySelector(`[data-section-id="${a}"]`);
    expect(pa.getAttribute('role')).toBe('button');
    expect(pa.getAttribute('tabindex')).toBe('0');
    expect(pa.getAttribute('aria-label')).toMatch(/^גוש .+, החל מ-100 ₪, 2 כרטיסים$/);
    expect(pa.getAttribute('data-tier')).toBe('1');
    expect(container.querySelector(`[data-section-id="${c}"]`).getAttribute('data-tier')).toBe('3');
    expect(container.querySelector(`[data-section-id="${c}"]`).getAttribute('aria-label')).toMatch(/כרטיס אחד/);
    const pe = container.querySelector(`[data-section-id="${empty}"]`);
    expect(pe.getAttribute('fill')).toBe('url(#bf-stadium-no-tickets)');
    expect(pe.getAttribute('aria-disabled')).toBe('true');
    expect(pe.getAttribute('tabindex')).toBeNull();
    expect(pe.getAttribute('aria-label')).toMatch(/, אין כרטיסים$/);
    const sel = container.querySelector(`[data-section-id="${b}"]`);
    expect(sel.getAttribute('aria-pressed')).toBe('true');
    expect(sel.classList.contains('is-selected')).toBe(true);
    expect(container.querySelector('svg').getAttribute('class')).toContain('venue-map--has-selection');
    expect(container.querySelector('[role="status"]').textContent).toMatch(/^נבחר גוש .+, החל מ-200 ₪/);
    expect(container.textContent.match(/הכי זול/g)).toHaveLength(1);
    fireEvent.keyDown(pa, { key: 'Enter' });
    fireEvent.keyDown(pa, { key: ' ' });
    expect(onSelectGroup).toHaveBeenCalledTimes(2);
    expect(onSelectGroup).toHaveBeenCalledWith('r1');
    // no English aria-labels left
    expect(container.innerHTML).not.toMatch(/aria-label="[^"]*[A-Za-z]{4,} (seating|stadium)/i);
  });

  test('BloomfieldStadiumMap renders with no rows (0 tickets) without crashing', () => {
    const { container } = render(<BloomfieldStadiumMap rows={[]} />);
    expectChrome(container);
    expect(container.querySelector('[role="status"]').textContent).toBe('');
    expect(container.textContent).not.toMatch(/הכי זול/);
    expect(container.querySelectorAll('[tabindex="0"][data-section-id]')).toHaveLength(0);
  });

  test('BloomfieldConcertMap: tiers, labels, best badge', () => {
    const [a, b] = CONCERT_BLOCKS.map((x) => String(x.id));
    const rows = [row('c1', 'bloomfield', a, 150), row('c2', 'bloomfield', b, 300)];
    const { container } = render(<BloomfieldConcertMap rows={rows} highlightStableId="c2" />);
    expectChrome(container);
    const pa = container.querySelector(`[data-section-id="${a}"]`);
    expect(pa.getAttribute('aria-label')).toMatch(/החל מ-150 ₪, 2 כרטיסים/);
    expect(pa.getAttribute('data-tier')).toBe('1');
    expect(container.querySelector(`[data-section-id="${b}"]`).getAttribute('aria-pressed')).toBe('true');
    expect(container.textContent.match(/הכי זול/g)).toHaveLength(1);
  });

  test('JerusalemArenaMap: tiers, labels, one best badge, Hebrew urgency', () => {
    const [a, b] = JA_WEDGES.map((w) => w.id);
    const rows = [row('j1', 'jerusalem', a, 90, 9), row('j2', 'jerusalem', b, 300, 2)];
    const { container } = render(<JerusalemArenaMap rows={rows} highlightStableId="j1" />);
    expectChrome(container);
    expect(container.querySelector(`[data-section-id="${a}"]`).getAttribute('aria-label')).toMatch(/החל מ-90 ₪, 9 כרטיסים/);
    expect(container.textContent.match(/הכי זול/g)).toHaveLength(1);
    expect(container.textContent).toMatch(/נותרו 2/);
    expect(container.textContent).not.toMatch(/\bleft\b/);
  });

  test('CaesareaMap: roles, Hebrew labels, selection, legend', () => {
    const onSectionClick = vi.fn();
    const { container } = render(
      <CaesareaMap
        activeSection="2 תחתון"
        onSectionClick={onSectionClick}
        sectionMapStatus={{
          '1 תחתון': { status: 'available', minPrice: 120 },
          '2 תחתון': { status: 'available', minPrice: 500 },
          '3 תחתון': { status: 'taken', minPrice: 80 },
        }}
      />
    );
    expectChrome(container);
    const s1 = container.querySelector('[data-section-id="1 תחתון"]');
    expect(s1.getAttribute('aria-label')).toBe('גוש 1 תחתון, החל מ-120 ₪');
    expect(s1.getAttribute('aria-pressed')).toBe('false');
    const s2 = container.querySelector('[data-section-id="2 תחתון"]');
    expect(s2.getAttribute('aria-pressed')).toBe('true');
    expect(container.querySelector('[role="status"]').textContent).toBe('נבחר גוש 2 תחתון, החל מ-500 ₪');
    const taken = container.querySelector('[data-section-id="3 תחתון"]');
    expect(taken.getAttribute('aria-disabled')).toBe('true');
    expect(taken.getAttribute('tabindex')).toBeNull();
    fireEvent.keyDown(s1, { key: 'Enter' });
    expect(onSectionClick).toHaveBeenCalledWith('1 תחתון');
    expect(container.textContent.match(/הכי זול/g)).toHaveLength(1);
    // zoom reset works without throwing
    fireEvent.click(container.querySelector('[aria-label="איפוס תצוגה"]'));
  });

  test('InteractiveMenoraMap: roles, labels, hatch for empty', () => {
    const { container } = render(
      <InteractiveMenoraMap
        sectionMapStatus={{ '5 Lower': { status: 'available', minPrice: 200 } }}
      />
    );
    expectChrome(container);
    const s = container.querySelector('[data-section-id="5 Lower"]');
    expect(s.getAttribute('aria-label')).toBe('גוש 5 תחתון, החל מ-200 ₪');
    const e = container.querySelector('[data-section-id="6 Lower"]');
    expect(e.getAttribute('fill')).toBe('url(#menora-no-tickets)');
    expect(e.getAttribute('aria-disabled')).toBe('true');
  });

  test('InteractiveStadiumMap: Hebrew labels, selection, single best badge', () => {
    const onSelectSection = vi.fn();
    const { container } = render(
      <InteractiveStadiumMap
        activeListingsSummary={{
          '6A': { status: 'available', minPrice: 100, ticketsLeft: 4 },
          '6C': { status: 'available', minPrice: 300, ticketsLeft: 1 },
          B5: { status: 'taken' },
        }}
        selectedSectionId="6C"
        onSelectSection={onSelectSection}
      />
    );
    expectChrome(container);
    const a = container.querySelector('[data-section-id="6A"] [role="button"]');
    expect(a.getAttribute('aria-label')).toBe('גוש 6A, החל מ-100 ₪, 4 כרטיסים');
    expect(a.getAttribute('aria-pressed')).toBe('false');
    const c = container.querySelector('[data-section-id="6C"] [role="button"]');
    expect(c.getAttribute('aria-pressed')).toBe('true');
    expect(container.querySelector('[role="status"]').textContent).toBe('נבחר גוש 6C, החל מ-300 ₪, כרטיס אחד');
    const taken = container.querySelector('[data-section-id="B5"] [role="button"]');
    expect(taken.getAttribute('aria-disabled')).toBe('true');
    expect(taken.getAttribute('tabindex')).toBeNull();
    fireEvent.keyDown(a, { key: 'Enter' });
    expect(onSelectSection).toHaveBeenCalledWith('6A');
    expect(container.textContent.match(/הכי זול/g)).toHaveLength(1);
  });
});
