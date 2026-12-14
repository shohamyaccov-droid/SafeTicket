import { useEffect, useState } from 'react';
import PageSeo from '../components/PageSeo';
import JsonLdScript from '../components/JsonLdScript';
import { buildOrganizationJsonLd } from '../config/geoConfig';
import GeoEventGrid, { GeoEmptyLinks } from '../components/GeoEventGrid';
import { TODAY_PAGE, itemListJsonLd } from '../content/geoLandingSeo';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import { eventAPI } from '../services/api';
import { PUBLIC_SITE_ORIGIN } from '../utils/publicSite';
import { filterTodayEvents } from '../utils/geoEvents';
import { unwrapList } from '../utils/geoList';
import '../components/GeoLanding.css';
import '../styles/page-lux.css';
import './Terms.css';

export default function TodayEventsPage() {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    eventAPI
      .getEvents()
      .then((response) => {
        if (!cancelled) setEvents(filterTodayEvents(unwrapList(response?.data)));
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
  }, []);

  return (
    <div className="terms-container page-lux page-lux--wide geo-landing" dir="rtl">
      <PageSeo
        title={TODAY_PAGE.title}
        description={TODAY_PAGE.description}
        path={TODAY_PAGE.path}
        jsonLd={itemListJsonLd(events, PUBLIC_SITE_ORIGIN)}
        breadcrumbs={staticPageBreadcrumbs(TODAY_PAGE.path, 'הופעות היום')}
      />
      <JsonLdScript id="today-organization" data={buildOrganizationJsonLd(PUBLIC_SITE_ORIGIN)} />
      <article className="terms-card">
        <h1>{TODAY_PAGE.h1}</h1>
        <p className="geo-lead">{TODAY_PAGE.intro}</p>
        {loading ? <p>טוען אירועים להיום…</p> : null}
        {!loading ? (
          <GeoEventGrid
            events={events}
            empty={
              <GeoEmptyLinks>
                <p>אין כרגע מודעות לאירועים שמתקיימים היום. אפשר לראות הופעות ב-72 השעות הקרובות או את כל הלוח.</p>
              </GeoEmptyLinks>
            }
          />
        ) : null}
      </article>
    </div>
  );
}
