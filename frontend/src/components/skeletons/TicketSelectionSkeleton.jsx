import './TicketSelectionSkeleton.css';

/** Matches the ticket-detail card so the page does not flash a blank spinner. */
const TicketSelectionSkeleton = () => (
  <div className="ticket-selection-container" role="status" aria-live="polite">
    <span className="visually-hidden">טוען פרטי כרטיס</span>
    <div className="tsk" aria-hidden="true">
      <div className="tsk-shimmer tsk-back" />
      <div className="tsk-shimmer tsk-title" />
      <div className="tsk-card">
        <div className="tsk-shimmer tsk-line" />
        <div className="tsk-shimmer tsk-line tsk-line--short" />
        <div className="tsk-shimmer tsk-line" />
        <div className="tsk-shimmer tsk-line tsk-line--price" />
      </div>
      <div className="tsk-shimmer tsk-cta" />
    </div>
  </div>
);

export default TicketSelectionSkeleton;
