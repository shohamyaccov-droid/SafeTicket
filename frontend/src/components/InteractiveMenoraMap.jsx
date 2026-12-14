/* eslint-disable react/prop-types */
import { useState, useCallback } from 'react';
import { currencySymbol, formatListingAmountForCurrency } from '../utils/priceFormat';
import {
  MAP_TAKEN_BUBBLE_LABEL,
  MAP_TIER_FILLS,
  computePriceTiers,
  getPriceTier,
  cheapestPrice,
  formatSectionAriaLabel,
  formatSelectionAnnouncement,
  activateOnKey,
} from '../utils/mapSectionStatus';
import { MapHatchDefs, MapZoomControls, MapLegend, MapLiveRegion } from './VenueMapChrome';
import './InteractiveMenoraMap.css';

const InteractiveMenoraMap = ({
  activeSection,
  onSectionClick,
  lowestPrices = {},
  sectionMapStatus = {},
  currencyIso = 'ILS',
  // Accept legacy props (e.g. sectionPrices) without unused-var warnings.
  ..._legacyProps
}) => {
  void _legacyProps;
  const [zoomLevel, setZoomLevel] = useState(1);

  const handleZoomIn = useCallback(() => {
    setZoomLevel(prev => Math.min(prev + 0.2, 2));
  }, []);

  const handleZoomOut = useCallback(() => {
    setZoomLevel(prev => Math.max(prev - 0.2, 0.5));
  }, []);

  const handleZoomReset = useCallback(() => setZoomLevel(1), []);

  const handleSectionClick = useCallback((sectionId, isTaken) => {
    if (isTaken) return;
    if (onSectionClick) {
      onSectionClick(sectionId);
    }
  }, [onSectionClick]);

  // Use activeSection directly for strict matching ("X Lower" / "X Upper")
  const activeSectionId = activeSection ? String(activeSection).trim() : null;

  // Menora Mivtachim Arena - Viagogo Upper & Lower Topology
  // Based on official arena map: TWO concentric rings (Lower and Upper)
  // Center: 400, 300 (center of 800x600 viewBox)
  // Sections arranged counter-clockwise: 1-12 in each tier
  // Section 11 Lower/Upper positioned at bottom-right/center-right
  
  // Base section angles (30 degrees each, starting from bottom-right)
  const baseSectionAngles = [
    { num: 1, angle: 30, startAngle: 15, endAngle: 45 },    // Right/bottom-right
    { num: 2, angle: 60, startAngle: 45, endAngle: 75 },     // Right/bottom-right
    { num: 3, angle: 90, startAngle: 75, endAngle: 105 },    // Right
    { num: 4, angle: 120, startAngle: 105, endAngle: 135 },  // Bottom-right
    { num: 5, angle: 150, startAngle: 135, endAngle: 165 },   // Bottom
    { num: 6, angle: 180, startAngle: 165, endAngle: 195 },   // Bottom-left
    { num: 7, angle: 210, startAngle: 195, endAngle: 225 },  // Left
    { num: 8, angle: 240, startAngle: 225, endAngle: 255 },   // Left-top
    { num: 9, angle: 270, startAngle: 255, endAngle: 285 },   // Top-left
    { num: 10, angle: 300, startAngle: 285, endAngle: 315 },   // Top
    { num: 11, angle: 330, startAngle: 315, endAngle: 345 },   // Top-right (Section 11 - bottom-right/center-right in standard layout)
    { num: 12, angle: 0, startAngle: 345, endAngle: 15 },      // Top-right (wraps around)
  ];
  
  // Build Lower and Upper tier sections
  const lowerTierSections = baseSectionAngles.map(s => ({
    id: `${s.num} Lower`,
    num: s.num,
    tier: 'Lower',
    angle: s.angle,
    startAngle: s.startAngle,
    endAngle: s.endAngle,
  }));
  
  const upperTierSections = baseSectionAngles.map(s => ({
    id: `${s.num} Upper`,
    num: s.num,
    tier: 'Upper',
    angle: s.angle,
    startAngle: s.startAngle,
    endAngle: s.endAngle,
  }));

  // Helper function to create oval path for a section - Fixed arc math
  const createOvalSectionPath = (centerX, centerY, innerRadiusX, innerRadiusY, outerRadiusX, outerRadiusY, startAngle, endAngle) => {
    const toRad = (deg) => {
      // Normalize angle to 0-360 range
      let normalized = deg % 360;
      if (normalized < 0) normalized += 360;
      return (normalized * Math.PI) / 180;
    };
    
    // Normalize angles to handle 0/360 crossing
    let normalizedStart = startAngle % 360;
    if (normalizedStart < 0) normalizedStart += 360;
    let normalizedEnd = endAngle % 360;
    if (normalizedEnd < 0) normalizedEnd += 360;
    
    // Handle wrap-around (e.g., 345 to 15 degrees)
    if (normalizedEnd < normalizedStart) {
      normalizedEnd += 360;
    }
    
    const startRad = toRad(normalizedStart);
    const endRad = toRad(normalizedEnd);
    
    // Calculate points on inner arc
    const innerStartX = centerX + innerRadiusX * Math.cos(startRad);
    const innerStartY = centerY + innerRadiusY * Math.sin(startRad);
    const innerEndX = centerX + innerRadiusX * Math.cos(endRad);
    const innerEndY = centerY + innerRadiusY * Math.sin(endRad);
    
    // Calculate points on outer arc
    const outerStartX = centerX + outerRadiusX * Math.cos(startRad);
    const outerStartY = centerY + outerRadiusY * Math.sin(startRad);
    const outerEndX = centerX + outerRadiusX * Math.cos(endRad);
    const outerEndY = centerY + outerRadiusY * Math.sin(endRad);
    
    // Calculate angle difference
    const angleDiff = normalizedEnd - normalizedStart;
    const largeArc = angleDiff > 180 ? 1 : 0;
    
    // Use sweep-flag = 1 for counter-clockwise (standard for SVG)
    return `M ${innerStartX.toFixed(2)} ${innerStartY.toFixed(2)} 
            A ${innerRadiusX} ${innerRadiusY} 0 ${largeArc} 1 ${innerEndX.toFixed(2)} ${innerEndY.toFixed(2)}
            L ${outerEndX.toFixed(2)} ${outerEndY.toFixed(2)}
            A ${outerRadiusX} ${outerRadiusY} 0 ${largeArc} 0 ${outerStartX.toFixed(2)} ${outerStartY.toFixed(2)}
            Z`;
  };

  // Calculate center point for section (for text and price tag)
  const getSectionCenter = (centerX, centerY, radiusX, radiusY, angle) => {
    const rad = (angle * Math.PI) / 180;
    return {
      x: centerX + radiusX * Math.cos(rad),
      y: centerY + radiusY * Math.sin(rad)
    };
  };

  // Large central VIP floor (replaces former basketball court)
  const vipSection = {
    id: 'VIP',
    tier: 'VIP',
    displayLabel: 'VIP',
    path:
      'M 230 300 A 170 125 0 1 1 570 300 A 170 125 0 1 1 230 300 Z',
    centerX: 400,
    centerY: 300,
    textX: 400,
    textY: 300,
  };

  const allSections = [
    // Lower Tier (inner ring, closer to court)
    ...lowerTierSections.map(section => {
      const center = getSectionCenter(400, 300, 200, 150, section.angle);
      // Extract ONLY digits from section.id, then append ' Lower'
      const cleanId = String(section.id).replace(/\D/g, '') + ' Lower';
      return {
        id: cleanId, // STRICT: Extract digits only, append ' Lower'
        num: section.num,
        tier: 'Lower',
        path: createOvalSectionPath(400, 300, 180, 130, 240, 180, section.startAngle, section.endAngle),
        centerX: center.x,
        centerY: center.y,
        textX: center.x,
        textY: center.y - 8, // Section label above center
      };
    }),
    // Upper Tier (outer ring, further from court)
    ...upperTierSections.map(section => {
      const center = getSectionCenter(400, 300, 280, 210, section.angle);
      // Extract ONLY digits from section.id, then append ' Upper'
      const cleanId = String(section.id).replace(/\D/g, '') + ' Upper';
      return {
        id: cleanId, // STRICT: Extract digits only, append ' Upper'
        num: section.num,
        tier: 'Upper',
        path: createOvalSectionPath(400, 300, 250, 190, 320, 240, section.startAngle, section.endAngle),
        centerX: center.x,
        centerY: center.y,
        textX: center.x,
        textY: center.y - 8, // Section label above center
      };
    }),
    vipSection,
  ];

  const sectionDisplayName = (section) =>
    section.displayLabel || section.id.replace('Lower', 'תחתון').replace('Upper', 'עליון');

  /** Per-section min price (buyable only) -> tiers, cheapest, selection text. */
  const priceById = {};
  for (const section of allSections) {
    const meta = sectionMapStatus[section.id];
    if (meta?.status === 'taken') continue;
    const raw = meta?.status === 'available' ? meta.minPrice : lowestPrices[section.id];
    const price = raw !== undefined && raw !== null ? Number(raw) : NaN;
    if (Number.isFinite(price)) priceById[section.id] = price;
  }
  const priceValues = Object.values(priceById);
  const tiers = computePriceTiers(priceValues);
  const floorPrice = cheapestPrice(priceValues);
  const bestId = floorPrice == null ? null : allSections.find((x) => priceById[x.id] === floorPrice)?.id ?? null;
  const sectionAria = (section) =>
    formatSectionAriaLabel({
      name: sectionDisplayName(section),
      prefix: section.tier === 'VIP' ? '' : 'גוש',
      minPrice: priceById[section.id] ?? null,
      count: null,
      currencySymbol: currencySymbol(currencyIso),
    });
  const activeDef = allSections.find((x) => x.id === activeSectionId);
  const selectedLabel = activeDef ? formatSelectionAnnouncement(sectionAria(activeDef)) : '';

  return (
    <div className="venue-map-with-legend">
    <div className="interactive-map-container">
      <MapZoomControls onZoomIn={handleZoomIn} onZoomOut={handleZoomOut} onReset={handleZoomReset} />

      {/* SVG Map */}
      <div className="svg-map-wrapper" style={{ transform: `scale(${zoomLevel})`, transformOrigin: 'center center' }}>
        <svg 
          viewBox="0 0 800 600" 
          className={`interactive-stadium-svg${activeSectionId ? ' venue-map--has-selection' : ''}`}
          preserveAspectRatio="xMidYMid meet"
          role="group"
          aria-label="מפת ישיבה — היכל מנורה מבטחים"
        >
          <MapHatchDefs id="menora-no-tickets" size={6} />
          {/* Background/Arena Floor */}
          <ellipse 
            cx="400" 
            cy="300" 
            rx="380" 
            ry="280" 
            fill="#f3f4f6" 
            stroke="#e5e7eb" 
            strokeWidth="2"
          />

          {/* Seating Sections - Lower, Upper, VIP */}
          {allSections.map((section) => {
            const isActive = activeSectionId !== null && activeSectionId === section.id;
            const meta = sectionMapStatus[section.id];
            const isTaken = meta?.status === 'taken';
            const rawPrice =
              meta?.status === 'available' ? meta.minPrice : lowestPrices[section.id];
            const price = rawPrice !== undefined && rawPrice !== null ? Number(rawPrice) : null;
            const hasPrice = !isTaken && price !== null && !Number.isNaN(price);
            const showBubble = (hasPrice || isTaken) && !isActive;

            const tier = hasPrice ? getPriceTier(price, tiers) : 0;
            const fillColor = hasPrice ? MAP_TIER_FILLS[tier] : 'url(#menora-no-tickets)';

            return (
              <g key={section.id}>
                <path
                  d={section.path}
                  fill={fillColor}
                  stroke="#ffffff"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  data-section-id={section.id}
                  data-tier={hasPrice ? tier : undefined}
                  className={`venue-map-section${isTaken ? ' is-disabled' : ' is-clickable'}${isActive && !isTaken ? ' is-selected' : ''}`}
                  onClick={() => handleSectionClick(section.id, isTaken)}
                  role="button"
                  tabIndex={hasPrice || isActive ? 0 : undefined}
                  aria-label={isTaken ? `${sectionDisplayName(section)}, אין כרטיסים` : sectionAria(section)}
                  aria-pressed={isTaken ? undefined : isActive}
                  aria-disabled={hasPrice ? undefined : true}
                  onKeyDown={isTaken ? undefined : activateOnKey(() => handleSectionClick(section.id, false))}
                />

                {showBubble ? (
                  <text
                    x={section.textX}
                    y={section.centerY - 20}
                    textAnchor="middle"
                    dominantBaseline="middle"
                    fill={hasPrice && tier === 3 ? '#ffffff' : '#374151'}
                    fontSize="10.5"
                    fontWeight="500"
                    pointerEvents="none"
                    className="section-label"
                  >
                    {sectionDisplayName(section)}
                  </text>
                ) : (
                  <text
                    x={section.textX}
                    y={section.textY}
                    textAnchor="middle"
                    dominantBaseline="middle"
                    fill={hasPrice && tier === 3 ? '#ffffff' : '#374151'}
                    fontSize="10.5"
                    fontWeight="500"
                    pointerEvents="none"
                    className="section-label"
                  >
                    {sectionDisplayName(section)}
                  </text>
                )}

                {showBubble && (
                  <g transform={`translate(${section.centerX}, ${section.centerY})`} pointerEvents="none">
                    <rect
                      x="-35"
                      y="-12"
                      width="70"
                      height="24"
                      rx="4"
                      fill={isTaken ? '#e5e7eb' : 'white'}
                      stroke={isTaken ? '#9ca3af' : '#e5e7eb'}
                      strokeWidth="1"
                      className={`price-tag-bg${isTaken ? ' price-tag-bg--taken' : ''}`}
                    />
                    <text
                      x="0"
                      y="6"
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fill={isTaken ? '#6b7280' : '#1f2937'}
                      fontSize="13"
                      fontWeight="700"
                      pointerEvents="none"
                      className={`price-tag-text${isTaken ? ' price-tag-text--taken' : ''}`}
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
                      points="0,12 -6,18 6,18"
                      fill={isTaken ? '#e5e7eb' : 'white'}
                      stroke={isTaken ? '#9ca3af' : '#e5e7eb'}
                      strokeWidth="1"
                      pointerEvents="none"
                    />
                  </g>
                )}
              </g>
            );
          })}

          {/* Stage nested inside VIP — non-clickable, drawn on top */}
          <g className="stage-overlay" pointerEvents="none">
            <text
              x="400"
              y="248"
              textAnchor="middle"
              dominantBaseline="middle"
              fill="#b45309"
              fontSize="20"
              fontWeight="800"
              letterSpacing="2"
              className="vip-area-label"
            >
              VIP
            </text>
            <rect
              x="320"
              y="262"
              width="160"
              height="76"
              rx="6"
              fill="#1f2937"
              stroke="#111827"
              strokeWidth="2"
              className="stage-area"
            />
            <text
              x="400"
              y="304"
              textAnchor="middle"
              dominantBaseline="middle"
              fill="#f9fafb"
              fontSize="22"
              fontWeight="700"
              className="stage-label"
            >
              במה
            </text>
          </g>
        </svg>
      </div>
      <MapLiveRegion message={selectedLabel} />
    </div>
      <MapLegend />
    </div>
  );
};

export default InteractiveMenoraMap;
