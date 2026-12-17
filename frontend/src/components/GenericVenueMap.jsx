/* eslint-disable react/prop-types */
/**
 * Schematic seating map driven by a GENERIC_VENUES config (utils/genericVenueMaps.js).
 * Same interaction contract as SultansPoolMap: click a zone to filter, price pins,
 * cheapest badge, hatched zones when nothing is on sale.
 */
import { useMemo } from 'react';
import { currencySymbol, formatListingAmountForCurrency } from '../utils/priceFormat';
import {
  MAP_TAKEN_BUBBLE_LABEL,
  MAP_TIER_FILLS,
  MAP_TIER_LABEL_COLORS,
  computePriceTiers,
  getPriceTier,
  cheapestPrice,
  formatSectionAriaLabel,
  formatSelectionAnnouncement,
  activateOnKey,
} from '../utils/mapSectionStatus';
import { MapHatchDefs, MapFooter, MapLiveRegion } from './VenueMapChrome';

const STAGE_FILL = '#2c2c2c';

function zoneListing(zone, sectionMapStatus, lowestPrices) {
  for (const key of [zone.id, zone.label, ...(zone.aliases || [])]) {
    if (sectionMapStatus?.[key]) return sectionMapStatus[key];
  }
  for (const key of [zone.id, zone.label]) {
    const price = lowestPrices?.[key];
    if (price != null && price !== '') return { status: 'available', minPrice: Number(price) };
  }
  return null;
}

/** Split long labels onto two lines inside narrow zones. */
function labelLines(label, width) {
  const words = String(label).split(' ').filter((w) => w !== '-');
  if (width >= 90 || words.length < 2) return [words.join(' ')];
  const mid = Math.ceil(words.length / 2);
  return [words.slice(0, mid).join(' '), words.slice(mid).join(' ')];
}

function PricePin({ x, y, label, taken, best, uid }) {
  const fill = taken ? '#e5e7eb' : '#ffffff';
  const stroke = taken ? '#9ca3af' : '#e5e7eb';
  const text = taken ? '#6b7280' : '#1f2937';
  return (
    <g transform={`translate(${x} ${y})`} pointerEvents="none" data-testid="generic-price-pin" filter={`url(#${uid}-pin-shadow)`}>
      <rect x="-30" y="-10" width="60" height="20" rx="4" fill={fill} stroke={stroke} strokeWidth="1" />
      <text x="0" y="0" textAnchor="middle" dominantBaseline="middle" fill={text} fontSize="11" fontWeight="700" style={{ fontFamily: 'inherit' }}>
        {label}
      </text>
      {best && !taken ? (
        <g className="venue-map-best-badge" transform="translate(0, -18)">
          <rect x="-22" y="-7" width="44" height="14" rx="7" fill="#c9773a" />
          <text x="0" y="0" textAnchor="middle" dominantBaseline="middle" fill="#ffffff" fontSize="8.5" fontWeight="800" style={{ fontFamily: 'inherit' }}>
            הכי זול
          </text>
        </g>
      ) : null}
    </g>
  );
}

export default function GenericVenueMap({
  venue,
  activeZone = null,
  onZoneClick,
  lowestPrices = {},
  sectionMapStatus = {},
  currencyIso = 'ILS',
  pinPrice = null,
}) {
  const zones = useMemo(() => venue?.zones || [], [venue]);
  const uid = `gvm-${venue?.key || 'venue'}`;

  const zonePrices = useMemo(() => {
    const out = {};
    for (const zone of zones) {
      const meta = zoneListing(zone, sectionMapStatus, lowestPrices);
      if (meta?.status !== 'available') continue;
      const price = Number(meta.minPrice);
      if (Number.isFinite(price)) out[zone.id] = price;
    }
    return out;
  }, [zones, sectionMapStatus, lowestPrices]);
  const tiers = useMemo(() => computePriceTiers(Object.values(zonePrices)), [zonePrices]);
  const bestZoneId = useMemo(() => {
    const floor = cheapestPrice(Object.values(zonePrices));
    if (floor == null) return null;
    return zones.find((z) => zonePrices[z.id] === floor)?.id ?? null;
  }, [zones, zonePrices]);

  if (!venue) return null;

  const [, , vbW] = venue.viewBox.split(' ').map(Number);
  const zoneAria = (zone) =>
    formatSectionAriaLabel({
      name: zone.label,
      prefix: '',
      minPrice: zonePrices[zone.id] ?? null,
      count: null,
      currencySymbol: currencySymbol(currencyIso),
    });
  const activeDef = zones.find((z) => z.id === activeZone);
  const selectedLabel = activeDef ? formatSelectionAnnouncement(zoneAria(activeDef)) : '';

  const pinFor = (zone) => {
    const isActive = activeZone === zone.id;
    const meta = zoneListing(zone, sectionMapStatus, lowestPrices);
    const isTaken = meta?.status === 'taken' && !isActive;
    const raw =
      isActive && pinPrice != null && pinPrice !== ''
        ? Number(pinPrice)
        : meta?.status === 'available'
          ? meta.minPrice
          : null;
    const price = raw != null && raw !== '' ? Number(raw) : null;
    const hasPrice = !isTaken && price != null && !Number.isNaN(price);
    if (!hasPrice && !isTaken) return null;
    return {
      taken: Boolean(isTaken),
      label: isTaken ? MAP_TAKEN_BUBBLE_LABEL : `${currencySymbol(currencyIso)}${formatListingAmountForCurrency(price, currencyIso)}`,
    };
  };

  return (
    <div className="w-full" data-testid="generic-venue-map" data-venue={venue.key}>
      <div className="relative w-full overflow-visible rounded-xl bg-slate-100">
        <svg
          viewBox={venue.viewBox}
          className={`block h-auto w-full overflow-visible${activeZone ? ' venue-map--has-selection' : ''}`}
          preserveAspectRatio="xMidYMid meet"
          role="group"
          aria-label={`מפת ישיבה ${venue.title}`}
        >
          <MapHatchDefs id={`${uid}-no-tickets`} size={5} />
          <defs>
            <filter id={`${uid}-pin-shadow`} x="-40%" y="-50%" width="180%" height="200%">
              <feDropShadow dx="0" dy="1.5" stdDeviation="1.4" floodColor="#0f172a" floodOpacity="0.22" />
            </filter>
          </defs>

          <g className="pointer-events-none">
            <rect x={vbW / 2 - 70} y="8" width="140" height="24" rx="4" fill={STAGE_FILL} />
            <text x={vbW / 2} y="20" textAnchor="middle" dominantBaseline="middle" fill="#f5f5f5" fontSize="11" fontWeight="700" style={{ fontFamily: 'inherit' }}>
              במה
            </text>
          </g>

          {zones.map((zone) => {
            const isActive = activeZone === zone.id;
            const hasTickets = zonePrices[zone.id] != null;
            const tier = hasTickets ? getPriceTier(zonePrices[zone.id], tiers) : 0;
            const lines = labelLines(zone.label, zone.w);
            const fontSize = zone.w < 60 ? 9 : 11;
            // A price pin sits at the top of the zone (y+4..y+24); centre the label in the space below it.
            const blockH = lines.length * fontSize * 1.2;
            const labelCy = pinFor(zone)
              ? Math.min(zone.y + 12 + zone.h / 2, zone.y + zone.h - 3 - blockH / 2)
              : zone.y + zone.h / 2;
            return (
              <g
                key={zone.id}
                role="button"
                tabIndex={0}
                aria-label={zoneAria(zone)}
                aria-pressed={isActive}
                aria-disabled={hasTickets ? undefined : true}
                className="outline-none"
                onClick={() => onZoneClick?.(zone.id)}
                onKeyDown={activateOnKey(() => onZoneClick?.(zone.id))}
              >
                <rect
                  x={zone.x}
                  y={zone.y}
                  width={zone.w}
                  height={zone.h}
                  rx="5"
                  fill={hasTickets ? MAP_TIER_FILLS[tier] : `url(#${uid}-no-tickets)`}
                  stroke="#ffffff"
                  strokeWidth="1.5"
                  data-active={isActive ? 'true' : 'false'}
                  data-tier={hasTickets ? tier : undefined}
                  className={`venue-map-section is-clickable${isActive ? ' is-selected' : ''}`}
                />
                <text
                  x={zone.x + zone.w / 2}
                  y={labelCy - (lines.length - 1) * fontSize * 0.6}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fill={hasTickets ? MAP_TIER_LABEL_COLORS[tier] || '#0b1a4a' : '#475569'}
                  stroke={hasTickets ? undefined : '#ffffff'}
                  strokeWidth={hasTickets ? undefined : 3}
                  paintOrder="stroke"
                  fontSize={fontSize}
                  fontWeight="700"
                  pointerEvents="none"
                  style={{ fontFamily: 'inherit' }}
                >
                  {lines.map((line, i) => (
                    <tspan key={line} x={zone.x + zone.w / 2} dy={i === 0 ? 0 : `${fontSize * 1.2}`}>
                      {line}
                    </tspan>
                  ))}
                </text>
              </g>
            );
          })}

          {zones.map((zone) => {
            const pin = pinFor(zone);
            if (!pin) return null;
            return (
              <PricePin
                key={`pin-${zone.id}`}
                uid={uid}
                x={zone.x + zone.w / 2}
                y={zone.y + 14}
                label={pin.label}
                taken={pin.taken}
                best={bestZoneId === zone.id}
              />
            );
          })}
        </svg>
      </div>
      <p className="venue-map-card-subtitle" style={{ marginTop: 6 }}>מפה סכמטית, לא בקנה מידה</p>
      <MapFooter />
      <MapLiveRegion message={selectedLabel} />
    </div>
  );
}
