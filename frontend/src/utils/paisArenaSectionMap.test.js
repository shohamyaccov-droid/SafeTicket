import { describe, expect, test } from 'vitest';
import {
  extractPaisArenaSectionId,
  suggestPaisArenaSectionFromText,
} from './paisArenaSectionMap';

describe('extractPaisArenaSectionId', () => {
  test('maps גוש 2 and אולם 2 onto lower-2 (inner ring)', () => {
    expect(extractPaisArenaSectionId({ section: 'גוש 2' })).toBe('lower-2');
    expect(extractPaisArenaSectionId({ venue_section: 'אולם 2' })).toBe('lower-2');
    expect(extractPaisArenaSectionId({ section: '2' })).toBe('lower-2');
  });

  test('maps 101-range and עליון/תחתון to the matching rings', () => {
    expect(extractPaisArenaSectionId({ section: '102' })).toBe('lower-2');
    expect(extractPaisArenaSectionId({ section: '2 תחתון' })).toBe('lower-2');
    expect(extractPaisArenaSectionId({ section: 'גוש 2 עליון' })).toBe('upper-2');
    expect(extractPaisArenaSectionId({ section: '302' })).toBe('upper-2');
  });

  test('keeps lower and upper rings distinct', () => {
    expect(extractPaisArenaSectionId({ section: '5 תחתון' })).toBe('lower-5');
    expect(extractPaisArenaSectionId({ section: '5 עליון' })).toBe('upper-5');
    expect(extractPaisArenaSectionId({ section: 'אולם 5' })).toBe('lower-5');
    expect(extractPaisArenaSectionId({ section: 'יציע 5' })).toBe('upper-5');
  });

  test('normalizes Ticketmaster zone text and leaves legacy 115 untouched', () => {
    expect(suggestPaisArenaSectionFromText('איזור: אולם 5')).toBe('5 תחתון');
    expect(suggestPaisArenaSectionFromText('אולם תחתון 5')).toBe('5 תחתון');
    expect(suggestPaisArenaSectionFromText('יציע 5')).toBe('5 עליון');
    expect(suggestPaisArenaSectionFromText('אולם עליון 5')).toBe('5 עליון');
    expect(suggestPaisArenaSectionFromText('גוש 115')).toBe('');
  });

  test('maps VIP labels', () => {
    expect(extractPaisArenaSectionId({ section: 'VIP' })).toBe('vip');
    expect(extractPaisArenaSectionId({ section: 'VIP A' })).toBe('vip');
  });
});

describe('extractPaisArenaSectionId with ticket-site names', () => {
  test('treats גלריה as the upper tier and אולם as the lower one', () => {
    expect(extractPaisArenaSectionId({ section: 'גלריה 4' })).toBe('upper-4');
    expect(extractPaisArenaSectionId({ section: 'אולם 4' })).toBe('lower-4');
  });
});
