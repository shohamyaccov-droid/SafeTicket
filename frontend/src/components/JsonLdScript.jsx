/* eslint-disable react/prop-types */
import { useEffect } from 'react';
import { safeJsonLdString } from '../utils/eventSeo';

/**
 * Helmet often fails to persist <script type="application/ld+json"> in the live DOM.
 * Append the node to document.head so crawlers and DevTools see it after SPA navigation.
 */
export default function JsonLdScript({ data, id = 'tradetix-jsonld' }) {
  const payload = data && typeof data === 'object' ? safeJsonLdString(data) : '';

  useEffect(() => {
    if (!payload || typeof document === 'undefined') return undefined;

    let applying = false;
    const upsert = () => {
      if (applying) return;
      applying = true;
      try {
        let el = document.getElementById(id);
        if (el && el.getAttribute('type') !== 'application/ld+json') {
          el.remove();
          el = null;
        }
        if (!el) {
          el = document.createElement('script');
          el.type = 'application/ld+json';
          el.id = id;
          el.setAttribute('data-seo-jsonld', '1');
          document.head.appendChild(el);
        }
        if (el.text !== payload) el.text = payload;
      } finally {
        applying = false;
      }
    };

    upsert();
    const observer = new MutationObserver(() => {
      const el = document.getElementById(id);
      if (!el || el.text !== payload) upsert();
    });
    observer.observe(document.head, { childList: true });
    return () => {
      observer.disconnect();
      document.getElementById(id)?.remove();
    };
  }, [id, payload]);

  return null;
}
