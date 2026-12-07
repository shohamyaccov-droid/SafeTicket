/* eslint-disable react/prop-types */
import facts from '../content/quotable-facts.json';

export default function QuotableFacts({ heading }) {
  const title = heading || facts.heading;
  return (
    <section className="quotable-facts" aria-labelledby="quotable-facts-heading">
      <h2 id="quotable-facts-heading">{title}</h2>
      <dl>
        {facts.items.map((item) => (
          <div key={item.term}>
            <dt>{item.term}</dt>
            <dd>{item.detail}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
