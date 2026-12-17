import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { AuthModalProvider } from './context/AuthModalContext';
import api, { authAPI, SESSION_EXPIRED_EVENT, siteAPI } from './services/api';
import ProtectedRoute from './components/ProtectedRoute';
import Navbar from './components/Navbar';
import Home from './pages/Home';
import AdminRoute from './components/AdminRoute';
import FloatingWhatsApp from './components/FloatingWhatsApp';
import Footer from './components/Footer';
import CookieBanner from './components/CookieBanner';
import LaunchPromoBanner from './components/LaunchPromoBanner';
import ScrollToTop from './components/ScrollToTop';
import DashboardSkeleton from './components/skeletons/DashboardSkeleton';
import EventDetailsSkeleton from './components/skeletons/EventDetailsSkeleton';
import EventsPageSkeleton from './components/skeletons/EventsPageSkeleton';
import SellFormSkeleton from './components/skeletons/SellFormSkeleton';
import TicketSelectionSkeleton from './components/skeletons/TicketSelectionSkeleton';
import { toastError } from './utils/toast';
import { Analytics } from './utils/analytics';
import { trackGa4Pageview } from './utils/ga4';
import { readPaymePendingOrder, shouldRescuePaymeReturn } from './utils/checkoutGuest';
import { ensureGoogleAdsTag } from './utils/googleAdsConversions';
import { ensureMetaPixel, trackMetaPageView } from './utils/metaPixel';
import { prefetchCriticalRoutesOnIdle, prefetchSellPage } from './utils/routePrefetch';
import { loadPricingSettings } from './services/pricingSettings';
import './App.css';

/* eslint-disable react/prop-types */
const Login = lazy(() => import('./pages/Login'));
const Register = lazy(() => import('./pages/Register'));
const ForgotPassword = lazy(() => import('./pages/ForgotPassword'));
const ResetPassword = lazy(() => import('./pages/ResetPassword'));
const AccessibilityWidget = lazy(() => import('./components/AccessibilityWidget'));
const EventGroupPage = lazy(() => import('./pages/EventGroupPage'));
const EventDetailsPage = lazy(() => import('./pages/EventDetailsPage'));
const TicketSelectionPage = lazy(() => import('./pages/TicketSelectionPage'));
const ArtistPage = lazy(() => import('./pages/ArtistPage'));
const Sell = lazy(() => import('./pages/Sell'));
const Profile = lazy(() => import('./pages/Profile'));
const ProfileWallet = lazy(() => import('./pages/ProfileWallet'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const AdminVerificationPage = lazy(() => import('./pages/AdminVerificationPage'));
const AdminDashboard = lazy(() => import('./pages/AdminDashboard'));
const AdminPayoutsPage = lazy(() => import('./pages/AdminPayoutsPage'));
const AdminOffersPage = lazy(() => import('./pages/AdminOffersPage'));
const AdminGodModePage = lazy(() => import('./pages/AdminGodModePage'));
const FAQ = lazy(() => import('./pages/FAQ'));
const HowItWorksPage = lazy(() => import('./pages/HowItWorksPage'));
const HowToSellPage = lazy(() => import('./pages/HowToSellPage'));
const SafeTicketBuyingGuidePage = lazy(() => import('./pages/SafeTicketBuyingGuidePage'));
const FacebookVsTradetixPage = lazy(() => import('./pages/FacebookVsTradetixPage'));
const Contact = lazy(() => import('./pages/Contact'));
const TermsPage = lazy(() => import('./pages/TermsPage'));
const RefundsPage = lazy(() => import('./pages/RefundsPage'));
const PrivacyPage = lazy(() => import('./pages/PrivacyPage'));
const AboutPage = lazy(() => import('./pages/AboutPage'));
const BuyerGuaranteePage = lazy(() => import('./pages/BuyerGuaranteePage'));
const AccessibilityPage = lazy(() => import('./pages/AccessibilityPage'));
const CancelTransactionPage = lazy(() => import('./pages/CancelTransactionPage'));
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'));
const TodayEventsPage = lazy(() => import('./pages/TodayEventsPage'));
const LastMinuteEventsPage = lazy(() => import('./pages/LastMinuteEventsPage'));
const VenuesIndexPage = lazy(() => import('./pages/VenuesIndexPage'));
const VenueLandingPage = lazy(() => import('./pages/VenueLandingPage'));
const PaymeCheckoutSuccess = lazy(() => import('./pages/PaymeCheckoutSuccess'));
const PaymeCheckoutCancel = lazy(() => import('./pages/PaymeCheckoutCancel'));
const PaymeCheckoutFailure = lazy(() => import('./pages/PaymeCheckoutFailure'));

const ANNOUNCEMENT_CACHE_KEY = 'tradetix_announcement_banner_v1';

function safeReturnTo(value) {
  const raw = typeof value === 'string' && value.startsWith('/') && !value.startsWith('//') ? value : '/';
  return raw.startsWith('/login') ? '/' : raw;
}

function isRetiredPromo(text) {
  const value = String(text || '');
  return /SAFE20/i.test(value) || value.includes('ראש השנה');
}

function readCachedAnnouncementBanner() {
  try {
    const raw = localStorage.getItem(ANNOUNCEMENT_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    const banner_text = String(parsed.banner_text || '').trim();
    if (isRetiredPromo(banner_text)) {
      localStorage.removeItem(ANNOUNCEMENT_CACHE_KEY);
      return null;
    }
    return {
      banner_text,
      is_active: Boolean(parsed.is_active),
    };
  } catch {
    return null;
  }
}

function writeCachedAnnouncementBanner(value) {
  try {
    if (!value) {
      localStorage.removeItem(ANNOUNCEMENT_CACHE_KEY);
      return;
    }
    localStorage.setItem(ANNOUNCEMENT_CACHE_KEY, JSON.stringify(value));
  } catch {
    /* ignore private mode / quota */
  }
}

function RouteSpinner({ label = 'טוען עמוד...' }) {
  return (
    <div className="route-spinner-shell" role="status" aria-live="polite">
      <div className="route-spinner" aria-hidden="true" />
      <p>{label}</p>
    </div>
  );
}

function routeElement(node, fallback = <RouteSpinner />) {
  return <Suspense fallback={fallback}>{node}</Suspense>;
}

/** Ads / legacy links still hit /sell — send them straight into the upload flow. */
function SellMarketingRedirect() {
  const location = useLocation();
  useEffect(() => {
    prefetchSellPage();
  }, []);
  return <Navigate to={`/sell/new${location.search}${location.hash}`} replace />;
}

/** Resume PayMe success when the PSP returns to `/` instead of the success URL. */
function PaymeReturnRescue() {
  const location = useLocation();
  const navigate = useNavigate();
  const rescuedRef = useRef(false);

  useEffect(() => {
    if (rescuedRef.current) return;
    const pending = readPaymePendingOrder();
    if (!shouldRescuePaymeReturn(location.pathname, document.referrer, pending)) return;
    rescuedRef.current = true;
    navigate(`/checkout/payme/success?order_id=${encodeURIComponent(String(pending.id))}`, { replace: true });
  }, [location.pathname, navigate]);

  return null;
}

/** Backend funnel analytics + GA4/Meta pageviews on every React Router navigation. */
function PageTracker() {
  const location = useLocation();
  const isInitialMetaPageView = useRef(true);

  useEffect(() => {
    ensureGoogleAdsTag();
    ensureMetaPixel();
    Analytics.pageView(location.pathname);
    trackGa4Pageview(location.pathname, location.search);

    // The base pixel in index.html tracks the initial load. Track subsequent
    // client-side navigations so every SPA page receives a PageView.
    if (isInitialMetaPageView.current) {
      isInitialMetaPageView.current = false;
    } else {
      trackMetaPageView();
    }
  }, [location.pathname, location.search]);
  return null;
}

function SessionExpiredRedirector() {
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    let lastToastAt = 0;
    const onExpired = (event) => {
      const current = `${location.pathname}${location.search}${location.hash}`;
      const returnTo = safeReturnTo(event.detail?.returnTo || current || '/');
      try {
        sessionStorage.setItem('tradetix_return_to', returnTo);
      } catch {
        /* ignore private mode */
      }
      const now = Date.now();
      if (now - lastToastAt > 1500) {
        toastError('החיבור שלך פג תוקף. אנא התחבר מחדש.');
        lastToastAt = now;
      }
      if (!location.pathname.startsWith('/login')) {
        navigate(`/login?returnTo=${encodeURIComponent(returnTo)}`, {
          replace: true,
          state: { returnTo, sessionExpired: true },
        });
      }
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, [location.pathname, location.search, location.hash, navigate]);

  return null;
}

function AppChrome({ children }) {
  const location = useLocation();
  const isSellerFunnel = location.pathname === '/sell' || location.pathname === '/sell/new';
  const [announcementBanner, setAnnouncementBanner] = useState(null);

  useEffect(() => {
    readCachedAnnouncementBanner();
    let active = true;
    siteAPI
      .getAnnouncementBanner()
      .then((response) => {
        if (!active) return;
        const banner_text = String(response?.data?.banner_text || '').trim();
        const retired = isRetiredPromo(banner_text);
        const next = {
          banner_text: retired ? '' : banner_text,
          is_active: !retired && Boolean(response?.data?.is_active),
        };
        setAnnouncementBanner(next);
        writeCachedAnnouncementBanner(next);
      })
      .catch(() => {
        /* keep cached banner and avoid layout flicker on transient wake-up */
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="App">
      <LaunchPromoBanner
        text={announcementBanner?.banner_text || ''}
        isActive={Boolean(announcementBanner?.is_active)}
      />
      {!isSellerFunnel && <Navbar />}
      <main id="main-content">{children}</main>
      {!isSellerFunnel && <Footer />}
      <CookieBanner />
      {!isSellerFunnel && <FloatingWhatsApp />}
      <Suspense fallback={null}><AccessibilityWidget /></Suspense>
    </div>
  );
}

function App() {
  useEffect(() => {
    authAPI.getCsrf().catch(() => {});
  }, []);

  /**
   * Keep-alive: lightweight GET every 5 min while tab visible to reduce Render cold starts.
   * Uses /api/health/ (no auth); CSRF warmup stays on mount above.
   */
  useEffect(() => {
    const INTERVAL_MS = 5 * 60 * 1000;
    const ping = () => {
      if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return;
      api.get('/health/').catch(() => {});
    };
    const id = window.setInterval(ping, INTERVAL_MS);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => prefetchCriticalRoutesOnIdle(), []);

  useEffect(() => {
    loadPricingSettings().catch(() => {});
  }, []);

  return (
    <AuthProvider>
      <Router>
        <AuthModalProvider>
        <ScrollToTop />
        <PaymeReturnRescue />
        <PageTracker />
        <SessionExpiredRedirector />
        <AppChrome>
          <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/artist/:artistSlug" element={routeElement(<ArtistPage />, <EventsPageSkeleton variant="compact" />)} />
              <Route path="/event/:eventSlug" element={routeElement(<EventDetailsPage />, <EventDetailsSkeleton />)} />
              <Route path="/event-group/:eventName" element={routeElement(<EventGroupPage />, <EventsPageSkeleton variant="compact" />)} />
              <Route path="/ticket/:ticketId" element={routeElement(<TicketSelectionPage />, <TicketSelectionSkeleton />)} />
              <Route path="/login" element={routeElement(<Login />)} />
              <Route path="/register" element={routeElement(<Register />)} />
              <Route path="/forgot-password" element={routeElement(<ForgotPassword />)} />
              <Route path="/reset-password/:uid/:token" element={routeElement(<ResetPassword />)} />
              <Route path="/sell" element={<SellMarketingRedirect />} />
              <Route path="/sell/new" element={routeElement(<Sell />, <SellFormSkeleton />)} />
              <Route path="/profile" element={routeElement(<ProtectedRoute><Profile /></ProtectedRoute>, <DashboardSkeleton />)} />
              <Route path="/profile/wallet" element={routeElement(<ProtectedRoute><ProfileWallet /></ProtectedRoute>, <DashboardSkeleton />)} />
              <Route path="/dashboard" element={routeElement(<ProtectedRoute><Dashboard /></ProtectedRoute>, <DashboardSkeleton />)} />
              <Route
                path="/admin-dashboard"
                element={
                  routeElement(
                    <AdminRoute>
                      <AdminGodModePage />
                    </AdminRoute>,
                    <DashboardSkeleton />
                  )
                }
              />
              <Route
                path="/admin-panel/offers"
                element={
                  routeElement(
                    <AdminRoute>
                      <AdminOffersPage />
                    </AdminRoute>,
                    <DashboardSkeleton />
                  )
                }
              />
              <Route
                path="/admin-panel/payouts"
                element={
                  routeElement(
                    <AdminRoute>
                      <AdminPayoutsPage />
                    </AdminRoute>,
                    <DashboardSkeleton />
                  )
                }
              />
              <Route
                path="/admin-panel"
                element={
                  routeElement(
                    <AdminRoute>
                      <AdminDashboard />
                    </AdminRoute>,
                    <DashboardSkeleton />
                  )
                }
              />
              <Route path="/admin/verification" element={routeElement(<AdminVerificationPage />, <DashboardSkeleton />)} />
              <Route path="/today" element={routeElement(<TodayEventsPage />)} />
              <Route path="/last-minute" element={routeElement(<LastMinuteEventsPage />)} />
              <Route path="/venues" element={routeElement(<VenuesIndexPage />)} />
              <Route path="/venues/:slug" element={routeElement(<VenueLandingPage />)} />
              <Route path="/faq" element={routeElement(<FAQ />)} />
              <Route path="/how-it-works" element={routeElement(<HowItWorksPage />)} />
              <Route path="/how-to-sell" element={routeElement(<HowToSellPage />)} />
              <Route path="/safe-ticket-buying-guide" element={routeElement(<SafeTicketBuyingGuidePage />)} />
              <Route path="/facebook-vs-tradetix" element={routeElement(<FacebookVsTradetixPage />)} />
              <Route path="/contact" element={routeElement(<Contact />)} />
              <Route path="/terms" element={routeElement(<TermsPage />)} />
              <Route path="/privacy" element={routeElement(<PrivacyPage />)} />
              <Route path="/refunds" element={routeElement(<RefundsPage />)} />
              <Route path="/cancel-transaction" element={routeElement(<CancelTransactionPage />)} />
              <Route path="/about" element={routeElement(<AboutPage />)} />
              <Route path="/buyer-guarantee" element={routeElement(<BuyerGuaranteePage />)} />
              <Route path="/buyer-protection" element={routeElement(<BuyerGuaranteePage />)} />
              <Route path="/accessibility" element={routeElement(<AccessibilityPage />)} />
              <Route path="/checkout/payme/success" element={routeElement(<PaymeCheckoutSuccess />, <RouteSpinner label="טוען תוצאת תשלום..." />)} />
              <Route path="/checkout/cancel" element={routeElement(<PaymeCheckoutCancel />, <RouteSpinner label="משחררים כרטיס..." />)} />
              <Route path="/checkout/payme/failure" element={routeElement(<PaymeCheckoutFailure />, <RouteSpinner label="משחררים כרטיס..." />)} />
              <Route path="*" element={routeElement(<NotFoundPage />)} />
          </Routes>
        </AppChrome>
        </AuthModalProvider>
      </Router>
    </AuthProvider>
  );
}

export default App;
