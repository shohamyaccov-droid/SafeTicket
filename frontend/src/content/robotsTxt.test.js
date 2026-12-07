import { describe, expect, it } from 'vitest';
import { buildRobotsTxt } from './robotsTxt';

describe('buildRobotsTxt', () => {
  const body = buildRobotsTxt('https://tradetix.co.il');

  it('allows AI crawlers and points at the sitemap', () => {
    for (const agent of [
      'OAI-SearchBot',
      'GPTBot',
      'PerplexityBot',
      'ClaudeBot',
      'Google-Extended',
      'Googlebot',
      'Bingbot',
    ]) {
      expect(body).toContain(`User-agent: ${agent}`);
    }
    expect(body).toContain('Allow: /');
    expect(body).toContain('Sitemap: https://www.tradetix.co.il/sitemap.xml');
  });

  it('keeps private routes disallowed', () => {
    for (const path of ['/admin', '/api/', '/checkout', '/profile', '/dashboard']) {
      expect(body).toContain(`Disallow: ${path}`);
    }
  });
});
