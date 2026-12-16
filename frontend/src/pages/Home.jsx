import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { DEFAULT_SITE_DESCRIPTION, DEFAULT_SITE_TITLE } from '../utils/siteSeo';
import { PUBLIC_SITE_ORIGIN } from '../utils/publicSite';
import { buildOrganizationJsonLd, buildWebSiteJsonLd } from '../config/geoConfig';
import PageSeo from '../components/PageSeo';
import { artistAPI, eventAPI, siteAPI } from '../services/api';
import { createListFetchAbort } from '../utils/listFetch';
import { prefetchEventDetailsPage, prefetchSellPage } from '../utils/routePrefetch';
import EventsPageSkeleton from '../components/skeletons/EventsPageSkeleton';
import WaitlistSignupModal from '../components/WaitlistSignupModal';
import {
  groupEventsByPerformer,
  eventCategoryKey,
  sortPerformersByDemand,
  applySportEventPlaceholder,
  filterSeasonSportsEvents,
  performerKey,
} from '../utils/homeDiscover';
import HomeRow from '../components/home/HomeRow';
import { eventRowItem, isWithinDays, performerRowItem } from '../components/home/homeRowUtils';
import HomeHero, { scrollToId } from '../components/home/HomeHero';
import HomeLuxStub, { HomeLuxGroupStub } from '../components/home/HomeLuxStub';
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
  collapseByPerformer,
} from '../components/home/homeLuxUtils';
import './Home.css';
import '../components/home/HomeLux.css';

/* eslint-disable react/prop-types */
const EXTRA_CATEGORY_IDS = ['football', 'basketball'];
function validHomeCategory(id) {
  if (!id) return 'all';
  return HOME_CATEGORIES.some((c) => c.id === id) || EXTRA_CATEGORY_IDS.includes(id) ? id : 'all';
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

// Secondary rows may fail without hiding the page; only the main events request decides the error card.
const softFetch = (promise) => Promise.resolve(promise)
    .then((res) => res ?? { data: [] })
    .catch(() => ({ data: [] }));

const Home = () => {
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
  const typedQueryRef = useRef('');
  const scrolledQueryRef = useRef('');
  const [waitlistArtist, setWaitlistArtist] = useState(null);
  const [waitlistQuery, setWaitlistQuery] = useState('');
  const [category, setCategory] = useState(() => validHomeCategory(searchParams.get('category')));
  const qFromUrl = searchParams.get('q') ?? '';
  const catFromUrl = searchParams.get('category');
  useEffect(() => {
    if (catFromUrl) setCategory(validHomeCategory(catFromUrl));
  }, [catFromUrl]);

  useEffect(() => {
    setSearchQuery(qFromUrl);
  }, [qFromUrl]);

  const setSearchQuerySynced = useCallback(
    (value) => {
      setSearchQuery(value);
      const t = value.trim();
      typedQueryRef.current = t;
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
          softFetch(eventAPI.getEvents({ signal, params: { last_minute: '1' } })),
          softFetch(
            eventAPI.getEvents({
              signal,
              params: { high_demand: '1', category: 'football,basketball' },
            }),
          ),
          softFetch(artistAPI.getArtists({ signal })),
          softFetch(artistAPI.getArtists({ signal, params: { recommended: '1' } })),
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

  const popularItems = useMemo(() => {
    const seen = new Set();
    const out = [];
    for (const g of [...recommendedPerformers, ...allPerformers]) {
      if (!g?.key || seen.has(g.key)) continue;
      seen.add(g.key);
      if (!(g.events?.length > 0 || g.imageUrl)) continue;
      out.push(performerRowItem(g));
      if (out.length >= 10) break;
    }
    return out.filter((it) => it.href);
  }, [recommendedPerformers, allPerformers]);

  const lastMinuteItems = useMemo(
    () =>
      lastMinuteDisplayEvents
        .filter((e) => isWithinDays(e?.date, 7) && (Number(e?.tickets_count) || 0) > 0)
        .sort((a, b) => new Date(a.date) - new Date(b.date))
        .slice(0, 12)
        .map((e) => eventRowItem(e, { badgeMode: 'lastMinute' })),
    [lastMinuteDisplayEvents]
  );

  const openCategory = useCallback((e, id) => {
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    setCategory(id);
    scrollToId('tickets');
  }, []);

  const categoryTiles = useMemo(
    () =>
      [
        ['concert', 'הופעות'],
        ['football', 'כדורגל'],
        ['basketball', 'כדורסל'],
        ['standup', 'סטנדאפ'],
        ['theater', 'תיאטרון'],
        ['festival', 'פסטיבלים'],
      ].map(([id, label]) => ({
        key: `cat-${id}`,
        label,
        icon: id,
        href: `/?category=${id}`,
        onClick: (e) => openCategory(e, id),
      })),
    [openCategory]
  );

  const categoryRows = useMemo(() => {
    const byCat = (key) => {
      const seen = new Set();
      return [...inventoryEvents, ...(Array.isArray(seasonSportsDisplayEvents) ? seasonSportsDisplayEvents : [])]
        .filter((e) => {
          if (eventCategoryKey(e) !== key || seen.has(e.id)) return false;
          seen.add(e.id);
          return true;
        })
        .sort((a, b) => new Date(a.date) - new Date(b.date))
        .slice(0, 12)
        .map((e) => eventRowItem(e));
    };
    const perf = (list) => list.slice(0, 12).map(performerRowItem).filter((it) => it.href);
    return [
      { id: 'concert', filter: 'concert', title: 'הופעות', moreLabel: 'לכל ההופעות', items: perf(musicPerformers) },
      { id: 'football', filter: 'football', title: 'כדורגל', moreLabel: 'לכל משחקי הכדורגל', items: byCat('football') },
      { id: 'basketball', filter: 'basketball', title: 'כדורסל', moreLabel: 'לכל משחקי הכדורסל', items: byCat('basketball') },
      { id: 'standup', filter: 'standup', title: 'סטנדאפ', moreLabel: 'לכל הסטנדאפ', items: perf(standupPerformers) },
      { id: 'theater', filter: 'theater', title: 'תיאטרון', moreLabel: 'לכל התיאטרון', items: byCat('theater') },
      { id: 'festival', filter: 'festival', title: 'פסטיבלים', moreLabel: 'לכל הפסטיבלים', items: byCat('festival') },
    ];
  }, [inventoryEvents, seasonSportsDisplayEvents, musicPerformers, standupPerformers]);

  const hasQuery = Boolean(searchQuery.trim());
  const featuredEvent = useMemo(() => pickFeaturedEvent(upcomingEvents), [upcomingEvents]);
  const mostWantedEvents = useMemo(
    () =>
      collapseByPerformer(
        sortByDemand(inventoryEvents).filter((ev) => hasQuery || eventMatchesHomeCategory(ev, category)),
        performerKey,
        // Grouped like the big marketplaces; single last-minute shows live in the "דקה 90" row below.
        { limit: hasQuery ? 24 : 8, lastMinuteDays: -1 }
      ),
    [inventoryEvents, category, hasQuery]
  );
  const searchResultsCount = useMemo(() => {
    if (!hasQuery) return 0;
    const ids = new Set();
    for (const e of [...inventoryEvents, ...seasonSportsDisplayEvents, ...lastMinuteDisplayEvents]) {
      if (e?.id != null) ids.add(String(e.id));
    }
    const artistOnly = allPerformers.filter((g) => !g.events || g.events.length === 0).length;
    return ids.size + artistOnly;
  }, [hasQuery, inventoryEvents, seasonSportsDisplayEvents, lastMinuteDisplayEvents, allPerformers]);

  // An artist named inside the query ("עומר אדם 2027") can still take a waitlist signup.
  const queryArtist = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return null;
    return (
      (artists || []).find((a) => a?.id != null && String(a.name || '').trim() && q.includes(String(a.name).toLowerCase().trim())) ||
      null
    );
  }, [artists, searchQuery]);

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

  // A query that arrives from the URL (navbar search, shared link) jumps to the results; typing here does not.
  useEffect(() => {
    if (!qFromUrl.trim()) {
      scrolledQueryRef.current = '';
      return;
    }
    if (loading || typedQueryRef.current === qFromUrl.trim()) return;
    if (scrolledQueryRef.current === qFromUrl) return;
    scrolledQueryRef.current = qFromUrl;
    scrollToId('tickets');
  }, [qFromUrl, loading]);

  const clearSearchToAll = useCallback(() => {
    typedQueryRef.current = '';
    setSearchQuery('');
    setSearchParams({}, { replace: true });
    setCategory('all');
    scrollToId('tickets');
  }, [setSearchParams]);

  const goToResults = useCallback(() => scrollToId('tickets'), []);
  const pickCategory = useCallback(
    (id) => {
      setCategory(id);
      scrollToId('tickets');
    },
    []
  );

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
        compact={hasQuery}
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
          {hasQuery && !loading && !loadError ? (
            <p className={`hl-results-line${searchResultsCount > 0 ? '' : ' visually-hidden'}`} role="status" aria-live="polite" data-testid="search-results-line">
              {searchResultsCount > 0
                ? `נמצאו ${searchResultsCount} תוצאות עבור "${searchQuery.trim()}"`
                : `לא מצאנו אירועים עבור "${searchQuery.trim()}"`}
            </p>
          ) : null}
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
          ) : hasQuery && searchResultsCount === 0 ? (
            <div className="hl-noresults" data-testid="search-no-results">
              <p className="hl-noresults__title">לא מצאנו אירועים עבור &quot;{searchQuery.trim()}&quot;</p>
              <p className="hl-noresults__text">
                אפשר להשאיר פרטים ונעדכן כשיעלה כרטיס מתאים, או לעבור לכל האירועים.
              </p>
              <div className="hl-noresults__actions">
                {queryArtist ? (
                  <button type="button" className="hl-btn hl-btn--dark" onClick={() => setWaitlistArtist(queryArtist)}>
                    הצטרפו לרשימת המתנה
                  </button>
                ) : (
                  <button
                    type="button"
                    className="hl-btn hl-btn--dark"
                    onClick={() => setWaitlistQuery(searchQuery.trim().slice(0, 120))}
                  >
                    הצטרפו לרשימת המתנה
                  </button>
                )}
                <button type="button" className="hl-btn hl-btn--line" onClick={clearSearchToAll}>
                  לכל האירועים
                </button>
              </div>
            </div>
          ) : !hasAnyContent ? (
            <div className="hl-noresults" data-testid="home-launch-empty" role="status">
              <p className="hl-noresults__title">בקרוב כאן: כרטיסים לאירועים הכי מבוקשים</p>
              <p className="hl-noresults__text">
                התשלום מוחזק אצלנו ומשתחרר למוכר רק אחרי האירוע.
              </p>
              <div className="hl-noresults__actions">
                <button
                  type="button"
                  className="hl-btn hl-btn--dark"
                  onClick={() => setWaitlistQuery('אירועים מבוקשים')}
                >
                  עדכנו אותי כשיש כרטיסים
                </button>
                <Link to="/sell/new" className="hl-btn hl-btn--line" onMouseEnter={prefetchSellPage}>
                  יש לכם כרטיס למכור? פרסמו בחינם
                </Link>
              </div>
            </div>
          ) : mostWantedEvents.length > 0 ? (
            <div className="hl-stubs" role="list">
              {mostWantedEvents.map((it, i) => (
                <div className="hl-stubs__item" role="listitem" key={`mw-${it.key}`}>
                  {it.type === 'group' ? (
                    <HomeLuxGroupStub events={it.events} index={i} />
                  ) : (
                    <HomeLuxStub event={it.event} index={i} />
                  )}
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
          <HomeRow id="popular" title="פופולרי עכשיו" variant="feature" items={popularItems} />
          <HomeRow
            id="last-minute"
            title="דקה 90: כרטיסים לימים הקרובים"
            items={lastMinuteItems}
            moreHref="/last-minute"
            moreLabel="לכל כרטיסי הדקה ה-90"
          />
          <HomeRow id="categories" title="קטגוריות" variant="tiles" items={categoryTiles} />
          {categoryRows.map((r) => (
            <HomeRow
              key={r.id}
              id={r.id}
              title={r.title}
              items={r.items}
              moreHref={`/?category=${r.filter}`}
              moreLabel={r.moreLabel}
              onMoreClick={(e) => openCategory(e, r.filter)}
            />
          ))}
        </section>
      ) : null}

      {waitlistArtist ? (
        <WaitlistSignupModal
          artist={waitlistArtist}
          relatedEvents={upcomingEvents}
          onClose={() => setWaitlistArtist(null)}
        />
      ) : null}
      {waitlistQuery ? (
        <WaitlistSignupModal query={waitlistQuery} onClose={() => setWaitlistQuery('')} />
      ) : null}

      <HomeHowItWorks />
      <HomeSellBand />
      <HomeClose />

    </div>
  );
};

export default Home;
