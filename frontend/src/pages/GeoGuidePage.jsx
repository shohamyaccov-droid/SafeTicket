import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import Bidi from '../components/Bidi';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import '../styles/page-lux.css';
import './Terms.css';
import './GeoGuidePage.css';

function faqJsonLd(page) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: (page.faqs || []).map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

export default function GeoGuidePage({ page }) {
  const comparison = page.comparison;
  return (
    <div className="terms-container page-lux page-lux--narrow geo-guide" dir="rtl">
      <PageSeo
        title={page.title}
        description={page.description}
        path={page.path}
        jsonLd={faqJsonLd(page)}
        breadcrumbs={staticPageBreadcrumbs(page.path, page.h1)}
      />
      <article className="terms-card">
        <h1>{page.h1}</h1>
        <p><Bidi>{page.intro}</Bidi></p>
        {(page.sections || []).map((section) => (
          <section key={section.h2}>
            <h2>{section.h2}</h2>
            {(section.paragraphs || []).map((paragraph) => (
              <p key={paragraph}><Bidi>{paragraph}</Bidi></p>
            ))}
            {section.items?.length ? (
              <ul>
                {section.items.map((item) => (
                  <li key={item}><Bidi>{item}</Bidi></li>
                ))}
              </ul>
            ) : null}
          </section>
        ))}
        {comparison ? (
          <section>
            <h2>{comparison.caption}</h2>
            <div className="geo-compare-wrap">
              <table className="geo-compare">
                <caption className="sr-only">{comparison.caption}</caption>
                <thead>
                  <tr>
                    {comparison.columns.map((column) => (
                      <th key={column} scope="col">{column}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {comparison.rows.map((row) => (
                    <tr key={row.topic}>
                      <th scope="row">{row.topic}</th>
                      <td data-label={comparison.columns[1]}>{row.facebook}</td>
                      <td data-label={comparison.columns[2]}>{row.tradetix}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}
        {(page.faqs || []).map((item) => (
          <section key={item.question}>
            <h2><Bidi>{item.question}</Bidi></h2>
            <p><Bidi>{item.answer}</Bidi></p>
          </section>
        ))}
        <p>
          <Link to="/how-it-works">איך זה עובד</Link>
          {' · '}
          <Link to="/faq">שאלות ותשובות</Link>
          {' · '}
          <Link to="/how-to-sell">איך למכור כרטיס</Link>
        </p>
      </article>
    </div>
  );
}
