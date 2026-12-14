import { useEffect, useState } from 'react';
import PageSeo from '../components/PageSeo';
import Bidi from '../components/Bidi';
import JsonLdScript from '../components/JsonLdScript';
import GeoEventGrid, { GeoEmptyLinks } from '../components/GeoEventGrid';
import { buildOrganizationJsonLd } from '../config/geoConfig';
import { LAST_MINUTE_PAGE, itemListJsonLd } from '../content/geoLandingSeo';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import { eventAPI } from '../services/api';
import { PUBLIC_SITE_ORIGIN } from '../utils/publicSite';
import { filterLastMinuteEvents } from '../utils/geoEvents';
import { unwrapList } from '../utils/geoList';
import '../components/GeoLanding.css';
import '../styles/page-lux.css';
import './Terms.css';

function faqJsonLd(faqs) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: faqs.map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

export default function LastMinuteEventsPage() {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    eventAPI
      .getEvents()
      .then((response) => {
        if (!cancelled) setEvents(filterLastMinuteEvents(unwrapList(response?.data)));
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
        title={LAST_MINUTE_PAGE.title}
        description={LAST_MINUTE_PAGE.description}
        path={LAST_MINUTE_PAGE.path}
        jsonLd={faqJsonLd(LAST_MINUTE_PAGE.faqs)}
        breadcrumbs={staticPageBreadcrumbs(LAST_MINUTE_PAGE.path, 'הדקה ה-90')}
      />
      <JsonLdScript id="last-minute-organization" data={buildOrganizationJsonLd(PUBLIC_SITE_ORIGIN)} />
      <article className="terms-card">
        <span className="page-lux-kicker">אירועים קרובים</span>
        <h1>{LAST_MINUTE_PAGE.h1}</h1>
        <p className="geo-lead"><Bidi>{LAST_MINUTE_PAGE.intro}</Bidi></p>
        {loading ? <p>טוען אירועים קרובים…</p> : null}
        {!loading ? (
          <GeoEventGrid
            events={events}
            empty={
              <GeoEmptyLinks>
                <p>אין כרגע אירועים ב-72 השעות הקרובות. אפשר לעבור ללוח המלא.</p>
              </GeoEmptyLinks>
            }
          />
        ) : null}
        {LAST_MINUTE_PAGE.faqs.map((item) => (
          <section key={item.question}>
            <h2><Bidi>{item.question}</Bidi></h2>
            <p><Bidi>{item.answer}</Bidi></p>
          </section>
        ))}
      </article>
      {events.length ? <JsonLdScript id="last-minute-itemlist" data={itemListJsonLd(events, PUBLIC_SITE_ORIGIN)} /> : null}
    </div>
  );
}
