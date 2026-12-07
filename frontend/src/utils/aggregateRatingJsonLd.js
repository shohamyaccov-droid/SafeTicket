export const MIN_VERIFIED_REVIEWS = 5;

/**
 * AggregateRating for real verified reviews only.
 * Accepts `{ verifiedReviewCount, ratingValue }` or trust-stats
 * `{ available: true, count, value }`. Returns null under 5 reviews.
 */
export function buildAggregateRatingJsonLd(stats) {
  if (!stats || typeof stats !== 'object') return null;
  if (stats.available === false) return null;
  const explicit = stats.verifiedReviewCount != null;
  const fromTrust = stats.available === true && stats.count != null;
  if (!explicit && !fromTrust) return null;

  const count = Number(explicit ? stats.verifiedReviewCount : stats.count);
  const ratingValue = Number(explicit ? stats.ratingValue : stats.value);
  if (!Number.isFinite(count) || count < MIN_VERIFIED_REVIEWS || Math.floor(count) !== count) {
    return null;
  }
  if (!Number.isFinite(ratingValue) || ratingValue <= 0 || ratingValue > 5) return null;
  const rounded = Math.round(ratingValue * 10) / 10;
  return {
    '@type': 'AggregateRating',
    ratingValue: String(rounded),
    reviewCount: String(count),
    bestRating: '5',
    worstRating: '1',
  };
}
