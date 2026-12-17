import { Link } from 'react-router-dom';
import useBuyerServiceFeePercent from '../hooks/useBuyerServiceFeePercent';
import { formatBuyerFeePercent } from '../services/pricingSettings';
import PageSeo from '../components/PageSeo';
import Bidi from '../components/Bidi';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import faqCrawler from '../content/faq-crawler.json';
import '../styles/page-lux.css';
import './FAQ.css';

const FEE_QUESTION = 'מהן העמלות?';

function buyerFeeAnswer(feeLabel) {
  return `לקונים: דמי ניהול ותפעול האתר בשיעור ${feeLabel}% ממחיר הכרטיס, בנפרד ומוחזרים במלואם בביטול אירוע, בדחיית מועד או בכרטיס לא תקין. למוכרים: עמלת מכירה 0%.`;
}

function visibleFaqs(feeLabel) {
  return faqCrawler.items.map((item) =>
    item.question === FEE_QUESTION ? { ...item, answer: buyerFeeAnswer(feeLabel) } : item,
  );
}

function faqPageJsonLd(items) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: items.map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

const FAQ = () => {
  const buyerFeePercent = useBuyerServiceFeePercent();
  const feeLabel = formatBuyerFeePercent(buyerFeePercent);
  const faqs = visibleFaqs(feeLabel);
  const faqMeta = getStaticPageMeta('/faq');

  return (
    <div className="faq-container page-lux page-lux--narrow">
      <PageSeo
        title={faqMeta.title}
        description={faqMeta.description}
        path="/faq"
        breadcrumbs={staticPageBreadcrumbs('/faq')}
        jsonLd={faqPageJsonLd(faqs)}
      />
      <header className="faq-header">
        <span className="page-lux-kicker">עזרה</span>
        <h1>שאלות ותשובות</h1>
        <p><Bidi>{faqCrawler.intro}</Bidi></p>
      </header>

      <div className="faq-list">
        {faqs.map((faq, index) => (
          <details key={faq.question} className="faq-item" open={index === 0}>
            <summary className="faq-summary">
              <h2 className="faq-question-heading"><Bidi>{faq.question}</Bidi></h2>
            </summary>
            <div className="faq-answer">
              <p><Bidi>{faq.answer}</Bidi></p>
            </div>
          </details>
        ))}
      </div>
      <p className="faq-related">
        <Link to="/buyer-guarantee">הגנת הקונה</Link>
        {' · '}
        <Link to="/refunds">החזרים</Link>
        {' · '}
        <Link to="/terms">תקנון</Link>
        {' · '}
        <Link to="/contact">צור קשר</Link>
      </p>
    </div>
  );
};

export default FAQ;
