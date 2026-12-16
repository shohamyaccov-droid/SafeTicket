/**
 * Schematic seating maps for halls that have no dedicated map component.
 * Zone names follow the sections the halls sell; the drawings are our own
 * simplified layouts (not to scale). Stage is always at the top; "ימין"/"שמאל"
 * are from the audience's point of view (right side of the screen = right).
 */

const cols = (labels, { y, h, x0 = 20, x1 = 380, gap = 6 }) => {
  const n = labels.length;
  const w = (x1 - x0 - gap * (n - 1)) / n;
  // Hebrew order: first label on the right.
  return labels.map((label, i) => ({ label, x: x1 - (i + 1) * w - i * gap, y, w, h }));
};

const withIds = (prefix, zones) =>
  zones.map((z, i) => ({ id: `${prefix}-${i + 1}`, aliases: [], ...z }));

const HEBREW_BLOCKS = ['א', 'ב', 'ג', 'ד', 'ה'];

export const GENERIC_VENUES = [
  {
    key: 'heichal-hatarbut-tlv',
    title: 'היכל התרבות תל אביב',
    match: (hay) => hay.includes('היכל התרבות') && (hay.includes('תל אביב') || hay.includes('לאוי')),
    viewBox: '0 0 400 336',
    zones: withIds('ht', [
      ...cols(HEBREW_BLOCKS.map((b) => `אולם - גוש ${b}`), { y: 44, h: 62 }),
      { label: 'גזוזטרה ימין', x: 352, y: 114, w: 40, h: 72 },
      { label: 'גזוזטרה שמאל', x: 8, y: 114, w: 40, h: 72 },
      ...cols(HEBREW_BLOCKS.map((b) => `יציע - גוש ${b}`), { y: 114, h: 72, x0: 54, x1: 346 }),
      ...cols(HEBREW_BLOCKS.map((b) => `${b}' תחתון`), { y: 196, h: 60 }),
      ...cols(HEBREW_BLOCKS.map((b) => `${b}' עליון`), { y: 266, h: 60 }),
    ]),
  },
  {
    key: 'binyanei-haooma',
    title: 'בנייני האומה',
    match: (hay) => hay.includes('בנייני האומה') || hay.includes('בנייני האומא'),
    viewBox: '0 0 400 330',
    zones: withIds('bh', [
      { label: 'גלריה ימין', x: 340, y: 44, w: 52, h: 110 },
      { label: 'גלריה שמאל', x: 8, y: 44, w: 52, h: 110 },
      ...cols(['אולם ימין', 'אולם מרכז', 'אולם שמאל'], { y: 44, h: 110, x0: 66, x1: 334 }),
      ...cols(['ימין היציע', 'מרכז היציע 1', 'מרכז היציע 2', 'מרכז היציע 3', 'שמאל היציע'], { y: 164, h: 70 }),
      ...cols(['גזוזטרא ימין', 'גזוזטרא אחורית', 'גזוזטרא שמאל'], { y: 244, h: 66 }),
    ]).map((z) => (z.label === 'גזוזטרא ימין' || z.label === 'גזוזטרא שמאל' || z.label === 'גזוזטרא אחורית'
      ? { ...z, aliases: [z.label.replace('גזוזטרא', 'גזוזטרה')] }
      : z)),
  },
  {
    key: 'expo-tlv-pavilion-2',
    title: 'אקספו תל אביב - ביתן 2',
    match: (hay) => hay.includes('אקספו') && /ביתן\s*2(?!\d)/.test(hay),
    viewBox: '0 0 400 300',
    zones: withIds('ex', [
      ...cols(['גוש א', 'גוש ב', 'גוש ג', 'גוש ד'], { y: 44, h: 70 }),
      ...cols(['גוש ה', 'גוש ו', 'גוש ז', 'גוש ח'], { y: 124, h: 70 }),
      ...cols(['גוש ט', 'גוש י', 'גוש יא'], { y: 204, h: 76 }),
    ]).map((z) => {
      const letter = z.label.replace('גוש ', '');
      return { ...z, aliases: [letter, `${letter}.`, `גוש ${letter}׳`, `גוש ${letter}'`] };
    }),
  },
  {
    key: 'haifa-auditorium',
    title: 'אודיטוריום חיפה',
    match: (hay) => hay.includes('אודיטוריום חיפה') || (hay.includes('אודיטוריום') && hay.includes('חיפה')),
    viewBox: '0 0 400 260',
    zones: withIds('ha', [
      { label: 'גוש ימין', x: 268, y: 54, w: 112, h: 186 },
      { label: 'גוש מרכזי', x: 138, y: 44, w: 124, h: 196, aliases: ['מרכז', 'גוש מרכז'] },
      { label: 'גוש שמאל', x: 20, y: 54, w: 112, h: 186 },
    ]),
  },
  {
    key: 'hangar-11',
    title: 'האנגר 11',
    match: (hay) => hay.includes('האנגר 11') || /hangar\s*11/i.test(hay),
    viewBox: '0 0 400 260',
    zones: withIds('hg', [
      { label: 'אולם', x: 20, y: 44, w: 360, h: 140, aliases: ['עמידה', 'רחבה'] },
      { label: 'גלריה', x: 60, y: 194, w: 280, h: 50, aliases: ['יציע'] },
    ]),
  },
];

const norm = (value) =>
  String(value ?? '')
    .trim()
    .replace(/[‐-―–—]/g, '-')
    .replace(/\s*-\s*/g, ' - ')
    .replace(/[׳`]/g, "'")
    .replace(/\s+/g, ' ');

/** Generic venue config for an event (or null). */
export function findGenericVenue(eventLike) {
  if (!eventLike) return null;
  const hay = [eventLike.venue_detail?.name, eventLike.venue, eventLike.name]
    .filter(Boolean)
    .map(String)
    .join(' ');
  if (!hay.trim()) return null;
  return GENERIC_VENUES.find((v) => v.match(hay)) || null;
}

/** Map a ticket section string onto a zone id of `venue` (or null). */
export function genericZoneIdForSection(venue, section) {
  if (!venue || section == null) return null;
  const target = norm(section);
  if (!target) return null;
  for (const zone of venue.zones) {
    if (zone.id === target) return zone.id;
    if (norm(zone.label) === target) return zone.id;
    if ((zone.aliases || []).some((a) => norm(a) === target)) return zone.id;
  }
  return null;
}

export function genericZoneLabel(venue, zoneId) {
  return venue?.zones.find((z) => z.id === zoneId)?.label || zoneId || '';
}

export function genericVenueSellSectionOptions(venue) {
  if (!venue) return [];
  return venue.zones.map((z) => ({ value: z.label, label: z.label, structured: false }));
}

function ticketSectionText(ticket) {
  if (!ticket) return '';
  for (const source of [ticket.section, ticket.section_name, ticket.custom_section_text, ticket.section_legacy]) {
    const text = String(source || '').trim();
    if (text) return text;
  }
  return '';
}

export function genericZoneIdFromTicket(venue, ticket) {
  return genericZoneIdForSection(venue, ticketSectionText(ticket));
}
