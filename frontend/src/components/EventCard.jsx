/* eslint-disable react/prop-types */
import { Link } from 'react-router-dom';
import { formatTicketStubDate } from '../utils/eventLocalTime';
import { eventHref } from '../utils/eventSeo';
import { sellTicketsPathForEvent } from '../utils/sellEventPrefill';
import { eventCardImageUrl } from '../utils/homeDiscover';
import { startingPriceLabel } from './home/homeLuxUtils';
import HomeTicketStub from './HomeTicketStub';

/**
 * Homepage event tile — ticket stub with the existing buy/sell actions.
 */
export default function EventCard({
  event,
  formatEventDateHe,
  onNavigate,
  dateVariantCount,
  variant = 'default',
  hasListings,
  gradientIndex = 0,
  imageUrl = '',
}) {
  void formatEventDateHe;
  void variant;
  void hasListings;

  const title = event.name || 'אירוע';
  const city = String(event.city || '').trim();
  const datesCount =
    typeof dateVariantCount === 'number' && Number.isFinite(dateVariantCount) && dateVariantCount > 0
      ? dateVariantCount
      : event?.date
        ? 1
        : 0;
  const when = datesCount === 1 ? formatTicketStubDate(event?.date) : null;
  const buyHref = eventHref(event);
  const sellHref = sellTicketsPathForEvent(event);

  return (
    <HomeTicketStub
      title={title}
      city={city}
      count={datesCount > 1 ? datesCount : null}
      dateLabel={when?.primary || ''}
      dateSub={when?.sub || ''}
      gradientIndex={gradientIndex}
      imageUrl={imageUrl || eventCardImageUrl(event)}
      waitlistCount={Number(event?.waitlist_count) || 0}
      stretchHref={buyHref}
      priceLabel={startingPriceLabel(event)}
      onActivate={onNavigate}
    >
      <Link to={buyHref} className="btn" onClick={(e) => e.stopPropagation()}>
        לרכישת כרטיסים
      </Link>
      <Link to={sellHref} className="btn btn--quiet" onClick={(e) => e.stopPropagation()}>
        מכירת כרטיס
      </Link>
    </HomeTicketStub>
  );
}
