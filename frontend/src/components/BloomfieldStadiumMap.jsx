/* eslint-disable react/prop-types -- project does not use PropTypes consistently */
import { useMemo, useCallback } from 'react';
import { useVenueMapPanZoom } from '../hooks/useVenueMapPanZoom';
import { getTicketPrice, formatListingMoney, resolveTicketCurrency } from '../utils/priceFormat';
import {
  VIEW_W,
  VIEW_H,
  CX,
  CY,
  SECTION_WEDGES,
  GAP_ROUNDRECT_D,
  BOWL_OUTER_D,
  PITCH_X,
  PITCH_Y,
  PITCH_W,
  PITCH_H,
  PITCH_RX,
  PITCH_RY,
} from '../utils/bloomfieldSectionGeometry';
import './BloomfieldStadiumMap.css';
import BloomfieldMapPriceTag, { menoraPriceTagMetrics } from './BloomfieldMapPriceTag';
import {
  MAP_TAKEN_BUBBLE_LABEL,
  MAP_TIER_FILLS,
  classifyMapBlockRows,
  mapRowIsBuyable,
  computePriceTiers,
  getPriceTier,
  formatSectionAriaLabel,
  formatSelectionAnnouncement,
  activateOnKey,
} from '../utils/mapSectionStatus';
import { currencySymbol } from '../utils/priceFormat';
import { MapHatchDefs, MapZoomControls, MapLegend, MapLiveRegion } from './VenueMapChrome';

const HATCH_ID = 'bf-stadium-no-tickets';
const STROKE_SECTION = '#ffffff';
const PITCH_GRASS = '#2f855a';
const LINE_WHITE = '#ffffff';
/** Muted labels (Viagogo reference); active listings on green use dark text for contrast */
const TEXT_SECTION_MUTED = '#334155';


function isRenderableWedge(sec) {
  return (
    sec &&
    typeof sec.id === 'string' &&
    typeof sec.d === 'string' &&
    sec.d.length > 0 &&
    !sec.d.includes('NaN') &&
    Number.isFinite(sec.cx) &&
    Number.isFinite(sec.cy)
  );
}

/** One listing per block for map affordances: buyable listings win; else taken. */
function pickCheapestRow(list, { buyableOnly = false } = {}) {
  const pool = buyableOnly ? list.filter(mapRowIsBuyable) : list;
  if (!pool.length) return null;
  let best = pool[0];
  let bestP = Infinity;
  for (const row of pool) {
    const raw = parseFloat(getTicketPrice(row.firstTicket));
    const p = Number.isFinite(raw) ? raw : Infinity;
    if (p < bestP) {
      bestP = p;
      best = row;
    }
  }
  return best;
}

/** Lowest price across buyable rows only (for “best price” pin badge). */
function globalMinListingPrice(rows) {
  let minP = Infinity;
  for (const row of rows) {
    if (!mapRowIsBuyable(row)) continue;
    const raw = parseFloat(getTicketPrice(row.firstTicket));
    if (Number.isFinite(raw) && raw < minP) minP = raw;
  }
  return minP;
}

/** One pin per map block: price for available, נתפס for taken-only. */
export function layoutPins(rows) {
  const floorPrice = globalMinListingPrice(rows);
  const byBlock = {};
  for (const row of rows) {
    const bid = row.bloomfield?.blockId;
    if (bid == null || bid === '') continue;
    const k = String(bid);
    if (!byBlock[k]) byBlock[k] = [];
    byBlock[k].push(row);
  }
  const pins = [];
  for (const bid of Object.keys(byBlock)) {
    const list = byBlock[bid];
    const status = classifyMapBlockRows(list);
    if (status === 'empty') continue;
    const sid = String(bid);
    const w = SECTION_WEDGES.find((x) => String(x.id) === sid);
    const cx0 = w?.cx ?? CX;
    const cy0 = w?.cy ?? CY;

    if (status === 'taken') {
      pins.push({
        stableId: list[0]?.stableId,
        blockId: sid,
        x: cx0,
        y: cy0 - 6,
        priceLine: MAP_TAKEN_BUBBLE_LABEL,
        price: null,
        count: 0,
        currency: 'ILS',
        urgency: null,
        isBestPrice: false,
        isTaken: true,
      });
      continue;
    }

    const rep = pickCheapestRow(list, { buyableOnly: true }) || pickCheapestRow(list);
    if (!rep) continue;
    const t = rep.firstTicket;
    const raw = parseFloat(getTicketPrice(t));
    const cur = resolveTicketCurrency(t);
    const priceLabel = formatListingMoney(Number.isFinite(raw) ? raw : 0, cur);
    const n = rep.group.available_count ?? 0;
    const isBestPrice =
      Number.isFinite(raw) &&
      Number.isFinite(floorPrice) &&
      Math.abs(raw - floorPrice) < 0.005;
    pins.push({
      stableId: rep.stableId,
      blockId: sid,
      x: cx0,
      y: cy0 - 6,
      priceLine: priceLabel,
      price: Number.isFinite(raw) ? raw : null,
      count: n,
      currency: cur,
      urgency: n > 0 && n < 5 ? `נותרו ${n}` : null,
      isBestPrice,
      isTaken: false,
    });
  }
  // A single "הכי זול" badge: only the first cheapest section, never ties.
  let badged = false;
  for (const pin of pins) {
    if (pin.isBestPrice && !badged) badged = true;
    else pin.isBestPrice = false;
  }
  return pins;
}

export default function BloomfieldStadiumMap({
  rows = [],
  highlightStableId = null,
  onSelectGroup,
  onHoverGroup,
}) {
  const panZoom = useVenueMapPanZoom({ minScale: 0.65, maxScale: 2.8, zoomStep: 0.14 });

  const blockStatusById = useMemo(() => {
    const byBlock = {};
    for (const r of rows) {
      const bid = r.bloomfield?.blockId;
      if (bid == null || bid === '') continue;
      const k = String(bid);
      if (!byBlock[k]) byBlock[k] = [];
      byBlock[k].push(r);
    }
    const status = {};
    for (const [k, list] of Object.entries(byBlock)) {
      status[k] = classifyMapBlockRows(list);
    }
    return status;
  }, [rows]);

  const blocksWithListings = useMemo(
    () => new Set(Object.keys(blockStatusById).filter((k) => blockStatusById[k] !== 'empty')),
    [blockStatusById]
  );

  const blocksAvailable = useMemo(
    () => new Set(Object.keys(blockStatusById).filter((k) => blockStatusById[k] === 'available')),
    [blockStatusById]
  );

  const safeSectionWedges = useMemo(
    () => (Array.isArray(SECTION_WEDGES) ? SECTION_WEDGES.filter(isRenderableWedge) : []),
    []
  );

  const highlightBlockId = useMemo(() => {
    if (highlightStableId == null || highlightStableId === '') return null;
    const hit = rows.find((r) => String(r.stableId) === String(highlightStableId));
    const raw = hit?.bloomfield?.blockId;
    return raw != null && raw !== '' ? String(raw) : null;
  }, [rows, highlightStableId]);

  const pinsByBlock = useMemo(() => {
    const m = {};
    for (const p of layoutPins(rows)) {
      m[p.blockId] = p;
    }
    return m;
  }, [rows]);

  const tiers = useMemo(
    () => computePriceTiers(Object.values(pinsByBlock).filter((p) => !p.isTaken).map((p) => p.price)),
    [pinsByBlock]
  );

  const selectedLabel = useMemo(() => {
    if (!highlightBlockId) return '';
    const pin = pinsByBlock[highlightBlockId];
    const sec = SECTION_WEDGES.find((w) => String(w.id) === highlightBlockId);
    return formatSelectionAnnouncement(
      formatSectionAriaLabel({
        name: sec?.faceLabel ?? highlightBlockId,
        minPrice: pin?.price,
        count: pin?.count,
        currencySymbol: currencySymbol(pin?.currency || 'ILS'),
      })
    );
  }, [highlightBlockId, pinsByBlock]);

  const firstRowInBlock = useCallback((blockId) => {
    const b = String(blockId);
    const list = rows.filter((r) => String(r.bloomfield?.blockId ?? '') === b);
    return pickCheapestRow(list, { buyableOnly: true }) ?? pickCheapestRow(list) ?? undefined;
  }, [rows]);

  const handleBlockEnter = (blockId) => {
    if (!blocksAvailable.has(String(blockId))) return;
    const first = firstRowInBlock(blockId);
    onHoverGroup?.(first?.stableId ?? null);
  };

  const handleBlockLeave = () => {
    onHoverGroup?.(null);
  };

  const handleBlockClick = (blockId) => {
    if (!blocksAvailable.has(String(blockId))) return;
    const first = firstRowInBlock(blockId);
    if (first) onSelectGroup?.(first.stableId);
  };

  const penW = PITCH_W * 0.42;
  const penD = PITCH_H * 0.2;
  const centerCircleR = Math.min(PITCH_W, PITCH_H) * 0.12;

  return (
    <div className="bloomfield-map-shell">
    <div className="bloomfield-map-root relative w-full aspect-[1000/640] max-h-[min(540px,74vh)] min-h-[260px] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <MapZoomControls onZoomIn={panZoom.zoomIn} onZoomOut={panZoom.zoomOut} onReset={panZoom.resetView} />

      <div
        className="absolute inset-0 cursor-grab active:cursor-grabbing"
        style={{ touchAction: 'pan-y pinch-zoom' }}
        onPointerDown={panZoom.onPointerDown}
        onPointerMove={panZoom.onPointerMove}
        onPointerUp={panZoom.onPointerUp}
        onPointerCancel={panZoom.onPointerUp}
        role="application"
        aria-label="מפת ישיבה באצטדיון בלומפילד — גרירה להזזה, כפתורי פלוס ומינוס לזום"
      >
        <div
          className="flex h-full w-full items-center justify-center will-change-transform"
          style={panZoom.transformStyle}
        >
          <svg
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            preserveAspectRatio="xMidYMid meet"
            role="group"
            aria-label="מפת ישיבה — אצטדיון בלומפילד"
            className={`h-auto w-full max-h-full max-w-full select-none${highlightBlockId ? ' venue-map--has-selection' : ''}`}
          >
            <MapHatchDefs id={HATCH_ID} size={7} />
            <defs>
              <linearGradient id="bf-stage-gradient" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#1e3a8a" />
                <stop offset="100%" stopColor="#312e81" />
              </linearGradient>
            </defs>

            <rect width={VIEW_W} height={VIEW_H} fill="#f8fafc" />

            <path d={BOWL_OUTER_D} fill="#eef2ff" stroke="#cbd5e1" strokeWidth="1.1" />

            <path d={GAP_ROUNDRECT_D} fill="#ffffff" stroke="none" />

            {safeSectionWedges.map((sec) => {
              if (!isRenderableWedge(sec)) return null;
              const sid = String(sec.id);
              const status = blockStatusById[sid] || 'empty';
              const isAvailable = status === 'available';
              const isHi = highlightBlockId === sid && isAvailable;
              const pin = pinsByBlock[sid];
              const tier = isAvailable ? getPriceTier(pin?.price, tiers) : 0;
              const fill = isAvailable ? MAP_TIER_FILLS[tier] : `url(#${HATCH_ID})`;
              const ariaLabel = formatSectionAriaLabel({
                name: sec.faceLabel ?? sid,
                minPrice: isAvailable ? pin?.price : null,
                count: isAvailable ? pin?.count : 0,
                currencySymbol: currencySymbol(pin?.currency || 'ILS'),
              });
              return (
                <path
                  key={sid}
                  data-section-id={sid}
                  data-tier={isAvailable ? tier : undefined}
                  d={sec.d}
                  fill={fill}
                  fillOpacity={1}
                  shapeRendering="geometricPrecision"
                  stroke={STROKE_SECTION}
                  strokeLinejoin="round"
                  className={`bloomfield-stadium-section venue-map-section${isAvailable ? ' is-clickable' : ' is-disabled'}${isHi ? ' is-selected' : ''}`}
                  onMouseEnter={isAvailable ? () => handleBlockEnter(sid) : undefined}
                  onMouseLeave={isAvailable ? handleBlockLeave : undefined}
                  onClick={isAvailable ? () => handleBlockClick(sid) : undefined}
                  role="button"
                  tabIndex={isAvailable ? 0 : undefined}
                  aria-label={ariaLabel}
                  aria-pressed={isAvailable ? isHi : undefined}
                  aria-disabled={isAvailable ? undefined : true}
                  onKeyDown={isAvailable ? activateOnKey(() => handleBlockClick(sid)) : undefined}
                />
              );
            })}

            {safeSectionWedges.map((sec) => {
              if (!isRenderableWedge(sec)) return null;
              const sid = String(sec.id);
              const status = blockStatusById[sid] || 'empty';
              const has = status !== 'empty';
              const pin = pinsByBlock[sid];
              const priceLine = pin?.priceLine ?? '';

              if (has && pin && priceLine) {
                return (
                  <BloomfieldMapPriceTag
                    key={`lbl-${sid}`}
                    cx={sec.cx}
                    cy={sec.cy}
                    priceLine={priceLine}
                    metrics={menoraPriceTagMetrics(100, 38, priceLine)}
                    offsetX={14}
                    offsetY={-14}
                    variant={pin.isTaken || status === 'taken' ? 'taken' : 'available'}
                    bestDeal={pin.isBestPrice}
                  />
                );
              }

              return (
                <text
                  key={`lbl-${sid}`}
                  x={sec.cx}
                  y={sec.cy}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fill={TEXT_SECTION_MUTED}
                  fontSize="8.5"
                  fontWeight="600"
                  fontFamily="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
                  style={{
                    pointerEvents: 'none',
                    userSelect: 'none',
                    writingMode: 'horizontal-tb',
                    letterSpacing: '0.02em',
                    textRendering: 'geometricPrecision',
                  }}
                >
                  {sec.faceLabel}
                </text>
              );
            })}

            <rect
              x={PITCH_X + 2}
              y={PITCH_Y + 2}
              width={PITCH_W - 4}
              height={PITCH_H - 4}
              rx={PITCH_RX - 1}
              ry={PITCH_RY - 1}
              fill={PITCH_GRASS}
              stroke={LINE_WHITE}
              strokeWidth="1.25"
            />

            <line
              x1={CX}
              y1={PITCH_Y}
              x2={CX}
              y2={PITCH_Y + PITCH_H}
              stroke={LINE_WHITE}
              strokeWidth="1.25"
            />

            <circle
              cx={CX}
              cy={CY}
              r={centerCircleR}
              fill="none"
              stroke={LINE_WHITE}
              strokeWidth="1.25"
            />

            <rect
              x={CX - 72}
              y={PITCH_Y - 30}
              width={144}
              height={24}
              rx={12}
              ry={12}
              fill="url(#bf-stage-gradient)"
              stroke="#1e40af"
              strokeWidth="1"
            />
            <text
              x={CX}
              y={PITCH_Y - 18}
              textAnchor="middle"
              dominantBaseline="central"
              fill="#ffffff"
              fontSize="10.5"
              fontWeight="800"
              style={{ pointerEvents: 'none', userSelect: 'none', direction: 'rtl' }}
            >
              במה
            </text>

            <rect
              x={CX - penW / 2}
              y={PITCH_Y}
              width={penW}
              height={penD}
              fill="none"
              stroke={LINE_WHITE}
              strokeWidth="1.25"
            />
            <rect
              x={CX - penW / 2}
              y={PITCH_Y + PITCH_H - penD}
              width={penW}
              height={penD}
              fill="none"
              stroke={LINE_WHITE}
              strokeWidth="1.25"
            />

          </svg>
        </div>
      </div>
    </div>
      <MapLegend />
      <MapLiveRegion message={selectedLabel} />
    </div>
  );
}
