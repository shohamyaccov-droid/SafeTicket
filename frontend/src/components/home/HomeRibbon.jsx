const CITIES = ['תל אביב', 'ירושלים', 'חיפה', 'קיסריה', 'באר שבע'];
const CATS = ['הופעות', 'ספורט', 'סטנדאפ', 'תיאטרון', 'פסטיבלים'];

function Row({ words }) {
  return (
    <div className="hl-ribbon__row">
      {words.map((w, i) => (
        <span key={w}>
          {w}
          {i < words.length - 1 ? <i>·</i> : null}
        </span>
      ))}
    </div>
  );
}

/** Decorative scroll-linked type. There are no city landing links on the site, so it is aria-hidden. */
export default function HomeRibbon() {
  return (
    <section className="hl-ribbon" data-scroll="flow" aria-hidden="true">
      <Row words={CITIES} />
      <Row words={CATS} />
    </section>
  );
}
