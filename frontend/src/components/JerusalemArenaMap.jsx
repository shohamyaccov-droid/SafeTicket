/* eslint-disable react/prop-types -- project does not use PropTypes consistently */
import { useState, useMemo, useCallback } from 'react';
import { useVenueMapPanZoom } from '../hooks/useVenueMapPanZoom';
import { getTicketPrice, formatListingMoney, resolveTicketCurrency } from '../utils/priceFormat';
import {
  VIEW_W,
  VIEW_H,
  CX,
  CY,
  SECTION_WEDGES,
  COURT_X,
  COURT_Y,
  COURT_W,
  COURT_H,
  COURT_RX,
  ARENA_FLOOR_RX,
  ARENA_FLOOR_RY,
} from '../utils/jerusalemArenaGeometry';
import {
  MAP_TAKEN_BUBBLE_LABEL,
  MAP_TIER_FILLS,
  MAP_TIER_LABEL_COLORS,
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
import './BloomfieldStadiumMap.css';

const HATCH_ID = 'ja-no-tickets';
const STROKE_SECTION = '#ffffff';
const COURT_WOOD = '#d4a574';
const COURT_STROKE = '#b88652';
const LINE_COURT = '#92400e';
const PIN_INVERTED = '#222222';
const TEXT_SECTION_MUTED = '#475569';
const ROSE_600 = '#e11d48';
const BEST_BADGE_FILL = '#c9773a';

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

function globalMinListingPrice(rows) {
  let minP = Infinity;
  for (const row of rows) {
    if (!mapRowIsBuyable(row)) continue;
    const raw = parseFloat(getTicketPrice(row.firstTicket));
    if (Number.isFinite(raw) && raw < minP) minP = raw;
  }
  return minP;
}

function layoutPins(rows) {
  const floorPrice = globalMinListingPrice(rows);
  const byBlock = {};
  for (const row of rows) {
    const bid = row.jerusalem?.blockId;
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

export default function JerusalemArenaMap({
  rows = [],
  highlightStableId = null,
  onSelectGroup,
  onHoverGroup,
}) {
  const [pinHoverId, setPinHoverId] = useState(null);
  const panZoom = useVenueMapPanZoom({ minScale: 0.65, maxScale: 2.8, zoomStep: 0.14 });

  const blockStatusById = useMemo(() => {
    const byBlock = {};
    for (const r of rows) {
      const bid = r.jerusalem?.blockId;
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
    const raw = hit?.jerusalem?.blockId;
    return raw != null && raw !== '' ? String(raw) : null;
  }, [rows, highlightStableId]);

  const pins = useMemo(() => layoutPins(rows), [rows]);

  const pinByBlock = useMemo(() => {
    const m = {};
    for (const p of pins) m[p.blockId] = p;
    return m;
  }, [pins]);

  const tiers = useMemo(
    () => computePriceTiers(pins.filter((p) => !p.isTaken).map((p) => p.price)),
    [pins]
  );

  const selectedLabel = useMemo(() => {
    if (!highlightBlockId) return '';
    const pin = pinByBlock[highlightBlockId];
    const sec = SECTION_WEDGES.find((w) => String(w.id) === highlightBlockId);
    return formatSelectionAnnouncement(
      formatSectionAriaLabel({
        name: sec?.faceLabel ?? highlightBlockId,
        minPrice: pin?.price,
        count: pin?.count,
        currencySymbol: currencySymbol(pin?.currency || 'ILS'),
      })
    );
  }, [highlightBlockId, pinByBlock]);

  const firstRowInBlock = useCallback((blockId) => {
    const b = String(blockId);
    const list = rows.filter((r) => String(r.jerusalem?.blockId ?? '') === b);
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

  const centerCircleR = Math.min(COURT_W, COURT_H) * 0.12;
  const penW = COURT_W * 0.42;
  const penD = COURT_H * 0.2;

  const pinInverted = (stableId) =>
    (highlightStableId != null && String(stableId) === String(highlightStableId)) ||
    (pinHoverId != null && String(stableId) === String(pinHoverId));

  return (
    <div className="bloomfield-map-shell">
    <div className="bloomfield-map-root relative w-full aspect-[800/600] max-h-[min(540px,74vh)] min-h-[260px] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <MapZoomControls onZoomIn={panZoom.zoomIn} onZoomOut={panZoom.zoomOut} onReset={panZoom.resetView} />

      <div
        className="absolute inset-0 cursor-grab touch-none active:cursor-grabbing"
        onPointerDown={panZoom.onPointerDown}
        onPointerMove={panZoom.onPointerMove}
        onPointerUp={panZoom.onPointerUp}
        onPointerCancel={panZoom.onPointerUp}
        role="application"
        aria-label="מפת פיס ארנה ירושלים — גרירה להזזה, זום עם פלוס ומינוס"
      >
        <div
          className="flex h-full w-full items-center justify-center will-change-transform"
          style={panZoom.transformStyle}
        >
          <svg
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            className={`h-auto w-full max-h-full max-w-full select-none${highlightBlockId ? ' venue-map--has-selection' : ''}`}
            preserveAspectRatio="xMidYMid meet"
            role="group"
            aria-label="מפת ישיבה — פיס ארנה ירושלים"
          >
            <MapHatchDefs id={HATCH_ID} size={7} />
            <defs>
              <filter id="ja-pin-shadow" x="-40%" y="-40%" width="180%" height="180%">
                <feDropShadow dx="0" dy="2" stdDeviation="3" floodColor="#000000" floodOpacity="0.12" />
              </filter>
            </defs>

            <rect width={VIEW_W} height={VIEW_H} fill="#ffffff" />

            <ellipse
              cx={CX}
              cy={CY}
              rx={ARENA_FLOOR_RX}
              ry={ARENA_FLOOR_RY}
              fill="#f3f4f6"
              stroke="#e5e7eb"
              strokeWidth="2"
            />

            <rect
              x={COURT_X}
              y={COURT_Y}
              width={COURT_W}
              height={COURT_H}
              rx={COURT_RX}
              fill={COURT_WOOD}
              stroke={COURT_STROKE}
              strokeWidth="2"
            />

            <ellipse cx={CX} cy={CY} rx={centerCircleR} ry={centerCircleR} fill="none" stroke={LINE_COURT} strokeWidth="2" />
            <line x1={CX} y1={COURT_Y} x2={CX} y2={COURT_Y + COURT_H} stroke={LINE_COURT} strokeWidth="2" strokeDasharray="4,4" />
            <line x1={COURT_X} y1={COURT_Y + 60} x2={COURT_X + 80} y2={COURT_Y + 60} stroke={LINE_COURT} strokeWidth="1.5" />
            <line x1={COURT_X} y1={COURT_Y + 100} x2={COURT_X + 80} y2={COURT_Y + 100} stroke={LINE_COURT} strokeWidth="1.5" />
            <line
              x1={COURT_X + COURT_W - 80}
              y1={COURT_Y + 60}
              x2={COURT_X + COURT_W}
              y2={COURT_Y + 60}
              stroke={LINE_COURT}
              strokeWidth="1.5"
            />
            <line
              x1={COURT_X + COURT_W - 80}
              y1={COURT_Y + 100}
              x2={COURT_X + COURT_W}
              y2={COURT_Y + 100}
              stroke={LINE_COURT}
              strokeWidth="1.5"
            />
            <rect
              x={CX - penW / 2}
              y={COURT_Y}
              width={penW}
              height={penD}
              fill="none"
              stroke={LINE_COURT}
              strokeWidth="1.25"
            />
            <rect
              x={CX - penW / 2}
              y={COURT_Y + COURT_H - penD}
              width={penW}
              height={penD}
              fill="none"
              stroke={LINE_COURT}
              strokeWidth="1.25"
            />

            {safeSectionWedges.map((sec) => {
              if (!isRenderableWedge(sec)) return null;
              const sid = String(sec.id);
              const status = blockStatusById[sid] || 'empty';
              const isAvailable = status === 'available';
              const isHi = highlightBlockId === sid && isAvailable;
              const pin = pinByBlock[sid];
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
                  className={`venue-map-section${isAvailable ? ' is-clickable' : ' is-disabled'}${isHi ? ' is-selected' : ''}`}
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
              const has = status === 'available';
              const lblTier = has ? getPriceTier(pinByBlock[sid]?.price, tiers) : 0;
              return (
                <text
                  key={`lbl-${sid}`}
                  x={sec.cx}
                  y={sec.cy}
                  textAnchor="middle"
                  dominantBaseline="central"
                  fill={has ? MAP_TIER_LABEL_COLORS[lblTier] : TEXT_SECTION_MUTED}
                  fontSize="8"
                  fontWeight={has ? '800' : '500'}
                  fontFamily="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
                  style={{ pointerEvents: 'none', userSelect: 'none', writingMode: 'horizontal-tb' }}
                >
                  {sec.faceLabel}
                </text>
              );
            })}

            {pins.map((p) => {
              const hasUrgency = Boolean(p.urgency) && !p.isTaken;
              const bodyH = hasUrgency ? 34 : 26;
              const bodyW = p.isTaken ? 88 : 100;
              const pillR = bodyH / 2;
              const bodyTop = -bodyH - 4;
              const inverted = !p.isTaken && pinInverted(p.stableId);
              const bg = p.isTaken ? '#e5e7eb' : inverted ? PIN_INVERTED : '#ffffff';
              const stroke = p.isTaken ? '#9ca3af' : inverted ? '#404040' : '#f3f4f6';
              const lineFill = p.isTaken ? '#6b7280' : inverted ? '#ffffff' : '#000000';
              const urgentFill = inverted ? '#fda4af' : ROSE_600;
              const priceY = hasUrgency ? bodyTop + 12 : bodyTop + bodyH / 2;
              const urgentY = bodyTop + 24;

              return (
                <g
                  key={p.blockId}
                  transform={`translate(${p.x}, ${p.y})`}
                  aria-hidden="true"
                  style={{ cursor: p.isTaken ? 'not-allowed' : 'pointer' }}
                  onMouseEnter={
                    p.isTaken
                      ? undefined
                      : () => {
                          setPinHoverId(p.stableId);
                          onHoverGroup?.(p.stableId);
                        }
                  }
                  onMouseLeave={
                    p.isTaken
                      ? undefined
                      : () => {
                          setPinHoverId(null);
                          onHoverGroup?.(null);
                        }
                  }
                  onClick={
                    p.isTaken
                      ? undefined
                      : (e) => {
                          e.stopPropagation();
                          onSelectGroup?.(p.stableId);
                        }
                  }
                >
                  <g filter="url(#ja-pin-shadow)">
                    <rect
                      x={-bodyW / 2}
                      y={bodyTop}
                      width={bodyW}
                      height={bodyH}
                      rx={pillR}
                      ry={pillR}
                      fill={bg}
                      stroke={stroke}
                      strokeWidth={1}
                    />
                  </g>
                  {p.isBestPrice ? (
                    <g pointerEvents="none" className="venue-map-best-badge">
                      <rect x={-26} y={bodyTop - 16} width={52} height={16} rx={8} ry={8} fill={BEST_BADGE_FILL} />
                      <text
                        x={0}
                        y={bodyTop - 8}
                        textAnchor="middle"
                        dominantBaseline="central"
                        fill="#ffffff"
                        fontSize="10"
                        fontWeight="800"
                      >
                        הכי זול
                      </text>
                    </g>
                  ) : null}
                  <text
                    x={0}
                    y={priceY}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill={lineFill}
                    fontSize="11.5"
                    fontWeight="800"
                    fontFamily="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
                    style={{ pointerEvents: 'none', direction: 'ltr', unicodeBidi: 'isolate' }}
                  >
                    {p.priceLine}
                  </text>
                  {hasUrgency ? (
                    <text
                      x={0}
                      y={urgentY}
                      textAnchor="middle"
                      dominantBaseline="central"
                      fill={urgentFill}
                      fontSize="9.5"
                      fontWeight="600"
                      fontFamily="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
                      style={{ pointerEvents: 'none', lineHeight: 1 }}
                    >
                      {p.urgency}
                    </text>
                  ) : null}
                </g>
              );
            })}
          </svg>
        </div>
      </div>
      <MapLiveRegion message={selectedLabel} />
    </div>
      <MapLegend />
    </div>
  );
}
