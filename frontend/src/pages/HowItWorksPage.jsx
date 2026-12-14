import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import JsonLdScript from '../components/JsonLdScript';
import Bidi from '../components/Bidi';
import QuotableFacts from '../components/QuotableFacts';
import {
  HOW_IT_WORKS,
  HOW_IT_WORKS_DOCUMENT_TITLE,
  buildHowToJsonLd,
} from '../content/howItWorksContent';
import { buildHowToSellFaqJsonLd } from '../content/howToSellContent';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import geoAnswers from '../content/geo-answers.json';
import '../styles/page-lux.css';
import './Terms.css';

const HowItWorksPage = () => {
  return (
    <div className="terms-container page-lux page-lux--narrow">
      <PageSeo
        title={HOW_IT_WORKS_DOCUMENT_TITLE}
        description={HOW_IT_WORKS.description}
        path={HOW_IT_WORKS.path}
        jsonLd={buildHowToJsonLd(HOW_IT_WORKS)}
        breadcrumbs={staticPageBreadcrumbs('/how-it-works')}
      />
      <JsonLdScript
        id="how-it-works-geo-faq"
        data={buildHowToSellFaqJsonLd({ faqs: geoAnswers.items })}
      />
      <article className="terms-card terms-card--flat how-it-works-card">
        <span className="page-lux-kicker">המדריך</span>
        <h1>{HOW_IT_WORKS.h1}</h1>
        <p><Bidi>{HOW_IT_WORKS.intro}</Bidi></p>
        <QuotableFacts />
        {geoAnswers.items.map((item) => (
          <section key={item.question}>
            <h2><Bidi>{item.question}</Bidi></h2>
            <p><Bidi>{item.answer}</Bidi></p>
          </section>
        ))}

        {HOW_IT_WORKS.sections.map((section) => {
          const ListTag = section.list === 'ul' ? 'ul' : 'ol';
          return (
            <section key={section.id}>
              <h2>{section.h2}</h2>
              {section.lead ? <p><Bidi>{section.lead}</Bidi></p> : null}
              <ListTag>
                {section.items.map((item) => (
                  <li key={item.strong}>
                    <strong><Bidi>{item.strong}</Bidi></strong> <Bidi>{item.text}</Bidi>
                  </li>
                ))}
              </ListTag>
            </section>
          );
        })}

        <p className="how-it-works-cta">
          מוכנים להתחיל?{' '}
          <Link to="/how-to-sell">איך למכור כרטיס להופעה</Link>
          {' · '}
          <Link to="/sell/new">מכירת כרטיס שקניתי</Link>
          {' · '}
          <Link to="/">קניית כרטיסים יד שניה</Link>
          {' · '}
          <Link to="/faq">שאלות ותשובות</Link>
        </p>
      </article>
    </div>
  );
};

export default HowItWorksPage;
