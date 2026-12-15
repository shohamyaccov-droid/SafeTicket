import {
  ESCROW_RELEASE_HOURS,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../config/legalConfig';

const GUARANTEES = [
  {
    id: 'escrow',
    value: `${ESCROW_RELEASE_HOURS} שע׳`,
    label: 'הכסף מוגן',
    detail: `הכסף משתחרר למוכר רק ${ESCROW_RELEASE_HOURS} שעות אחרי האירוע`,
  },
  {
    id: 'refund',
    value: '100%',
    label: 'החזר מלא',
    detail: '100% מהסכום ששולם, כולל דמי הניהול, בביטול, בדחייה או בכרטיס לא תקף',
  },
  {
    id: 'whatsapp',
    value: 'וואטסאפ',
    label: 'תמיכה ישירה',
    detail: SUPPORT_WHATSAPP_DISPLAY,
    href: SUPPORT_WHATSAPP_URL,
  },
];

function formatCount(value) {
  const n = Number(value);
  if (!Number.isInteger(n) || n < 10) return '';
  return new Intl.NumberFormat('he-IL').format(n);
}

function formatPercent(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0 || n > 100) return '';
  const rounded = Math.round(n * 10) / 10;
  const text = Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  return `${text}%`;
}

function formatReviewAverage(metric) {
  if (!metric?.available) return '';
  const avg = Number(metric.value);
  const count = Number(metric.count);
  if (!Number.isFinite(avg) || avg <= 0 || avg > 5) return '';
  if (!Number.isInteger(count) || count < 5) return '';
  return avg.toFixed(1);
}

export function buildTrustCards(stats) {
  const metrics = [];
  const orders = formatCount(stats?.completed_orders?.available ? stats.completed_orders.value : null);
  if (orders) {
    metrics.push({
      id: 'orders',
      kind: 'metric',
      value: orders,
      label: 'עסקאות שהושלמו',
      detail: 'רכישות ששולמו ולא הוחזרו',
    });
  }
  const entry = stats?.successful_entry;
  const entryValue = entry?.available ? formatPercent(entry.value) : '';
  const sample = Number(entry?.sample_size);
  if (entryValue && Number.isInteger(sample) && sample >= 10) {
    metrics.push({
      id: 'entry',
      kind: 'metric',
      value: entryValue,
      label: 'שיעור כניסה ללא החזר',
      detail: `מתוך ${new Intl.NumberFormat('he-IL').format(sample)} עסקאות אחרי חלון החזקת הכסף`,
    });
  }
  const reviews = formatReviewAverage(stats?.verified_reviews);
  if (reviews) {
    const count = Number(stats.verified_reviews.count);
    metrics.push({
      id: 'reviews',
      kind: 'metric',
      value: reviews,
      label: 'ממוצע ביקורות מאומתות',
      detail: `${new Intl.NumberFormat('he-IL').format(count)} ביקורות`,
    });
  }

  const cards = metrics.slice(0, 3);
  for (const guarantee of GUARANTEES) {
    if (cards.length >= 3) break;
    cards.push({ kind: 'guarantee', ...guarantee });
  }
  return cards;
}
