/* eslint-disable react/prop-types */
import { Helmet } from 'react-helmet-async';
import { ogShareImageUrl, toPublicAbsoluteUrl } from '../utils/publicSite';
import { buildBreadcrumbJsonLd } from '../utils/breadcrumbSeo';
import JsonLdScript from './JsonLdScript';

export default function PageSeo({
  title,
  description,
  path = '/',
  jsonLd = null,
  extraJsonLd = null,
  breadcrumbs = null,
  robots = 'index, follow',
}) {
  const canonical = toPublicAbsoluteUrl(path.startsWith('/') ? path : `/${path}`);
  const routeKey = path.replace(/\W+/g, '-') || 'home';
  const primaryId = path === '/' ? 'tradetix-jsonld' : `page-jsonld-${routeKey}`;
  const crumbId = `breadcrumb-jsonld-${routeKey}`;
  const extras = Array.isArray(extraJsonLd) ? extraJsonLd.filter(Boolean) : [];
  return (
    <>
      <Helmet>
        <title>{title}</title>
        <meta name="robots" content={robots} />
        <meta name="description" content={description} />
        <link rel="canonical" href={canonical} />
        <meta property="og:site_name" content="TradeTix" />
        <meta property="og:type" content="website" />
        <meta property="og:locale" content="he_IL" />
        <meta property="og:title" content={title} />
        <meta property="og:description" content={description} />
        <meta property="og:url" content={canonical} />
        <meta property="og:image" content={ogShareImageUrl()} />
        <meta name="twitter:image" content={ogShareImageUrl()} />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="twitter:title" content={title} />
        <meta name="twitter:description" content={description} />
      </Helmet>
      {jsonLd ? <JsonLdScript id={primaryId} data={jsonLd} /> : null}
      {extras.map((node, index) => (
        <JsonLdScript
          key={`${node?.['@type'] || 'extra'}-${index}`}
          id={`tradetix-extra-jsonld-${index}`}
          data={node}
        />
      ))}
      {Array.isArray(breadcrumbs) && breadcrumbs.length ? (
        <JsonLdScript id={crumbId} data={buildBreadcrumbJsonLd(breadcrumbs)} />
      ) : null}
    </>
  );
}
