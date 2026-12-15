export const AI_CRAWLER_AGENTS = [
  'OAI-SearchBot',
  'ChatGPT-User',
  'GPTBot',
  'PerplexityBot',
  'ClaudeBot',
  'Claude-Web',
  'Google-Extended',
  'Googlebot',
  'Bingbot',
  '*',
];

export const ROBOTS_SITEMAP_URL = 'https://www.tradetix.co.il/sitemap.xml';

export const ROBOTS_DISALLOW_PATHS = [
  '/admin-panel',
  '/admin',
  '/api/',
  '/checkout',
  '/account',
  '/profile',
  '/my-tickets',
  '/dashboard',
];

export function buildRobotsTxt(origin = 'https://www.tradetix.co.il') {
  void origin;
  const groups = AI_CRAWLER_AGENTS.map((agent) =>
    [`User-agent: ${agent}`, 'Allow: /', ...ROBOTS_DISALLOW_PATHS.map((path) => `Disallow: ${path}`)].join(
      '\n',
    ),
  );
  return `${groups.join('\n\n')}\n\nSitemap: ${ROBOTS_SITEMAP_URL}\n`;
}
