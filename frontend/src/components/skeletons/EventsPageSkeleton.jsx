import './EventsPageSkeleton.css';

/**
 * Premium loading layout for home / browse views.
 * Home variant mirrors Viagogo-style horizontal rows (no category pills).
 */
const EventsPageSkeleton = ({ variant = 'home' }) => (
  <div className={`events-page-skeleton events-page-skeleton--${variant}`} role="status" aria-live="polite">
    <span className="visually-hidden">{variant === 'home' ? 'טוען אירועים' : 'טוען רשימה'}</span>
    <div className="eps-shimmer eps-hero" aria-hidden="true" />
    {variant === 'home' ? (
      <>
        {[1, 2, 3].map((row) => (
          <div key={row} className="eps-home-row" aria-hidden="true">
            <div className="eps-shimmer eps-home-row-title" />
            <div className="eps-home-scroll">
              {[1, 2, 3].map((c) => (
                <div key={c} className="eps-stub">
                  <div className="eps-shimmer eps-stub-accent" />
                  <div className="eps-stub-body">
                    <div className="eps-shimmer eps-stub-title" />
                    <div className="eps-shimmer eps-stub-sub" />
                    <div className="eps-shimmer eps-stub-btn" />
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </>
    ) : (
      <>
        <div className="eps-pills">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="eps-shimmer eps-pill" />
          ))}
        </div>
        <div className="eps-section-bar eps-shimmer" />
        <div className="eps-grid">
          {Array.from({ length: variant === 'compact' ? 4 : 8 }).map((_, i) => (
            <div key={i} className="eps-card">
              <div className="eps-shimmer eps-card-thumb" />
              <div className="eps-shimmer eps-card-line eps-card-line--title" />
              <div className="eps-shimmer eps-card-line eps-card-line--sub" />
              <div className="eps-shimmer eps-card-line eps-card-line--meta" />
            </div>
          ))}
        </div>
      </>
    )}
  </div>
);

export default EventsPageSkeleton;
