import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import {
  ESCROW_RELEASE_HOURS,
  LAST_UPDATED_HE,
  OPERATOR_LINE,
  SELLER_FEE_PERCENT,
} from '../config/legalConfig';
import '../styles/page-lux.css';
import './Terms.css';

const AboutPage = () => {
  const meta = getStaticPageMeta('/about');
  return (
    <div className="terms-container page-lux page-lux--narrow">
      <PageSeo title={meta.title} description={meta.description} path="/about" breadcrumbs={staticPageBreadcrumbs('/about')} />
      <article className="terms-card">
        <h1 className="terms-title">אודות TradeTix</h1>
        <p style={{ textAlign: 'center', color: '#6b7280' }}>עודכן לאחרונה: {LAST_UPDATED_HE}</p>
        <section className="terms-section">
          <p>
            TradeTix היא זירת תיווך דיגיטלית בין מוכרים וקונים פרטיים לכרטיסים יד שנייה.
            האתר אינו מוכר את הכרטיס, אינו הקופה הראשית ואינו מפיק האירועים. הסכם המכר הוא בין המוכר לקונה.
          </p>
          <p>
            כספי הכרטיס נשמרים בנאמנות ומשתחררים למוכר {ESCROW_RELEASE_HOURS} שעות אחרי תום האירוע.
            עמלת המוכר: {SELLER_FEE_PERCENT}%.
          </p>
          <p>{OPERATOR_LINE}</p>
          <p>
            <Link to="/how-it-works">איך זה עובד</Link> · <Link to="/terms">תקנון</Link> · <Link to="/contact">צור קשר</Link>
          </p>
        </section>
      </article>
    </div>
  );
};

export default AboutPage;
