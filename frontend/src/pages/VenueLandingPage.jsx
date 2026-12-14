import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import JsonLdScript from '../components/JsonLdScript';
import GeoEventGrid, { GeoEmptyLinks } from '../components/GeoEventGrid';
import { buildOrganizationJsonLd } from '../config/geoConfig';
import { placeJsonLd } from '../content/geoLandingSeo';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import { venueBySlug } from '../data/venuesGeo';
import { eventAPI } from '../services/api';
import { PUBLIC_SITE_ORIGIN } from '../utils/publicSite';
import { filterVenueEvents } from '../utils/geoEvents';
import { unwrapList } from '../utils/geoList';
import '../components/GeoLanding.css';
import '../styles/page-lux.css';
import './Terms.css';

function faqJsonLd(faqs) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: (faqs || []).map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

export default function VenueLandingPage() {
  const { slug } = useParams();
  const venue = venueBySlug(slug);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(Boolean(venue));

  useEffect(() => {
    if (!venue) return undefined;
    let cancelled = false;
    eventAPI
      .getEvents()
      .then((response) => {
        if (!cancelled) setEvents(filterVenueEvents(unwrapList(response?.data), venue));
      })
      .catch(() => {
        if (!cancelled) setEvents([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [venue]);

  if (!venue) {
    return (
      <div className="terms-container page-lux page-lux--wide geo-landing" dir="rtl">
        <article className="terms-card">
          <h1>האולם לא נמצא</h1>
          <p>
            <Link to="/venues">חזרה לאולמות</Link>
          </p>
        </article>
      </div>
    );
  }

  return (
    <div className="terms-container page-lux page-lux--wide geo-landing" dir="rtl">
      <PageSeo
        title={`כרטיסים ל${venue.name} | TradeTix`}
        description={venue.overview}
        path={`/venues/${venue.slug}`}
        jsonLd={placeJsonLd(venue, PUBLIC_SITE_ORIGIN)}
        breadcrumbs={staticPageBreadcrumbs(`/venues/${venue.slug}`, venue.name)}
      />
      <JsonLdScript id={`venue-faq-${venue.slug}`} data={faqJsonLd(venue.faqs)} />
      <JsonLdScript id={`venue-organization-${venue.slug}`} data={buildOrganizationJsonLd(PUBLIC_SITE_ORIGIN)} />
      <article className="terms-card">
        <h1>{venue.name}</h1>
        <p className="geo-lead">{venue.overview}</p>
        <p>{venue.city} · {venue.eventTypes}</p>
        <p>{venue.tips}</p>
        {loading ? <p>טוען אירועים באולם…</p> : null}
        {!loading ? (
          <GeoEventGrid
            events={events}
            empty={
              <GeoEmptyLinks>
                <p>אין כרגע מודעות לאירועים ב{venue.name}. כשתופיע הופעה, אפשר להצטרף להמתנה מעמוד האירוע.</p>
              </GeoEmptyLinks>
            }
          />
        ) : null}
        {venue.faqs.map((item) => (
          <section key={item.question}>
            <h2>{item.question}</h2>
            <p>{item.answer}</p>
          </section>
        ))}
      </article>
    </div>
  );
}
