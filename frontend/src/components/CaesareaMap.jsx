/* eslint-disable react/prop-types */
import { useState, useCallback, useMemo } from 'react';
import { currencySymbol, formatListingAmountForCurrency } from '../utils/priceFormat';
import {
  VIEWBOX,
  STAGE,
  ARENA_OUTLINE,
  CAESAREA_SECTIONS,
  CAESAREA_SELECTABLE_COUNT,
} from '../utils/caesareaGeometry';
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
import { MapHatchDefs, MapZoomControls, MapLegend, MapLiveRegion } from './VenueMapChrome';
import './InteractiveMenoraMap.css';
import './CaesareaMap.css';

const HATCH_ID = 'caesarea-no-tickets';

const CaesareaMap = ({
  activeSection,
  onSectionClick,
  lowestPrices = {},
  sectionMapStatus = {},
  currencyIso = 'ILS',
}) => {
  const [zoomLevel, setZoomLevel] = useState(1);
  const activeSectionId = activeSection ? String(activeSection).trim() : null;

  const handleZoomIn = useCallback(() => {
    setZoomLevel((prev) => Math.min(prev + 0.2, 2));
  }, []);

  const handleZoomOut = useCallback(() => {
    setZoomLevel((prev) => Math.max(prev - 0.2, 0.5));
  }, []);

  const handleZoomReset = useCallback(() => setZoomLevel(1), []);

  /** Per-section min price (buyable only) -> tiers, cheapest, and aria summaries. */
  const priceById = useMemo(() => {
    const out = {};
    for (const section of CAESAREA_SECTIONS) {
      const meta = sectionMapStatus[section.id];
      if (meta?.status === 'taken') continue;
      const raw = meta?.status === 'available' ? meta.minPrice : lowestPrices[section.id];
      const price = raw !== undefined && raw !== null ? Number(raw) : NaN;
      if (Number.isFinite(price)) out[section.id] = price;
    }
    return out;
  }, [sectionMapStatus, lowestPrices]);
  const tiers = useMemo(() => computePriceTiers(Object.values(priceById)), [priceById]);
  const bestId = useMemo(() => {
    const floor = cheapestPrice(Object.values(priceById));
    if (floor == null) return null;
    return CAESAREA_SECTIONS.find((sec) => priceById[sec.id] === floor)?.id ?? null;
  }, [priceById]);
  const sectionLabel = useCallback(
    (sec) =>
      formatSectionAriaLabel({
        name: sec.id,
        minPrice: priceById[sec.id] ?? null,
        count: null,
        currencySymbol: currencySymbol(currencyIso),
      }),
    [priceById, currencyIso]
  );
  const selectedLabel = useMemo(() => {
    const sec = CAESAREA_SECTIONS.find((x) => x.id === activeSectionId);
    return sec ? formatSelectionAnnouncement(sectionLabel(sec)) : '';
  }, [activeSectionId, sectionLabel]);

  const handleSectionClick = useCallback(
    (sectionId, isTaken) => {
      if (isTaken) return;
      if (onSectionClick) onSectionClick(sectionId);
    },
    [onSectionClick]
  );

  return (
    <div className="venue-map-with-legend">
    <div className="interactive-map-container caesarea-map-container">
      <MapZoomControls onZoomIn={handleZoomIn} onZoomOut={handleZoomOut} onReset={handleZoomReset} />

      <div
        className="svg-map-wrapper"
        style={{ transform: `scale(${zoomLevel})`, transformOrigin: 'center center' }}
      >
        <svg viewBox={VIEWBOX} className={`interactive-stadium-svg caesarea-stadium-svg${activeSectionId ? ' venue-map--has-selection' : ''}`} preserveAspectRatio="xMidYMid meet" role="group" aria-label="מפת ישיבה — קיסריה">
          <MapHatchDefs id={HATCH_ID} size={6} />
          <path d={ARENA_OUTLINE.d} fill="#FFFFFF" stroke="#e5e7eb" strokeWidth="1.5" className="caesarea-outline" />

          {CAESAREA_SECTIONS.map((section) => {
            const isActive = activeSectionId !== null && activeSectionId === section.id;
            const meta = sectionMapStatus[section.id];
            const isTaken = meta?.status === 'taken';
            const rawPrice =
              meta?.status === 'available' ? meta.minPrice : lowestPrices[section.id];
            const price = rawPrice !== undefined && rawPrice !== null ? Number(rawPrice) : null;
            const hasPrice = !isTaken && price !== null && !Number.isNaN(price);
            const showBubble = (hasPrice || isTaken) && !isActive;
            const isOrchestra = section.id === 'אורקסטרה';
            const labelText = section.displayLabel || section.id;

            const tier = hasPrice ? getPriceTier(price, tiers) : 0;
            const fillColor = hasPrice ? MAP_TIER_FILLS[tier] : `url(#${HATCH_ID})`;

            const labelY = section.labelY;
            const priceTagY = section.labelY - (isOrchestra ? 34 : 28);

            return (
              <g key={section.id}>
                <path
                  d={section.d}
                  fill={fillColor}
                  stroke="#ffffff"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  data-section-id={section.id}
                  data-tier={hasPrice ? tier : undefined}
                  className={`venue-map-section caesarea-section-path${isTaken ? ' is-disabled' : ' is-clickable'}${isActive && !isTaken ? ' is-selected' : ''}`}
                  onClick={() => handleSectionClick(section.id, isTaken)}
                  role="button"
                  tabIndex={hasPrice || isActive ? 0 : undefined}
                  aria-label={isTaken ? `גוש ${section.id}, אין כרטיסים` : sectionLabel(section)}
                  aria-pressed={isTaken ? undefined : isActive}
                  aria-disabled={hasPrice ? undefined : true}
                  onKeyDown={isTaken ? undefined : activateOnKey(() => handleSectionClick(section.id, false))}
                />

                {showBubble && (
                  <g transform={`translate(${section.labelX}, ${priceTagY})`} pointerEvents="none">
                    <rect
                      x="-34"
                      y="-11"
                      width="68"
                      height="22"
                      rx="4"
                      fill={isTaken ? '#e5e7eb' : 'white'}
                      stroke={isTaken ? '#9ca3af' : '#e5e7eb'}
                      strokeWidth="1"
                    />
                    <text
                      x="0"
                      y="0"
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fill={isTaken ? '#6b7280' : '#1f2937'}
                      fontSize="12"
                      fontWeight="700"
                      pointerEvents="none"
                    >
                      {isTaken
                        ? MAP_TAKEN_BUBBLE_LABEL
                        : `${currencySymbol(currencyIso)}${formatListingAmountForCurrency(price, currencyIso)}`}
                    </text>
                    {bestId === section.id && !isTaken ? (
                      <g className="venue-map-best-badge" transform="translate(0, -22)">
                        <rect x="-26" y="-8" width="52" height="16" rx="8" fill="#c9773a" />
                        <text x="0" y="0" textAnchor="middle" dominantBaseline="middle" fill="#ffffff" fontSize="10" fontWeight="800">
                          הכי זול
                        </text>
                      </g>
                    ) : null}
                    <polygon
                      points="0,11 -5,16 5,16"
                      fill={isTaken ? '#e5e7eb' : 'white'}
                      stroke={isTaken ? '#9ca3af' : '#e5e7eb'}
                      strokeWidth="1"
                      pointerEvents="none"
                    />
                  </g>
                )}

                <text
                  x={section.labelX}
                  y={labelY}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fill={hasPrice ? MAP_TIER_LABEL_COLORS[tier] : '#374151'}
                  fontSize={isOrchestra ? 12 : 14}
                  fontWeight={isOrchestra ? 600 : 500}
                  pointerEvents="none"
                  className="section-label"
                >
                  {labelText}
                </text>
              </g>
            );
          })}

          <g className="stage-overlay" pointerEvents="none">
            <path d={STAGE.d} fill="#bdbdbd" stroke="#9e9e9e" strokeWidth="1.5" className="caesarea-stage" />
            <text
              x={STAGE.labelX}
              y={STAGE.labelY}
              textAnchor="middle"
              dominantBaseline="middle"
              fill="#111827"
              fontSize="14"
              fontWeight="700"
              letterSpacing="1"
              className="stage-label"
            >
              במה
            </text>
          </g>
        </svg>
      </div>
      <span className="sr-only">{CAESAREA_SELECTABLE_COUNT} אזורי ישיבה לבחירה</span>
      <MapLiveRegion message={selectedLabel} />
    </div>
      <MapLegend />
    </div>
  );
};

export default CaesareaMap;
