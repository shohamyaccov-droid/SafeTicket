import React, { useEffect, useState } from 'react';
import ReactDOM from 'react-dom/client';
import { HelmetProvider } from 'react-helmet-async';
import { Toaster } from 'react-hot-toast';
import { PostHogProvider } from 'posthog-js/react';
import App from './App.jsx';
import ErrorBoundary from './components/ErrorBoundary.jsx';
import { applyCookieConsent, nonEssentialAllowed, readCookieConsent } from './utils/cookieConsent';
import './index.css';

const options = {
  api_host: import.meta.env.VITE_PUBLIC_POSTHOG_HOST,
};

function AnalyticsRoot({ children }) {
  const [allow, setAllow] = useState(() => nonEssentialAllowed());
  useEffect(() => {
    applyCookieConsent(readCookieConsent());
    const sync = () => {
      applyCookieConsent(readCookieConsent());
      setAllow(nonEssentialAllowed());
    };
    window.addEventListener('tradetix-cookie-consent', sync);
    return () => window.removeEventListener('tradetix-cookie-consent', sync);
  }, []);
  const token = import.meta.env.VITE_PUBLIC_POSTHOG_PROJECT_TOKEN;
  if (!allow || !token) return children;
  return (
    <PostHogProvider apiKey={token} options={options}>
      {children}
    </PostHogProvider>
  );
}

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <AnalyticsRoot>
        <HelmetProvider>
          <App />
          <Toaster
            position="top-center"
            toastOptions={{
              duration: 4000,
              style: { direction: 'rtl' },
            }}
          />
        </HelmetProvider>
      </AnalyticsRoot>
    </ErrorBoundary>
  </React.StrictMode>,
);






