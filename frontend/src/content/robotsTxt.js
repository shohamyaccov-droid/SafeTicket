export const AI_CRAWLER_AGENTS = [
  'OAI-SearchBot',
  'ChatGPT-User',
  'GPTBot',
  'PerplexityBot',
  'ClaudeBot',
  'Claude-Web',
  'Googlebot',
  'Bingbot',
  '*',
];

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

export function buildRobotsTxt(origin = 'https://tradetix.co.il') {
  const base = String(origin || 'https://tradetix.co.il').replace(/\/$/, '');
  const groups = AI_CRAWLER_AGENTS.map((agent) =>
    [`User-agent: ${agent}`, 'Allow: /', ...ROBOTS_DISALLOW_PATHS.map((path) => `Disallow: ${path}`)].join(
      '\n',
    ),
  );
  return `${groups.join('\n\n')}\n\nSitemap: ${base}/sitemap.xml\n`;
}
