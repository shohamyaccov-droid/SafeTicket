/* eslint-disable react/prop-types */
import { memo } from 'react';

/** Deterministic PRNG (same output on every render and on the server). */
function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

const BEAM_COLORS = ['#2f5fd8', '#a9c8ff', '#e9f0ff', '#d9782f'];

function buildBeams() {
  const r = rng(7);
  const polys = [];
  for (let i = 0; i < 4; i += 1) {
    const x = 260 + i * 360 + r() * 60;
    const tx = x + (r() - 0.5) * 700;
    const w = 70 + r() * 110;
    polys.push({
      points: `${x.toFixed(0)},-20 ${(tx - w).toFixed(0)},900 ${(tx + w).toFixed(0)},900`,
      fill: `url(#hl-b${i})`,
      opacity: (0.16 + r() * 0.14).toFixed(2),
    });
  }
  const stars = Array.from({ length: 60 }, (_, i) => {
    const q = rng(100 + i);
    return {
      cx: (q() * 1600).toFixed(0),
      cy: (q() * 520).toFixed(0),
      r: (1 + q() * 2.2).toFixed(1),
      opacity: (0.3 + q() * 0.6).toFixed(2),
    };
  });
  return { polys, stars };
}

function buildCrowd(seed, h, density, phones) {
  const r = rng(seed);
  const W = 1600;
  const heads = [];
  for (let x = -20; x < W + 40; x += 34 / density) {
    const y = h - 120 + r() * 30;
    const rr = 22 + r() * 10;
    heads.push({
      cx: (x + r() * 10).toFixed(0),
      cy: y.toFixed(0),
      r: rr.toFixed(0),
      bx: (x - rr * 1.6).toFixed(0),
      by: (y + rr * 0.7).toFixed(0),
      bw: (rr * 3.3).toFixed(0),
    });
  }
  const arms = [];
  for (let i = 0; i < 14 * density; i += 1) {
    const x = r() * W;
    const y = h - 120;
    const len = 90 + r() * 90;
    const a = -22 + r() * 44;
    arms.push({
      x: x.toFixed(0),
      y,
      len: len.toFixed(0),
      a: a.toFixed(0),
      top: (y - len).toFixed(0),
      phone: phones && r() > 0.5,
    });
  }
  return { heads, arms };
}

const BEAMS = buildBeams();
const CROWD_BACK = buildCrowd(3, 900, 0.8, false);
const CROWD_FRONT = buildCrowd(9, 900, 0.9, false);

/** Soft light beams, haze and stars. Decorative only. */
export const HeroBeams = memo(function HeroBeams() {
  return (
    <svg className="hl-svg" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">
      <defs>
        {BEAM_COLORS.map((c, i) => (
          <linearGradient key={c} id={`hl-b${i}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={c} stopOpacity=".95" />
            <stop offset=".85" stopColor={c} stopOpacity="0" />
          </linearGradient>
        ))}
        <radialGradient id="hl-haze" cx=".5" cy=".78" r=".6">
          <stop offset="0" stopColor="#2f7bff" stopOpacity=".55" />
          <stop offset="1" stopColor="#2f7bff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="1600" height="900" fill="url(#hl-haze)" />
      <g style={{ mixBlendMode: 'screen' }}>
        {BEAMS.polys.map((p) => (
          <polygon key={p.points} points={p.points} fill={p.fill} opacity={p.opacity} />
        ))}
      </g>
      {BEAMS.stars.map((s, i) => (
        <circle key={i} cx={s.cx} cy={s.cy} r={s.r} fill="#cfe8ff" opacity={s.opacity} />
      ))}
    </svg>
  );
});

function CrowdSvg({ data, h = 900 }) {
  return (
    <svg className="hl-svg" viewBox={`0 0 1600 ${h}`} preserveAspectRatio="xMidYMax slice" aria-hidden="true" focusable="false">
      <g fill="currentColor">
        {data.heads.map((c, i) => (
          <g key={i}>
            <circle cx={c.cx} cy={c.cy} r={c.r} />
            <rect x={c.bx} y={c.by} width={c.bw} height="300" rx={c.r} />
          </g>
        ))}
        {data.arms.map((a, i) => (
          <g key={i} transform={`rotate(${a.a} ${a.x} ${a.y})`}>
            <rect x={Number(a.x) - 8} y={a.top} width="16" height={a.len} rx="8" />
            <circle cx={a.x} cy={a.top} r="12" />
          </g>
        ))}
      </g>
    </svg>
  );
}

/** Silhouette of a crowd. `layer` picks the deterministic back or front arrangement. */
export const HeroCrowd = memo(function HeroCrowd({ layer = 'back' }) {
  return <CrowdSvg data={layer === 'front' ? CROWD_FRONT : CROWD_BACK} />;
});
