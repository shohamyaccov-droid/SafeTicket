/* eslint-disable react/prop-types */
import { Link } from 'react-router-dom';
import { sellTicketsPathForEvent, waitlistDemandCount } from '../utils/sellEventPrefill';
import './SellerWaitlistCta.css';

/**
 * Seller-facing waitlist demand banner. Renders nothing when nobody is waiting.
 */
export default function SellerWaitlistCta({ event, variant = 'card' }) {
  const count = waitlistDemandCount(event);
  if (!count) return null;
  const who = count === 1 ? 'אדם אחד מחכה' : `${count} אנשים מחכים`;
  return (
    <div className={`seller-waitlist-cta seller-waitlist-cta--${variant}`} dir="rtl">
      <span className="seller-waitlist-cta__seal" aria-hidden="true" />
      <p className="seller-waitlist-cta__text">{who} לכרטיס לאירוע הזה.</p>
      <Link
        to={sellTicketsPathForEvent(event)}
        className="seller-waitlist-cta__link"
        onClick={(e) => e.stopPropagation()}
      >
        יש לכם כרטיס? מכרו אותו ←
      </Link>
    </div>
  );
}
