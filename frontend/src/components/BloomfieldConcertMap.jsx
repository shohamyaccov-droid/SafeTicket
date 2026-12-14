/* eslint-disable react/prop-types -- project does not use PropTypes consistently */
import { useMemo, useCallback } from 'react';
import { useVenueMapPanZoom } from '../hooks/useVenueMapPanZoom';
import { getTicketPrice, formatListingMoney, resolveTicketCurrency } from '../utils/priceFormat';
import {
  CONCERT_BLOCKS,
  CONCERT_BLOCK_COUNT,
  CONCERT_SPACERS,
  STAGE_RECT,
  STAGE_LABEL_CX,
  STAGE_LABEL_CY,
  concertBlockPolygonPoints,
} from '../utils/bloomfieldConcertGeometry';
import './BloomfieldStadiumMap.css';
import './BloomfieldConcertMap.css';
import BloomfieldMapPriceTag from './BloomfieldMapPriceTag';
import {
  MAP_TAKEN_BUBBLE_LABEL,
  MAP_TIER_FILLS,
  MAP_TIER_LABEL_COLORS,
  classifyMapBlockRows,
  mapRowIsBuyable,
  computePriceTiers,
  getPriceTier,
  cheapestPrice,
  formatSectionAriaLabel,
  formatSelectionAnnouncement,
  activateOnKey,
} from '../utils/mapSectionStatus';
import { currencySymbol } from '../utils/priceFormat';
import { MapHatchDefs, MapZoomControls, MapLegend, MapLiveRegion } from './VenueMapChrome';

const HATCH_ID = 'bf-concert-no-tickets';
const STROKE_SECTION = '#ffffff';

function blockCenter(b) {
  return { cx: b.x + b.w / 2, cy: b.y + b.h / 2 };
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

const VIEWBOX_PADDING = 40;

function computeTightViewBox() {
  let minX = STAGE_RECT.x;
  let minY = STAGE_RECT.y;
  let maxX = STAGE_RECT.x + STAGE_RECT.w;
  let maxY = STAGE_RECT.y + STAGE_RECT.h;

  for (const b of CONCERT_BLOCKS) {
    minX = Math.min(minX, b.x);
    minY = Math.min(minY, b.y);
    maxX = Math.max(maxX, b.x + b.w);
    maxY = Math.max(maxY, b.y + b.h);
  }
  for (const s of CONCERT_SPACERS) {
    minX = Math.min(minX, s.x);
    minY = Math.min(minY, s.y);
    maxX = Math.max(maxX, s.x + s.w);
    maxY = Math.max(maxY, s.y + s.h);
  }

  const vbX = minX - VIEWBOX_PADDING;
  const vbY = minY - VIEWBOX_PADDING;
  const vbW = maxX - minX + VIEWBOX_PADDING * 2;
  const vbH = maxY - minY + VIEWBOX_PADDING * 2;
  return {
    vbX,
    vbY,
    vbW,
    vbH,
    viewBoxStr: `${vbX} ${vbY} ${vbW} ${vbH}`,
  };
}

export default function BloomfieldConcertMap({
  rows = [],
  highlightStableId = null,
  onSelectGroup,
  onHoverGroup,
}) {
  const panZoom = useVenueMapPanZoom({ minScale: 0.65, maxScale: 2.8, zoomStep: 0.14 });

  const { viewBoxStr, vbX, vbY, vbW, vbH } = useMemo(() => computeTightViewBox(), []);

  const blockRowsById = useMemo(() => {
    const m = {};
    for (const r of rows) {
      const bid = r.bloomfield?.blockId;
      if (bid == null || bid === '') continue;
      const k = String(bid);
      if (!m[k]) m[k] = [];
      m[k].push(r);
    }
    return m;
  }, [rows]);

  const blockStatusById = useMemo(() => {
    const status = {};
    for (const [k, list] of Object.entries(blockRowsById)) {
      status[k] = classifyMapBlockRows(list);
    }
    return status;
  }, [blockRowsById]);

  const blocksWithListings = useMemo(
    () => new Set(Object.keys(blockStatusById).filter((k) => blockStatusById[k] !== 'empty')),
    [blockStatusById]
  );

  const blocksAvailable = useMemo(
    () => new Set(Object.keys(blockStatusById).filter((k) => blockStatusById[k] === 'available')),
    [blockStatusById]
  );

  const highlightBlockId = useMemo(() => {
    if (highlightStableId == null || highlightStableId === '') return null;
    const hit = rows.find((r) => String(r.stableId) === String(highlightStableId));
    const raw = hit?.bloomfield?.blockId;
    return raw != null && raw !== '' ? String(raw) : null;
  }, [rows, highlightStableId]);

  /** Per-block min price, count and currency for buyable blocks. */
  const blockInfoById = useMemo(() => {
    const out = {};
    for (const [k, list] of Object.entries(blockRowsById)) {
      if (blockStatusById[k] !== 'available') continue;
      const rep = pickCheapestRow(list, { buyableOnly: true });
      if (!rep) continue;
      const raw = parseFloat(getTicketPrice(rep.firstTicket));
      out[k] = {
        price: Number.isFinite(raw) ? raw : null,
        count: list.filter(mapRowIsBuyable).reduce((n, r) => n + (Number(r.group?.available_count) || 0), 0),
        currency: resolveTicketCurrency(rep.firstTicket),
      };
    }
    return out;
  }, [blockRowsById, blockStatusById]);

  const tiers = useMemo(
    () => computePriceTiers(Object.values(blockInfoById).map((i) => i.price)),
    [blockInfoById]
  );

  /** Single cheapest block gets the "הכי זול" badge (first one on ties). */
  const bestBlockId = useMemo(() => {
    const floor = cheapestPrice(Object.values(blockInfoById).map((i) => i.price));
    if (floor == null) return null;
    return CONCERT_BLOCKS.map((b) => String(b.id)).find((id) => blockInfoById[id]?.price === floor) ?? null;
  }, [blockInfoById]);

  const selectedLabel = useMemo(() => {
    if (!highlightBlockId) return '';
    const b = CONCERT_BLOCKS.find((x) => String(x.id) === highlightBlockId);
    const info = blockInfoById[highlightBlockId];
    return formatSelectionAnnouncement(
      formatSectionAriaLabel({
        name: b?.label ?? highlightBlockId,
        minPrice: info?.price,
        count: info?.count,
        currencySymbol: currencySymbol(info?.currency || 'ILS'),
      })
    );
  }, [highlightBlockId, blockInfoById]);

  const firstRowInBlock = useCallback(
    (blockId) => {
      const list = blockRowsById[String(blockId)] ?? [];
      return pickCheapestRow(list, { buyableOnly: true }) ?? pickCheapestRow(list) ?? undefined;
    },
    [blockRowsById]
  );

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

  return (
    <div className="bloomfield-map-shell">
    <div className="bloomfield-map-root relative h-full w-full min-h-[300px] max-h-[min(85vh,920px)] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <MapZoomControls onZoomIn={panZoom.zoomIn} onZoomOut={panZoom.zoomOut} onReset={panZoom.resetView} />

      <div
        className="absolute inset-0 cursor-grab active:cursor-grabbing"
        style={{ touchAction: 'pan-y pinch-zoom' }}
        onPointerDown={panZoom.onPointerDown}
        onPointerMove={panZoom.onPointerMove}
        onPointerUp={panZoom.onPointerUp}
        onPointerCancel={panZoom.onPointerUp}
        role="application"
        aria-label="מפת הושבה — הופעה בבלומפילד — גרירה להזזה, פלוס ומינוס לזום"
      >
        <div className="flex h-full w-full items-center justify-center will-change-transform" style={panZoom.transformStyle}>
          <svg
            viewBox={viewBoxStr}
            width="100%"
            height="auto"
            className={`block h-auto w-full max-h-full max-w-full select-none${highlightBlockId ? ' venue-map--has-selection' : ''}`}
            preserveAspectRatio="xMidYMid meet"
            role="group"
            aria-label="מפת הושבה — אצטדיון בלומפילד — הופעה"
          >
            <MapHatchDefs id={HATCH_ID} size={26} />
            <defs>
              <filter id="bfc-seat-soft" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="2" stdDeviation="3" floodColor="#0f172a" floodOpacity="0.08" />
              </filter>
              <linearGradient id="bfc-stage-gradient" x1="0%" y1="0%" x2="0%" y2="100%">
                <stop offset="0%" stopColor="#4f46e5" />
                <stop offset="100%" stopColor="#1e293b" />
              </linearGradient>
            </defs>

            <rect x={vbX} y={vbY} width={vbW} height={vbH} fill="#ffffff" />

            <rect
              x={STAGE_RECT.x}
              y={STAGE_RECT.y}
              width={STAGE_RECT.w}
              height={STAGE_RECT.h}
              rx={12}
              ry={12}
              fill="url(#bfc-stage-gradient)"
              stroke="#312e81"
              strokeWidth="3"
              filter="url(#bfc-seat-soft)"
            />
            <text
              x={STAGE_LABEL_CX}
              y={STAGE_LABEL_CY}
              textAnchor="middle"
              dominantBaseline="central"
              fill="#ffffff"
              fontSize="28"
              fontWeight="800"
              fontFamily="system-ui, sans-serif"
              style={{ pointerEvents: 'none', userSelect: 'none' }}
            >
              במה
            </text>

            {CONCERT_SPACERS.map((s, idx) => {
              const pts = [
                [s.x + 2, s.y + 2],
                [s.x + s.w - 2, s.y + 2],
                [s.x + s.w - 1, s.y + s.h - 2],
                [s.x + 1, s.y + s.h - 2],
              ]
                .map((p) => `${p[0]},${p[1]}`)
                .join(' ');
              return (
                <polygon key={`spacer-${idx}`} className="bloomfield-concert-map__spacer" points={pts} />
              );
            })}

            {CONCERT_BLOCKS.map((b) => {
              const sid = String(b.id);
              const status = blockStatusById[sid] || 'empty';
              const has = status !== 'empty';
              const isTaken = status === 'taken';
              const isAvailable = status === 'available';
              const isHi = highlightBlockId === sid && isAvailable;
              const info = isAvailable ? blockInfoById[sid] : undefined;
              const raw = info?.price ?? NaN;
              const tier = isAvailable ? getPriceTier(info?.price, tiers) : 0;
              const fill = isAvailable ? MAP_TIER_FILLS[tier] : `url(#${HATCH_ID})`;
              const cur = info?.currency || 'ILS';
              const priceLine = isTaken
                ? MAP_TAKEN_BUBBLE_LABEL
                : has && Number.isFinite(raw)
                  ? formatListingMoney(raw, cur)
                  : '';
              const pts = concertBlockPolygonPoints(b);
              const { cx, cy } = blockCenter(b);
              const ariaLabel = formatSectionAriaLabel({
                name: b.label,
                minPrice: isAvailable ? info?.price : null,
                count: isAvailable ? info?.count : 0,
                currencySymbol: currencySymbol(cur),
              });

              return (
                <g key={sid}>
                  <polygon
                    data-section-id={sid}
                    data-tier={isAvailable ? tier : undefined}
                    points={pts}
                    fill={fill}
                    stroke={STROKE_SECTION}
                    strokeLinejoin="round"
                    className={`bloomfield-concert-map__seat venue-map-section${
                      isAvailable ? ' bloomfield-concert-map__seat--listed is-clickable' : ' is-disabled'
                    }${isTaken ? ' bloomfield-concert-map__seat--taken' : ''}${isHi ? ' is-selected' : ''}`}
                    onMouseEnter={isAvailable ? () => handleBlockEnter(sid) : undefined}
                    onMouseLeave={isAvailable ? handleBlockLeave : undefined}
                    onClick={isAvailable ? () => handleBlockClick(sid) : undefined}
                    role="button"
                    tabIndex={isAvailable ? 0 : undefined}
                    onKeyDown={isAvailable ? activateOnKey(() => handleBlockClick(sid)) : undefined}
                    aria-label={ariaLabel}
                    aria-pressed={isAvailable ? isHi : undefined}
                    aria-disabled={isAvailable ? undefined : true}
                  />
                  <text
                    className="bloomfield-concert-map__seat-label"
                    x={cx}
                    y={cy}
                    textAnchor="middle"
                    dominantBaseline="middle"
                    fill={isAvailable ? MAP_TIER_LABEL_COLORS[tier] : '#334155'}
                    fontSize={sid.length > 3 ? 28 : 32}
                    fontWeight="800"
                    fontFamily="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
                    style={{ pointerEvents: 'none' }}
                  >
                    {b.label}
                  </text>
                  {has && priceLine ? (
                    <BloomfieldMapPriceTag
                      cx={cx}
                      cy={cy}
                      priceLine={priceLine}
                      width={b.w}
                      height={b.h}
                      offsetX={Math.min(40, b.w * 0.34)}
                      offsetY={-Math.min(36, b.h * 0.42)}
                      variant={isTaken ? 'taken' : 'available'}
                      bestDeal={bestBlockId === sid}
                    />
                  ) : null}
                </g>
              );
            })}
          </svg>
        </div>
      </div>
    </div>

      <MapLegend />
      <p className="bloomfield-map-legend__meta" style={{ margin: 0, padding: '0 0.65rem', fontSize: '0.7rem', color: '#475569' }}>
        {CONCERT_BLOCK_COUNT} גושים · פריסת הופעה
      </p>
      <MapLiveRegion message={selectedLabel} />
    </div>
  );
}
