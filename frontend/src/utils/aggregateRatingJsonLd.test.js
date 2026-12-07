import { describe, expect, it } from 'vitest';
import { buildAggregateRatingJsonLd } from './aggregateRatingJsonLd';
import { buildOrganizationJsonLd } from '../config/geoConfig';

describe('buildAggregateRatingJsonLd', () => {
  it('stays off without 5 real verified reviews', () => {
    expect(buildAggregateRatingJsonLd()).toBeNull();
    expect(buildAggregateRatingJsonLd({ available: false })).toBeNull();
    expect(buildAggregateRatingJsonLd({ verifiedReviewCount: 4, ratingValue: 5 })).toBeNull();
    expect(buildAggregateRatingJsonLd({ available: true, count: 2, value: 4.8 })).toBeNull();
    expect(buildAggregateRatingJsonLd({ reviewCount: 80, ratingValue: 4.9 })).toBeNull();
    expect(buildOrganizationJsonLd('https://tradetix.co.il').aggregateRating).toBeUndefined();
  });

  it('turns on for trust-stats once 5 verified reviews exist', () => {
    const rating = buildAggregateRatingJsonLd({ available: true, count: 5, value: 4.6 });
    expect(rating.reviewCount).toBe('5');
    expect(rating.ratingValue).toBe('4.6');
    const org = buildOrganizationJsonLd('https://tradetix.co.il', {
      available: true,
      count: 5,
      value: 4.6,
    });
    expect(org.aggregateRating.reviewCount).toBe('5');
  });
});
