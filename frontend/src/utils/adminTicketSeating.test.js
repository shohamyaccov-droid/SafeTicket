import { describe, expect, it } from 'vitest';
import {
  fillSequentialSeatsByTicketId,
  incrementSeatLabel,
  listingGroupTickets,
  matchZoneFromOcr,
  mergeSeatingDraft,
  seatingAssignmentsForGroup,
  seatingFromTicket,
  seatingPayload,
  ticketFileKind,
  venueSectionNamesForTicket,
} from './adminTicketSeating';

describe('adminTicketSeating', () => {
  it('prefers display section, row, and seat from the ticket payload', () => {
    expect(
      seatingFromTicket({
        section: '12',
        custom_section_text: 'ignored',
        row: '4',
        row_number: '9',
        seat_number: '22',
        seat_numbers: 'ignored',
      }),
    ).toEqual({ section: '12', row: '4', seat: '22' });
  });

  it('lets an in-progress draft override empty seller fields', () => {
    const ticket = { id: 7, section: '', row: '', seat_number: '' };
    expect(mergeSeatingDraft(ticket, { 7: { section: 'דשא', row: '1', seat: '12' } })).toEqual({
      section: 'דשא',
      row: '1',
      seat: '12',
    });
  });

  it('auto-increments numeric seats across a listing group', () => {
    expect(incrementSeatLabel('12', 1)).toBe('13');
    expect(incrementSeatLabel('A12', 2)).toBe('A14');
    expect(incrementSeatLabel('12', Number.NaN)).toBe('12');
    expect(incrementSeatLabel('12', 'x')).toBe('12');
    expect(incrementSeatLabel('12', 0)).toBe('12');
    const tickets = [
      { id: 10, listing_group_id: 'g1' },
      { id: 11, listing_group_id: 'g1' },
      { id: 12, listing_group_id: 'g1' },
    ];
    expect(listingGroupTickets(tickets, tickets[1]).map((row) => row.id)).toEqual([10, 11, 12]);
    expect(
      seatingAssignmentsForGroup({
        tickets,
        anchorId: 10,
        section: 'Block 12',
        row: '7',
        seat: '12',
      }).map((row) => row.seat),
    ).toEqual(['12', '13', '14']);
    expect(
      seatingAssignmentsForGroup({
        tickets,
        anchorId: 10,
        section: 'Block 12',
        row: '7',
        seat: '12',
        seatsByTicketId: { 10: '16', 11: '25', 12: '18' },
      }).map((row) => row.seat),
    ).toEqual(['16', '25', '18']);
    expect(fillSequentialSeatsByTicketId(tickets, '16')).toEqual({ 10: '16', 11: '17', 12: '18' });
  });

  it('includes per-ticket seats in the admin seating payload', () => {
    expect(
      seatingPayload(
        { section: 'דשא', row: '2', seat: '16', seatsByTicketId: { 42: '16', 43: '25' } },
        { applyToGroup: true, approveGroup: true },
      ),
    ).toEqual({
      section: 'דשא',
      row: '2',
      seat: '16',
      apply_to_group: true,
      approve_group: true,
      seats: [
        { ticket_id: 42, seat: '16' },
        { ticket_id: 43, seat: '25' },
      ],
    });
  });

  it('lists mapped venue sections and detects image tickets', () => {
    expect(
      venueSectionNamesForTicket({
        event: { venue_detail: { sections: [{ name: '14' }, { name: 'Block 12' }] } },
      }),
    ).toEqual(['14', 'Block 12']);
    expect(ticketFileKind({ ticket_file_kind: 'image' })).toBe('image');
    expect(ticketFileKind({ ticket_file_url: 'https://cdn.example/t.pdf' })).toBe('pdf');
  });

  it('falls back to Sultan\'s Pool sell zones when the venue has no DB sections', () => {
    expect(
      venueSectionNamesForTicket({
        event: {
          venue: 'ישראל',
          venue_detail: { name: 'בריכת הסולטן', city: 'ירושלים', sections: [] },
        },
      }),
    ).toEqual(['אורקסטרה', 'גוש 1', 'גוש 2', 'גוש 3', 'גוש 4', 'גוש 5', 'מושבים נגישים']);
  });

  it('uses Pais Arena ring names instead of the old 101-115 list', () => {
    const names = venueSectionNamesForTicket({
      event: {
        venue: 'פיס ארנה ירושלים',
        venue_detail: {
          name: 'פיס ארנה ירושלים',
          sections: [{ name: '101' }, { name: '115' }],
        },
      },
    });
    expect(names).toContain('1 תחתון');
    expect(names).toContain('12 תחתון');
    expect(names).toContain('1 עליון');
    expect(names).toContain('12 עליון');
    expect(names).not.toContain('101');
    expect(names).not.toContain('115');
    expect(matchZoneFromOcr('איזור: אולם 5', names, { venue: 'פיס ארנה ירושלים' })).toBe('5 תחתון');
    expect(matchZoneFromOcr('יציע 5 שורה 2', names, { venue: 'פיס ארנה ירושלים' })).toBe('5 עליון');
  });

  it('matches the longest mapped zone name inside extracted PDF text', () => {
    const zones = ['אורקסטרה', 'גוש 1', 'גוש 11', 'מושבים נגישים'];
    expect(matchZoneFromOcr('כרטיס לאורקסטרה בריכת הסולטן', zones)).toBe('אורקסטרה');
    expect(matchZoneFromOcr('כניסה גוש 11 שורה 4', zones)).toBe('גוש 11');
    expect(matchZoneFromOcr('no zone here', zones)).toBe('');
  });
});
