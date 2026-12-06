/* eslint-disable react/prop-types */
import { Link } from 'react-router-dom';
import EventCard from './EventCard';

export default function GeoEventGrid({ events, empty }) {
  if (!events?.length) {
    return <div className="geo-empty">{empty}</div>;
  }
  return (
    <div className="geo-event-grid">
      {events.map((event, index) => (
        <EventCard key={event.id || event.slug || event.date} event={event} gradientIndex={index} />
      ))}
    </div>
  );
}

export function GeoEmptyLinks({ children }) {
  return (
    <>
      {children}
      <div className="geo-links">
        <Link to="/last-minute">הדקה ה-90</Link>
        <Link to="/">כל האירועים</Link>
      </div>
    </>
  );
}
