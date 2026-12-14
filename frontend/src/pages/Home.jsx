import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { eventHref } from '../utils/eventSeo';
import { DEFAULT_SITE_DESCRIPTION, DEFAULT_SITE_TITLE } from '../utils/siteSeo';
import { PUBLIC_SITE_ORIGIN } from '../utils/publicSite';
import { buildOrganizationJsonLd, buildWebSiteJsonLd } from '../config/geoConfig';
import PageSeo from '../components/PageSeo';
import { artistAPI, eventAPI, siteAPI } from '../services/api';
import { createListFetchAbort } from '../utils/listFetch';
import { prefetchEventDetailsPage } from '../utils/routePrefetch';
import EventsPageSkeleton from '../components/skeletons/EventsPageSkeleton';
import EmptyState from '../components/EmptyState';
import EventCard from '../components/EventCard';
import PerformerCard from '../components/PerformerCard';
import {
  groupEventsByPerformer,
  sortPerformersByDemand,
  performerNavigateTarget,
  applySportEventPlaceholder,
  filterSeasonSportsEvents,
} from '../utils/homeDiscover';
import { formatEventLocation } from '../utils/eventLocalTime';
import { useBodyScrollLock } from '../hooks/useBodyScrollLock';
import HomeHero, { scrollToId } from '../components/home/HomeHero';
import HomeLuxStub from '../components/home/HomeLuxStub';
import HomeRibbon from '../components/home/HomeRibbon';
import HomeHowItWorks from '../components/home/HomeHowItWorks';
import HomeSellBand from '../components/home/HomeSellBand';
import HomeClose from '../components/home/HomeClose';
import { useScrollProgress } from '../components/home/useScrollProgress';
import {
  HOME_CATEGORIES,
  eventMatchesHomeCategory,
  pickFeaturedEvent,
  sortByDemand,
} from '../components/home/homeLuxUtils';
import './Home.css';
import '../components/home/HomeLux.css';

/* eslint-disable react/prop-types */
function sharedEventCity(events) {
  let city = '';
  for (const ev of events || []) {
    const next = String(ev?.city || '').trim();
    if (!next) continue;
    if (!city) city = next;
    else if (city !== next) return '';
  }
  return city;
}

const HOME_ROW_ACCENT_OFFSET = {
  'last-minute': 0,
  recommended: 2,
  music: 4,
  'sports-season': 1,
  standup: 3,
  sports: 5,
};

const RECOMMENDED_ROW_SUBTITLE = 'נשלח לכם מייל כשיעלה כרטיס מתאים לאירוע.';

function formatEventDateHe(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('he-IL', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const HOME_PAGE_TITLE = DEFAULT_SITE_TITLE;
const HOME_PAGE_DESCRIPTION = DEFAULT_SITE_DESCRIPTION;
const HOME_WEBSITE_JSON_LD = buildWebSiteJsonLd(PUBLIC_SITE_ORIGIN, HOME_PAGE_DESCRIPTION);

function HomeSeo() {
  const [organizationJsonLd, setOrganizationJsonLd] = useState(() =>
    buildOrganizationJsonLd(PUBLIC_SITE_ORIGIN),
  );

  useEffect(() => {
    let active = true;
    siteAPI
      .getTrustStats()
      .then((res) => {
        if (!active) return;
        setOrganizationJsonLd(
          buildOrganizationJsonLd(PUBLIC_SITE_ORIGIN, res?.data?.verified_reviews),
        );
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  return (
    <PageSeo
      title={HOME_PAGE_TITLE}
      description={HOME_PAGE_DESCRIPTION}
      path="/"
      breadcrumbs={[{ name: 'דף הבית', path: '/' }]}
      jsonLd={HOME_WEBSITE_JSON_LD}
      extraJsonLd={[organizationJsonLd]}
    />
  );
}

const Home = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [events, setEvents] = useState([]);
  const [lastMinuteEvents, setLastMinuteEvents] = useState([]);
  const [seasonSportsEvents, setSeasonSportsEvents] = useState([]);
  const [artists, setArtists] = useState([]);
  const [recommendedArtists, setRecommendedArtists] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [retryKey, setRetryKey] = useState(0);
  const [searchQuery, setSearchQuery] = useState(() => searchParams.get('q') ?? '');
  const rootRef = useRef(null);
  const [category, setCategory] = useState('all');
  const [datePickGroup, setDatePickGroup] = useState(null);
  const qFromUrl = searchParams.get('q') ?? '';

  useEffect(() => {
    setSearchQuery(qFromUrl);
  }, [qFromUrl]);

  const setSearchQuerySynced = useCallback(
    (value) => {
      setSearchQuery(value);
      const t = value.trim();
      setSearchParams(t ? { q: t } : {}, { replace: true });
    },
    [setSearchParams]
  );

  useEffect(() => {
    const { signal, clear, abort } = createListFetchAbort();
    let cancelled = false;

    const fetchData = async () => {
      setLoadError(null);
      setLoading(true);
      try {
        const [
          eventsResponse,
          lastMinuteResponse,
          seasonSportsResponse,
          artistsResponse,
          recommendedArtistsResponse,
        ] = await Promise.all([
          eventAPI.getEvents({ signal }),
          eventAPI.getEvents({ signal, params: { last_minute: '1' } }),
          eventAPI.getEvents({
            signal,
            params: { high_demand: '1', category: 'football,basketball' },
          }),
          artistAPI.getArtists({ signal }),
          artistAPI.getArtists({ signal, params: { recommended: '1' } }),
        ]);
        if (cancelled) return;

        let eventsData = [];
        if (eventsResponse.data) {
          if (Array.isArray(eventsResponse.data)) {
            eventsData = eventsResponse.data;
          } else if (eventsResponse.data.results && Array.isArray(eventsResponse.data.results)) {
            eventsData = eventsResponse.data.results;
          }
        }
        setEvents(eventsData);

        let lastMinuteData = [];
        if (lastMinuteResponse.data) {
          if (Array.isArray(lastMinuteResponse.data)) {
            lastMinuteData = lastMinuteResponse.data;
          } else if (lastMinuteResponse.data.results && Array.isArray(lastMinuteResponse.data.results)) {
            lastMinuteData = lastMinuteResponse.data.results;
          }
        }
        setLastMinuteEvents(lastMinuteData);

        let seasonSportsData = [];
        if (seasonSportsResponse.data) {
          if (Array.isArray(seasonSportsResponse.data)) {
            seasonSportsData = seasonSportsResponse.data;
          } else if (seasonSportsResponse.data.results && Array.isArray(seasonSportsResponse.data.results)) {
            seasonSportsData = seasonSportsResponse.data.results;
          }
        }
        setSeasonSportsEvents(seasonSportsData);
        const artistsPayload = artistsResponse?.data;
        const artistsData = Array.isArray(artistsPayload)
          ? artistsPayload
          : Array.isArray(artistsPayload?.results)
            ? artistsPayload.results
            : [];
        setArtists(artistsData);
        const recommendedPayload = recommendedArtistsResponse?.data;
        const recommendedData = Array.isArray(recommendedPayload)
          ? recommendedPayload
          : Array.isArray(recommendedPayload?.results)
            ? recommendedPayload.results
            : [];
        setRecommendedArtists(recommendedData);
        prefetchEventDetailsPage();
      } catch (error) {
        if (cancelled) return;
        const msg = error?.message || '';
        const code = error?.code;
        const aborted =
          code === 'ERR_CANCELED' ||
          error?.name === 'CanceledError' ||
          msg.toLowerCase().includes('canceled');
        setLoadError(aborted ? 'timeout' : 'error');
        setEvents([]);
        setLastMinuteEvents([]);
        setSeasonSportsEvents([]);
        setArtists([]);
        setRecommendedArtists([]);
      } finally {
        clear();
        if (!cancelled) setLoading(false);
      }
    };

    fetchData();
    return () => {
      cancelled = true;
      abort();
      clear();
    };
  }, [retryKey]);

  const todayStart = useMemo(() => {
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    return d;
  }, []);

  const upcomingEvents = useMemo(
    () =>
      [...(events || [])].filter((event) => {
        if (!event?.date) return false;
        if (new Date(event.date) < todayStart) return false;
        return true;
      }),
    [events, todayStart]
  );

  const inventoryEvents = useMemo(() => {
    let list = upcomingEvents;

    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase().trim();
      list = list.filter((event) => {
        const eventName = event.name?.toLowerCase() || '';
        const artistName =
          event.artist_detail?.name?.toLowerCase() || event.artist_name?.toLowerCase() || '';
        const city = event.city?.toLowerCase() || '';
        const venue = event.venue?.toLowerCase() || '';
        return (
          eventName.includes(q) ||
          artistName.includes(q) ||
          city.includes(q) ||
          venue.includes(q)
        );
      });
    }

    return list;
  }, [upcomingEvents, searchQuery]);

  const artistPerformerPlaceholders = useMemo(
    () => {
      const q = searchQuery.toLowerCase().trim();
      return (artists || [])
        .filter((artist) => {
          if (!q) return true;
          return String(artist.name || '').toLowerCase().includes(q);
        })
        .map((artist) => ({
          key: `artist:${artist.id}`,
          artistId: artist.id,
          artistSlug: artist.slug || null,
          performerName: artist.name || 'אמן',
          imageUrl: artist.image_url || '',
          category: artist.category || 'music',
          events: [],
          eventCount: 0,
          totalTickets: Number(artist.total_tickets_count) || 0,
          nextDate: null,
          hasTickets: (Number(artist.total_tickets_count) || 0) > 0,
          waitlistOnly: true,
          orderingPriority: Number(artist.ordering_priority) || 0,
        }));
    },
    [artists, searchQuery]
  );

  const mergePerformerGroupsWithArtists = useCallback(
    (groups) => {
      const merged = [...groups];
      const seenArtistIds = new Set(
        groups
          .map((group) => (group.artistId != null ? String(group.artistId) : null))
          .filter(Boolean)
      );

      for (const artistGroup of artistPerformerPlaceholders) {
        if (artistGroup.artistId != null && seenArtistIds.has(String(artistGroup.artistId))) continue;
        merged.push(artistGroup);
      }
      return sortPerformersByDemand(merged);
    },
    [artistPerformerPlaceholders]
  );

  const allPerformers = useMemo(
    () => mergePerformerGroupsWithArtists(groupEventsByPerformer(inventoryEvents)),
    [inventoryEvents, mergePerformerGroupsWithArtists]
  );

  const lastMinuteDisplayEvents = useMemo(() => {
    const list = Array.isArray(lastMinuteEvents) ? lastMinuteEvents : [];
    if (!searchQuery.trim()) return list;
    const q = searchQuery.toLowerCase().trim();
    return list.filter((event) => {
      const eventName = event.name?.toLowerCase() || '';
      const artistName =
        event.artist_detail?.name?.toLowerCase() || event.artist_name?.toLowerCase() || '';
      const city = event.city?.toLowerCase() || '';
      const venue = event.venue?.toLowerCase() || '';
      return eventName.includes(q) || artistName.includes(q) || city.includes(q) || venue.includes(q);
    });
  }, [lastMinuteEvents, searchQuery]);

  const seasonSportsDisplayEvents = useMemo(() => {
    const fromApi = Array.isArray(seasonSportsEvents) ? seasonSportsEvents : [];
    const merged = fromApi.length ? fromApi : filterSeasonSportsEvents(inventoryEvents);
    const withImages = filterSeasonSportsEvents(merged).map(applySportEventPlaceholder);
    if (!searchQuery.trim()) return withImages;
    const q = searchQuery.toLowerCase().trim();
    return withImages.filter((event) => {
      const eventName = event.name?.toLowerCase() || '';
      const artistName =
        event.artist_detail?.name?.toLowerCase() || event.artist_name?.toLowerCase() || '';
      const home = event.home_team?.toLowerCase() || '';
      const away = event.away_team?.toLowerCase() || '';
      const city = event.city?.toLowerCase() || '';
      const venue = event.venue?.toLowerCase() || '';
      return (
        eventName.includes(q) ||
        artistName.includes(q) ||
        home.includes(q) ||
        away.includes(q) ||
        city.includes(q) ||
        venue.includes(q)
      );
    });
  }, [seasonSportsEvents, inventoryEvents, searchQuery]);

  const recommendedArtistIds = useMemo(
    () =>
      new Set(
        (recommendedArtists || [])
          .map((artist) => (artist?.id != null ? String(artist.id) : null))
          .filter(Boolean)
      ),
    [recommendedArtists]
  );

  const recommendedPerformers = useMemo(
    () =>
      allPerformers
        .filter((group) => group.artistId != null && recommendedArtistIds.has(String(group.artistId)))
        .slice(0, 8),
    [allPerformers, recommendedArtistIds]
  );

  const performersByArtistCategory = useCallback(
    (category) => sortPerformersByDemand(allPerformers.filter((group) => group.category === category)),
    [allPerformers]
  );

  const musicPerformers = useMemo(() => performersByArtistCategory('music'), [performersByArtistCategory]);
  const standupPerformers = useMemo(() => performersByArtistCategory('standup'), [performersByArtistCategory]);
  const sportsPerformers = useMemo(() => performersByArtistCategory('sports'), [performersByArtistCategory]);

  const handlePerformerNavigate = useCallback(
    (group) => {
      const target = performerNavigateTarget(group);
      if (target.type === 'event' || target.type === 'artist') {
        navigate(target.href);
        return;
      }
      if (target.type === 'picker' && group?.events?.length) {
        setDatePickGroup({
          displayEvent: group.events[0],
          events: group.events,
          count: group.eventCount,
        });
      }
    },
    [navigate]
  );


  useEffect(() => {
    if (!datePickGroup) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') setDatePickGroup(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [datePickGroup]);

  useBodyScrollLock(Boolean(datePickGroup));

  const featuredEvent = useMemo(() => pickFeaturedEvent(upcomingEvents), [upcomingEvents]);
  const mostWantedEvents = useMemo(
    () => sortByDemand(inventoryEvents).filter((ev) => eventMatchesHomeCategory(ev, category)).slice(0, 8),
    [inventoryEvents, category]
  );
  const hasAnyContent =
    inventoryEvents.length > 0 || allPerformers.length > 0 || seasonSportsDisplayEvents.length > 0;

  // Keep the pinned stages below the sticky global navbar (measured, so it follows banners and fonts).
  useEffect(() => {
    const root = rootRef.current;
    const nav = typeof document !== 'undefined' ? document.querySelector('.navbar') : null;
    if (!root || !nav) return undefined;
    const apply = () => {
      root.style.setProperty('--nav-h', `${Math.round(nav.getBoundingClientRect().height)}px`);
    };
    apply();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => {
      apply();
      window.dispatchEvent(new Event('resize'));
    });
    ro.observe(nav);
    return () => ro.disconnect();
  }, []);

  useScrollProgress(rootRef);

  const goToResults = useCallback(() => scrollToId('tickets'), []);
  const pickCategory = useCallback(
    (id) => {
      setCategory(id);
      scrollToId('tickets');
    },
    []
  );

  /** @typedef {'performer'|'event'|'lastMinute'} CarouselKind */

  /**
   * Horizontal discovery row (Viagogo-style structure, TradeTix styling).
   * @param {{ title: string, slug?: string, kind: CarouselKind, performers?: object[], events?: object[] }} props
   */
  const CarouselSection = ({ title, slug, kind, performers = [], events = [] }) => {
    const id = slug || String(title).replace(/\s+/g, '-');
    const scrollRef = useRef(null);
    const dragRef = useRef(null);
    const accentOffset = HOME_ROW_ACCENT_OFFSET[id] || 0;
    const subtitle = id === 'recommended' ? RECOMMENDED_ROW_SUBTITLE : '';

    const items = useMemo(
      () => (kind === 'performer' ? performers : kind === 'lastMinute' || kind === 'event' ? events : []),
      [events, kind, performers]
    );

    const scrollRail = (left) => {
      scrollRef.current?.scrollBy({ left, behavior: 'smooth' });
    };

    const onRailPointerDown = (e) => {
      if (e.pointerType !== 'mouse' || e.button !== 0) return;
      if (e.target.closest('button, a.btn')) return;
      const el = scrollRef.current;
      if (!el) return;
      // Do not capture the pointer until the user actually drags. Capture
      // retargets the click to the rail, so the card link never receives it.
      dragRef.current = { id: e.pointerId, x: e.clientX, left: el.scrollLeft, moved: false, captured: false };
    };

    const onRailPointerMove = (e) => {
      const drag = dragRef.current;
      if (!drag || drag.id !== e.pointerId) return;
      const dx = e.clientX - drag.x;
      if (Math.abs(dx) > 5) drag.moved = true;
      if (!drag.moved) return;
      const el = scrollRef.current;
      if (!el) return;
      if (!drag.captured) {
        el.setPointerCapture?.(e.pointerId);
        drag.captured = true;
        el.classList.add('is-dragging');
      }
      el.scrollLeft = drag.left - dx;
    };

    const endRailDrag = (e) => {
      const drag = dragRef.current;
      if (!drag || drag.id !== e.pointerId) return;
      dragRef.current = null;
      const el = scrollRef.current;
      el?.classList.remove('is-dragging');
      if (drag.moved && el) {
        const blockClick = (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          el.removeEventListener('click', blockClick, true);
        };
        el.addEventListener('click', blockClick, true);
      }
    };

    if (!items?.length) return null;

    return (
      <section
        className={`home-ticket-section${items.length <= 3 ? ' home-ticket-section--few' : ''}${
          items.length === 1 ? ' home-ticket-section--single' : ''
        }`}
        aria-labelledby={`row-${id}`}
        data-home-row={id}
      >
        <div className="home-ticket-head">
          <div className="home-ticket-heading">
            <h2 id={`row-${id}`} className="h2">
              {title}
            </h2>
            {subtitle ? <p className="home-ticket-sub">{subtitle}</p> : null}
          </div>
          <div className="home-ticket-arrows">
            <button
              type="button"
              className="arw"
              onClick={() => scrollRail(-366)}
              aria-label="גלילה קדימה ברשימה"
            >
              <span aria-hidden="true">←</span>
            </button>
            <button
              type="button"
              className="arw"
              onClick={() => scrollRail(366)}
              aria-label="גלילה אחורה ברשימה"
            >
              <span aria-hidden="true">→</span>
            </button>
          </div>
        </div>
        <div
          ref={scrollRef}
          className="rail"
          role="list"
          onPointerDown={onRailPointerDown}
          onPointerMove={onRailPointerMove}
          onPointerUp={endRailDrag}
          onPointerCancel={endRailDrag}
        >
          {kind === 'performer'
            ? performers.map((group, index) => {
                const target = performerNavigateTarget(group);
                const singleEv =
                  group.eventCount === 1 && group.events?.length >= 1 ? group.events[0] : null;
                return (
                  <PerformerCard
                    key={group.key}
                    performerName={group.performerName}
                    eventCount={group.eventCount}
                    totalTickets={group.totalTickets}
                    href={target.href || ''}
                    singleEvent={singleEv}
                    city={sharedEventCity(group.events)}
                    gradientIndex={index + accentOffset}
                    imageUrl={group.imageUrl}
                    waitlistOnly={Boolean(group.waitlistOnly)}
                    waitlistCount={Number(group.waitlistCount) || 0}
                    onNavigate={() => handlePerformerNavigate(group)}
                    onNotify={() => handlePerformerNavigate(group)}
                  />
                );
              })
            : events.map((ev, index) => (
                <EventCard
                  key={`ev-${ev.id}`}
                  event={ev}
                  formatEventDateHe={formatEventDateHe}
                  variant={kind === 'lastMinute' ? 'lastMinute' : 'default'}
                  hasListings={(Number(ev.tickets_count) || 0) > 0}
                  gradientIndex={index + accentOffset}
                  onNavigate={() => navigate(eventHref(ev))}
                />
              ))}
        </div>
      </section>
    );
  };

  return (
    <div className="home-container home-lux" ref={rootRef}>
      <HomeSeo />
      <HomeHero
        searchQuery={searchQuery}
        onSearchChange={setSearchQuerySynced}
        onSearchSubmit={goToResults}
        category={category}
        onCategory={pickCategory}
        featured={featuredEvent}
      />

      <section id="tickets" className="hl-sec" aria-labelledby="hl-wanted-title">
        <div className="hl-wrap">
          <div className="hl-sec__h">
            <h2 id="hl-wanted-title">
              הכי מבוקשים <em>עכשיו</em>
            </h2>
            {!loadError && hasAnyContent ? (
              <a
                href="#discover"
                className="hl-sec__link"
                onClick={(e) => {
                  e.preventDefault();
                  scrollToId('discover');
                }}
              >
                לכל האירועים
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path d="M15 5l-7 7 7 7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </a>
            ) : null}
          </div>
          <div className="hl-cats" role="group" aria-label="סינון לפי קטגוריה">
            {HOME_CATEGORIES.map((c) => (
              <button
                key={c.id}
                type="button"
                className={`hl-cat${category === c.id ? ' is-on' : ''}`}
                aria-pressed={category === c.id}
                onClick={() => setCategory(c.id)}
              >
                {c.label}
              </button>
            ))}
          </div>
          {loading ? (
            <div className="hl-skel">
              <EventsPageSkeleton variant="home" />
            </div>
          ) : loadError ? (
            <div className="home-empty-wrap">
              <div className="home-load-error" role="alert">
                <span className="home-load-error__icon" aria-hidden="true">
                  <svg width="28" height="28" viewBox="0 0 24 24" fill="none">
                    <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="1.75" />
                    <path d="M12 7.5v5.5" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" />
                    <circle cx="12" cy="16.4" r="1.1" fill="currentColor" />
                  </svg>
                </span>
                <h2 className="home-load-error__title">לא הצלחנו לטעון אירועים</h2>
                <p className="home-load-error__text">
                  {loadError === 'timeout'
                    ? 'הטעינה ארכה יותר מדי (ייתכן שהשרת מתעורר). נסו שוב.'
                    : 'בדקו את החיבור לאינטרנט ונסו שוב.'}
                </p>
                <button type="button" className="home-retry-button" onClick={() => setRetryKey((k) => k + 1)}>
                  נסו שוב
                </button>
              </div>
            </div>
          ) : !hasAnyContent ? (
            <div className="home-empty-wrap">
              <EmptyState
                icon="🎫"
                title="אין אירועים להצגה"
                description="נסו לרענן מאוחר יותר או לשנות את החיפוש."
                actionLabel="איפוס חיפוש"
                onAction={() => setSearchQuerySynced('')}
              />
            </div>
          ) : mostWantedEvents.length > 0 ? (
            <div className="hl-stubs" role="list">
              {mostWantedEvents.map((ev, i) => (
                <div className="hl-stubs__item" role="listitem" key={`mw-${ev.id}`}>
                  <HomeLuxStub event={ev} index={i} />
                </div>
              ))}
            </div>
          ) : (
            <div className="hl-empty" role="status">
              <p>{category === 'all' ? 'אין כרגע אירועים להצגה.' : 'אין כרגע אירועים להצגה בקטגוריה הזו.'}</p>
              {category !== 'all' ? (
                <button type="button" className="hl-btn hl-btn--line" onClick={() => setCategory('all')}>
                  הצגת הכול
                </button>
              ) : null}
            </div>
          )}
        </div>
      </section>

      <HomeRibbon />

      {!loading && !loadError && hasAnyContent ? (
        <section id="discover" className="home-layout" aria-label="אירועים ואמנים">
          <div className="home-viagogo-rows viagogo-home-discover home-layout__rows">
            <CarouselSection
              slug="last-minute"
              title="כרטיסים של הדקה ה-90"
              kind="lastMinute"
              events={lastMinuteDisplayEvents}
            />
            <CarouselSection
              slug="recommended"
              title="מומלצים"
              kind="performer"
              performers={recommendedPerformers}
            />
            <CarouselSection slug="music" title="הופעות" kind="performer" performers={musicPerformers} />
            <CarouselSection
              slug="sports-season"
              title="משחקי העונה - כדורגל וכדורסל"
              kind="event"
              events={seasonSportsDisplayEvents}
            />
            <CarouselSection slug="standup" title="סטנדאפ" kind="performer" performers={standupPerformers} />
            <CarouselSection slug="sports" title="כדורגל וספורט" kind="performer" performers={sportsPerformers} />
          </div>
        </section>
      ) : null}

      <HomeHowItWorks />
      <HomeSellBand />
      <HomeClose />

      {datePickGroup ? (
        <div
          className="home-date-modal-overlay"
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget) setDatePickGroup(null);
          }}
        >
          <div
            className="home-date-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="home-date-modal-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 id="home-date-modal-title">{datePickGroup.displayEvent?.name || 'בחרו תאריך'}</h2>
            <p className="home-date-modal-sub">
              {formatEventLocation(datePickGroup.displayEvent) || 'בחרו מועד להמשך לרכישה'}
            </p>
            <ul className="home-date-modal-list">
              {datePickGroup.events.map((ev) => (
                <li key={ev.id}>
                  <button
                    type="button"
                    onClick={() => {
                      navigate(eventHref(ev));
                      setDatePickGroup(null);
                    }}
                  >
                    {formatEventDateHe(ev.date)}
                  </button>
                </li>
              ))}
            </ul>
            <button type="button" className="home-date-modal-close" onClick={() => setDatePickGroup(null)}>
              סגור
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
};

export default Home;
