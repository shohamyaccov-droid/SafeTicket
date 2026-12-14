/* eslint-disable react/prop-types */
import { Fragment } from 'react';

// Emails, phone numbers and Latin runs (e.g. "TradeTix") get isolated so Hebrew punctuation around them
// does not jump to the wrong side of the run in RTL text. Text content is unchanged.
const BIDI_RUN = /([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+|\b0\d{1,2}-\d{7}\b|[A-Za-z][A-Za-z0-9.]*(?:\s[A-Za-z][A-Za-z0-9.]*)*)/g;

export default function Bidi({ children }) {
  if (typeof children !== 'string' || !children) return children ?? null;
  const parts = children.split(BIDI_RUN);
  return (
    <>
      {parts.map((part, index) =>
        index % 2 === 1 ? <bdi key={index}>{part}</bdi> : <Fragment key={index}>{part}</Fragment>,
      )}
    </>
  );
}
