import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import JsonLdScript from '../components/JsonLdScript';
import { buildOrganizationJsonLd } from '../config/geoConfig';
import { PUBLIC_SITE_ORIGIN } from '../utils/publicSite';
import { VENUES_INDEX } from '../content/geoLandingSeo';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import { GEO_VENUES, venuePath } from '../data/venuesGeo';
import '../components/GeoLanding.css';
import '../styles/page-lux.css';
import './Terms.css';

export default function VenuesIndexPage() {
  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'ItemList',
    itemListElement: GEO_VENUES.map((venue, index) => ({
      '@type': 'ListItem',
      position: index + 1,
      name: venue.name,
      url: `https://www.tradetix.co.il${venuePath(venue.slug)}`,
    })),
  };
  return (
    <div className="terms-container page-lux page-lux--wide geo-landing" dir="rtl">
      <PageSeo
        title={VENUES_INDEX.title}
        description={VENUES_INDEX.description}
        path={VENUES_INDEX.path}
        jsonLd={jsonLd}
        breadcrumbs={staticPageBreadcrumbs(VENUES_INDEX.path, 'אולמות והיכלים')}
      />
      <JsonLdScript id="venues-organization" data={buildOrganizationJsonLd(PUBLIC_SITE_ORIGIN)} />
      <article className="terms-card">
        <h1>{VENUES_INDEX.h1}</h1>
        <p className="geo-lead">{VENUES_INDEX.intro}</p>
        <ul className="geo-venue-list">
          {GEO_VENUES.map((venue) => (
            <li key={venue.slug}>
              <Link to={venuePath(venue.slug)}>
                <strong>{venue.name}</strong>
                <span>{venue.city} · {venue.eventTypes}</span>
              </Link>
            </li>
          ))}
        </ul>
      </article>
    </div>
  );
}
