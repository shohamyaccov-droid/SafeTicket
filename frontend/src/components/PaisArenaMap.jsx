/* eslint-disable react/prop-types -- project does not use PropTypes consistently */
import { useMemo, useCallback, useState } from 'react';
import { useVenueMapPanZoom } from '../hooks/useVenueMapPanZoom';
import { getTicketPrice, formatListingMoney, resolveTicketCurrency } from '../utils/priceFormat';
import {
  PAIS_ARENA_VIEWBOX,
  PAIS_ARENA_OUTLINE_D,
  PAIS_ARENA_STAGE_D,
  PAIS_ARENA_STAGE,
  PAIS_ARENA_SECTIONS,
} from '../utils/paisArenaInteractiveGeometry';
import { extractPaisArenaSectionId, paisArenaSectionTooltip } from '../utils/paisArenaSectionMap';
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

const HATCH_ID = 'pais-no-tickets';
const STROKE_BASE = '#ffffff';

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

function sectionIdFromRow(row) {
  return row?.pais?.sectionId || extractPaisArenaSectionId(row?.firstTicket) || null;
}

function PaisArenaPriceTag({ cx, cy, priceLine, isTaken, inverted, best }) {
  const w = 80;
  const h = 28;
  return (
    <foreignObject x={cx - w / 2} y={cy - h / 2} width={w} height={h} style={{ overflow: 'visible' }}>
      <div
        xmlns="http://www.w3.org/1999/xhtml"
        className={`pointer-events-none flex h-full w-full items-center justify-center rounded-full border px-2 text-[11px] font-extrabold tracking-tight shadow-sm ${
          isTaken
            ? 'border-slate-300 bg-slate-200 text-slate-500'
            : inverted
              ? 'border-orange-600 bg-orange-500 text-white'
              : 'border-orange-400 bg-orange-50 text-orange-800'
        }`}
        style={{ direction: 'ltr' }}
      >
        {priceLine}
      </div>
      {best && !isTaken ? (
        <div
          xmlns="http://www.w3.org/1999/xhtml"
          className="venue-map-best-badge pointer-events-none absolute left-1/2 -top-3 -translate-x-1/2 whitespace-nowrap rounded-full px-1.5 text-[9px] font-extrabold leading-4 text-white"
          style={{ background: '#c9773a' }}
        >
          הכי זול
        </div>
      ) : null}
    </foreignObject>
  );
}

export default function PaisArenaMap({
  rows = [],
  tickets,
  availableSections,
  highlightStableId = null,
  selectedSectionId = null,
  onSelectGroup,
  onSectionSelect,
  onHoverGroup,
}) {
  const [pinHoverId, setPinHoverId] = useState(null);
  const panZoom = useVenueMapPanZoom({ minScale: 0.7, maxScale: 2.6, zoomStep: 0.14 });

  const resolvedRows = useMemo(() => {
    if (Array.isArray(rows) && rows.length) return rows;
    if (!Array.isArray(tickets)) return [];
    return tickets.map((group, i) => ({
      stableId: group?.id ?? `g-${i}`,
      group,
      firstTicket: group?.tickets?.[0] ?? group,
      pais: { sectionId: extractPaisArenaSectionId(group?.tickets?.[0] ?? group) },
    }));
  }, [rows, tickets]);

  const blockRowsById = useMemo(() => {
    const m = {};
    for (const r of resolvedRows) {
      const bid = sectionIdFromRow(r);
      if (!bid) continue;
      if (!m[bid]) m[bid] = [];
      m[bid].push(r);
    }
    if (availableSections && typeof availableSections === 'object') {
      for (const [key, meta] of Object.entries(availableSections)) {
        if (!m[key] && meta) {
          m[key] = [];
        }
      }
    }
    return m;
  }, [resolvedRows, availableSections]);

  const blockStatusById = useMemo(() => {
    const status = {};
    for (const [k, list] of Object.entries(blockRowsById)) {
      status[k] = classifyMapBlockRows(list);
    }
    if (availableSections && typeof availableSections === 'object') {
      for (const [key, meta] of Object.entries(availableSections)) {
        if (meta && !status[key]) status[key] = 'available';
      }
    }
    return status;
  }, [blockRowsById, availableSections]);

  const highlightBlockId = useMemo(() => {
    if (highlightStableId == null || highlightStableId === '') return null;
    const hit = resolvedRows.find((r) => String(r.stableId) === String(highlightStableId));
    return hit ? sectionIdFromRow(hit) : null;
  }, [resolvedRows, highlightStableId]);

  const firstRowInBlock = useCallback(
    (blockId) => {
      const list = blockRowsById[String(blockId)] ?? [];
      return pickCheapestRow(list, { buyableOnly: true }) ?? pickCheapestRow(list) ?? undefined;
    },
    [blockRowsById],
  );

  const pins = useMemo(() => {
    const out = [];
    for (const sec of PAIS_ARENA_SECTIONS) {
      const list = blockRowsById[sec.id] ?? [];
      const status = blockStatusById[sec.id] || 'empty';
      if (status === 'empty' && !list.length) continue;
      if (status === 'taken') {
        out.push({
          id: sec.id,
          cx: sec.cx,
          cy: sec.cy,
          priceLine: MAP_TAKEN_BUBBLE_LABEL,
          price: null,
          count: 0,
          currency: 'ILS',
          isTaken: true,
          stableId: list[0]?.stableId,
        });
        continue;
      }
      if (status !== 'available') continue;
      const rep = pickCheapestRow(list, { buyableOnly: true });
      const t = rep?.firstTicket;
      const raw = t ? parseFloat(getTicketPrice(t)) : Number(availableSections?.[sec.id]?.minPrice);
      const cur = t ? resolveTicketCurrency(t) : 'ILS';
      const priceLabel = Number.isFinite(raw) ? formatListingMoney(raw, cur) : null;
      if (!priceLabel && !availableSections?.[sec.id]) continue;
      out.push({
        id: sec.id,
        cx: sec.cx,
        cy: sec.cy,
        priceLine: priceLabel || '₪—',
        price: Number.isFinite(raw) ? raw : null,
        count: list.filter(mapRowIsBuyable).reduce((n, r) => n + (Number(r.group?.available_count) || 0), 0),
        currency: cur,
        isTaken: false,
        stableId: rep?.stableId,
      });
    }
    return out;
  }, [blockRowsById, blockStatusById, availableSections]);

  const pinById = useMemo(() => {
    const m = {};
    for (const p of pins) m[p.id] = p;
    return m;
  }, [pins]);

  const tiers = useMemo(
    () => computePriceTiers(pins.filter((p) => !p.isTaken).map((p) => p.price)),
    [pins]
  );

  /** Single cheapest section gets the "הכי זול" badge (first on ties). */
  const bestPinId = useMemo(() => {
    const floor = cheapestPrice(pins.filter((p) => !p.isTaken).map((p) => p.price));
    if (floor == null) return null;
    return pins.find((p) => !p.isTaken && p.price === floor)?.id ?? null;
  }, [pins]);

  const sectionAria = (sec) => {
    const pin = pinById[sec.id];
    const available = blockStatusById[sec.id] === 'available';
    const name = sec.kind === 'vip' ? 'VIP' : paisArenaSectionTooltip(sec.id) || sec.label || sec.id;
    return formatSectionAriaLabel({
      name,
      prefix: '',
      minPrice: available ? pin?.price : null,
      count: available ? pin?.count : 0,
      currencySymbol: currencySymbol(pin?.currency || 'ILS'),
    });
  };

  const selectedLabel = useMemo(() => {
    const sel = selectedSectionId || highlightBlockId;
    if (!sel) return '';
    const sec = PAIS_ARENA_SECTIONS.find((x) => x.id === sel);
    if (!sec) return '';
    return formatSelectionAnnouncement(sectionAria(sec));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedSectionId, highlightBlockId, pinById, blockStatusById]);

  const hasSelection = Boolean(selectedSectionId || highlightBlockId);

  const handleEnter = (blockId) => {
    if (blockStatusById[blockId] !== 'available') return;
    const first = firstRowInBlock(blockId);
    onHoverGroup?.(first?.stableId ?? null);
  };

  const handleClick = (blockId) => {
    if (onSectionSelect) {
      onSectionSelect(blockId);
      return;
    }
    if (blockStatusById[blockId] !== 'available') return;
    const first = firstRowInBlock(blockId);
    if (first) onSelectGroup?.(first.stableId);
  };

  const renderSectionPath = (sec) => {
    const status = blockStatusById[sec.id] || 'empty';
    const isAvailable = status === 'available';
    const isTaken = status === 'taken';
    const isHi = selectedSectionId === sec.id || (highlightBlockId === sec.id && isAvailable);
    const tooltip = sec.kind === 'vip' ? 'VIP' : paisArenaSectionTooltip(sec.id);
    const tier = isAvailable ? getPriceTier(pinById[sec.id]?.price, tiers) : 0;
    const fill = isAvailable ? MAP_TIER_FILLS[tier] : `url(#${HATCH_ID})`;
    return (
      <path
        key={sec.id}
        id={sec.id}
        data-section-id={sec.id}
        data-section-label={tooltip}
        data-tier={isAvailable ? tier : undefined}
        d={sec.d}
        fill={fill}
        stroke={STROKE_BASE}
        strokeLinejoin="round"
        className={`venue-map-section${isTaken ? ' is-disabled' : ' is-clickable'}${isHi ? ' is-selected' : ''}`}
        onMouseEnter={isAvailable ? () => handleEnter(sec.id) : undefined}
        onMouseLeave={isAvailable ? () => onHoverGroup?.(null) : undefined}
        onClick={isTaken ? undefined : () => handleClick(sec.id)}
        role="button"
        tabIndex={isTaken ? undefined : 0}
        aria-label={sectionAria(sec)}
        aria-pressed={isTaken ? undefined : isHi}
        aria-disabled={isAvailable || isHi ? undefined : true}
        onKeyDown={isTaken ? undefined : activateOnKey(() => handleClick(sec.id))}
      >
        {tooltip ? <title>{tooltip}</title> : null}
      </path>
    );
  };

  return (
    <div className="pais-map-shell w-full">
    <div className="relative w-full max-h-[min(560px,74vh)] min-h-[240px] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm aspect-[402/349]">
      <div className="absolute bottom-2 right-2 z-[5] flex flex-col gap-1 rounded-md bg-white/95 px-2 py-1.5 text-[11px] font-semibold text-slate-700 shadow-md" dir="rtl">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm border border-slate-300 bg-[#f3f4f6]" aria-hidden="true" />
          תחתון (אולם)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm border border-indigo-400 bg-[#e0e7ff]" aria-hidden="true" />
          עליון (יציע)
        </span>
      </div>
      <MapZoomControls onZoomIn={panZoom.zoomIn} onZoomOut={panZoom.zoomOut} onReset={panZoom.resetView} />

      <div
        className="absolute inset-0 cursor-grab active:cursor-grabbing"
        style={{ touchAction: 'pan-y pinch-zoom' }}
        onPointerDown={panZoom.onPointerDown}
        onPointerMove={panZoom.onPointerMove}
        onPointerUp={panZoom.onPointerUp}
        onPointerCancel={panZoom.onPointerUp}
        role="application"
        aria-label="מפת פיס ארנה ירושלים — גרירה, זום, בחירת גוש"
      >
        <div className="flex h-full w-full items-center justify-center will-change-transform" style={panZoom.transformStyle}>
          <svg
            viewBox={PAIS_ARENA_VIEWBOX}
            className={`h-auto w-full max-h-full max-w-full select-none${hasSelection ? ' venue-map--has-selection' : ''}`}
            preserveAspectRatio="xMidYMid meet"
            role="group"
            aria-label="מפת ישיבה אינטראקטיבית — פיס ארנה ירושלים"
          >
            <MapHatchDefs id={HATCH_ID} size={5} />
            <rect width="402" height="349" fill="#ffffff" />
            <path d={PAIS_ARENA_OUTLINE_D} fill="#f8fafc" stroke="#94a3b8" strokeWidth="1.4" />

            {PAIS_ARENA_SECTIONS.filter((sec) => sec.kind === 'vip').map((sec) => renderSectionPath(sec))}
            {PAIS_ARENA_SECTIONS.filter((sec) => sec.kind !== 'vip').map((sec) => renderSectionPath(sec))}

            <path d={PAIS_ARENA_STAGE_D} fill="#111827" stroke="#0f172a" strokeWidth="1.2" />
            <text
              x={PAIS_ARENA_STAGE.cx}
              y={PAIS_ARENA_STAGE.cy}
              textAnchor="middle"
              dominantBaseline="middle"
              fill="#f8fafc"
              fontSize="9"
              fontWeight="800"
              fontFamily="system-ui, sans-serif"
              style={{ pointerEvents: 'none', direction: 'rtl' }}
            >
              במה
            </text>

            {PAIS_ARENA_SECTIONS.filter((s) => s.label && s.kind !== 'vip').map((sec) => {
              const available = blockStatusById[sec.id] === 'available';
              return (
                <text
                  key={`lbl-${sec.id}`}
                  x={sec.cx}
                  y={sec.cy + (pins.some((p) => p.id === sec.id) ? 10 : 0)}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fill={available ? MAP_TIER_LABEL_COLORS[getPriceTier(pinById[sec.id]?.price, tiers)] : '#475569'}
                  fontSize="8"
                  fontWeight="700"
                  style={{ pointerEvents: 'none', userSelect: 'none' }}
                >
                  {sec.label}
                </text>
              );
            })}

            {pins.map((p) => {
              const inverted =
                (highlightStableId != null && String(p.stableId) === String(highlightStableId))
                || (pinHoverId != null && String(p.stableId) === String(pinHoverId));
              return (
                <g
                  key={`pin-${p.id}`}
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
                  <PaisArenaPriceTag
                    cx={p.cx}
                    cy={p.cy - 8}
                    priceLine={p.priceLine}
                    isTaken={p.isTaken}
                    inverted={inverted}
                    best={bestPinId === p.id}
                  />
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
