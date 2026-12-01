import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bell } from "lucide-react";
import { useI18n } from "../../i18n";
import Button from "../../components/ui/Button";
import { getPublications } from "../../api/publications";
import type { PublicationListResponse } from "../../types/publication";

/**
 * Home page for a signed-out visitor (Phương án B — approved 22/11/2026,
 * `Hun12/2211/BAO_CAO_DOI_CHIEU_GUEST_UIUX.md`).
 *
 * Deliberately its own component, not a branch inside `HomePage` — Guest
 * content shares no data or layout with the Lecturer/Reviewer dashboard
 * content `HomePage` still renders, only the surrounding `AppLayout`.
 *
 * All data shown here comes from the same public endpoints a signed-out
 * caller can already reach directly (`GET /publications`) — no new backend
 * API, no mock data. The publication count/list below are fetched once and
 * reused for both the total and the recent list to avoid a duplicate call.
 */
export default function GuestHome() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const searchRef = useRef<HTMLInputElement>(null);
  const [searchError, setSearchError] = useState("");

  type PubState =
    | { status: "loading" }
    | { status: "ok"; data: PublicationListResponse }
    | { status: "error" };
  const [pubState, setPubState] = useState<PubState>({ status: "loading" });
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setPubState({ status: "loading" });
    getPublications({ page: 1, page_size: 6 }, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setPubState({ status: "ok", data });
      })
      .catch(() => {
        if (!controller.signal.aborted) setPubState({ status: "error" });
      });
    return () => controller.abort();
  }, [retryKey]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = searchRef.current?.value.trim();
    if (!trimmed) {
      setSearchError(t.home.searchEmptyError);
      searchRef.current?.focus();
      return;
    }
    setSearchError("");
    // Publications only — the "Tra cứu tác giả" card/page next to this is the
    // dedicated entry point for lecturers/Scopus authors (`/search`).
    navigate(`/publications?q=${encodeURIComponent(trimmed)}`);
  };

  const handleSearchChange = () => {
    if (searchError) setSearchError("");
  };

  return (
    <div className="guest-home-page app-page-container min-w-0 space-y-4 text-sm sm:space-y-5">
      {/* ====================================================================== */}
      {/* HERO — search is the primary action; a brand-subtle band (an existing */}
      {/* token, not a new color) gives it weight without a stock image or a */}
      {/* heavy gradient. */}
      {/* ====================================================================== */}
      <section className="rounded-card border border-slate-200/80 bg-brand-subtle p-5 sm:p-8">
        <div className="mx-auto max-w-4xl text-center">
          <h1 className="break-words text-xl font-bold leading-tight text-slate-800 min-[390px]:text-2xl sm:text-3xl">
            <span className="sm:hidden">
              <span className="block whitespace-nowrap">{t.guestHome.heroTitleMobileFirstLine}</span>
              <span className="block whitespace-nowrap">{t.guestHome.heroTitleMobileSecondLine}</span>
            </span>
            <span className="hidden sm:inline">{t.guestHome.heroTitle}</span>
          </h1>
          <p className="guest-home-subtitle mx-auto mt-2 text-sm leading-6 text-slate-600 sm:text-base">
            {t.guestHome.heroSubtitle}
          </p>

          <form
            onSubmit={handleSearchSubmit}
            onKeyDown={(event) => {
              if (event.key === "Enter" && event.nativeEvent.isComposing) event.preventDefault();
            }}
            className="mx-auto mt-5 min-w-0 max-w-2xl text-left"
            role="search"
            aria-label={t.home.quickSearchTitle}
          >
            <label htmlFor="guest-home-search" className="sr-only">{t.home.quickSearchTitle}</label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="relative min-w-0 flex-1">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-4 text-slate-400">
                  <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                  </svg>
                </div>
                <input
                  ref={searchRef}
                  id="guest-home-search"
                  name="q"
                  type="text"
                  role="searchbox"
                  onChange={handleSearchChange}
                  aria-invalid={Boolean(searchError)}
                  aria-describedby={searchError ? "guest-home-search-error" : undefined}
                  placeholder={t.guestHome.heroSearchPlaceholder}
                  // Hero-only, larger search control (44px) — the shared `h-control`
                  // (36px) token stays untouched for every other form in the app.
                  className="h-11 w-full min-w-0 rounded-control border border-line bg-white pl-11 pr-3 text-sm text-slate-800 shadow-xs placeholder:text-slate-400 focus:border-brand focus:outline-none sm:text-base"
                />
              </div>

              {/* `!h-11` (important) — plain `h-11` loses to the Button component's own
                  `h-control` utility regardless of class order, since Tailwind's generated
                  stylesheet order (not JSX order) decides between two non-important
                  utilities. Without `!`, the button renders at 36px while the input next to
                  it is 44px, visibly shorter/misaligned. */}
              <Button type="submit" variant="primary" size="md" className="!h-11 !text-sm sm:!text-base">
                {t.home.searchBtn}
              </Button>
            </div>

            {searchError && (
              <p id="guest-home-search-error" className="mt-2 text-sm font-medium text-rose-600" role="alert">
                {searchError}
              </p>
            )}
          </form>
        </div>
      </section>

      {/* ====================================================================== */}
      {/* EXPLORE — two purposeful entry points plus a lightweight guide link, */}
      {/* not three equal decorative cards. */}
      {/* ====================================================================== */}
      <section className="space-y-2.5">
        <h2 className="sr-only">{t.guestHome.exploreTitle}</h2>
        <div
          role="note"
          className="guest-welcome-notice flex min-w-0 items-center gap-3 rounded-card border border-slate-200/80 bg-white px-3 py-2.5 shadow-sm sm:px-4"
        >
          <Bell className="h-4 w-4 shrink-0 text-brand" aria-hidden="true" />
          <p className="sr-only">{t.guestHome.welcomeNotice}</p>
          <div className="min-w-0 flex-1 overflow-hidden" aria-hidden="true">
            <p className="guest-welcome-notice__text text-sm font-semibold leading-6 text-slate-600">
              {t.guestHome.welcomeNotice}
            </p>
          </div>
        </div>

        <div className="grid min-w-0 grid-cols-1 gap-4 md:grid-cols-2">
          <Link
            to="/publications"
            className="group flex min-w-0 flex-col justify-between rounded-card border border-slate-200/80 bg-white p-4 sm:p-5"
          >
            <div>
              <div className="flex h-9 w-9 items-center justify-center rounded-card border bg-blue-50 border-blue-100 text-brand">
                <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M12 6v14M3 5c3-1 6-1 9 1 3-2 6-2 9-1v14c-3-1-6-1-9 1-3-2-6-2-9-1V5z" />
                </svg>
              </div>
              <h3 className="mt-3 text-base font-semibold text-slate-800">
                {t.guestHome.publicationsCardTitle}
              </h3>
              <p className="mt-0.5 text-sm leading-6 text-slate-500">{t.guestHome.publicationsCardDesc}</p>
            </div>
            <div className="mt-3 flex items-center gap-1 text-sm font-semibold text-brand">
              <span>{t.common.viewDetails}</span>
              <svg className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5l7 7-7 7" />
              </svg>
            </div>
          </Link>

          <Link
            to="/search"
            className="group flex min-w-0 flex-col justify-between rounded-card border border-slate-200/80 bg-white p-4 sm:p-5"
          >
            <div>
              <div className="flex h-9 w-9 items-center justify-center rounded-card border bg-indigo-50 border-indigo-100 text-indigo-600">
                <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                </svg>
              </div>
              <h3 className="mt-3 text-base font-semibold text-slate-800">
                {t.guestHome.searchCardTitle}
              </h3>
              <p className="mt-0.5 text-sm leading-6 text-slate-500">{t.guestHome.searchCardDesc}</p>
            </div>
            <div className="mt-3 flex items-center gap-1 text-sm font-semibold text-brand">
              <span>{t.common.viewDetails}</span>
              <svg className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5l7 7-7 7" />
              </svg>
            </div>
          </Link>
        </div>

        <Link
          to="/guide"
          className="group flex items-center gap-2 rounded-card border border-slate-200/80 bg-white px-4 py-3 text-sm font-semibold text-slate-700 transition-colors hover:border-slate-300 hover:bg-slate-50/50 hover:text-brand"
        >
          <svg className="h-4 w-4 shrink-0 text-emerald-600" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M8.228 9c.549-1.165 2.03-2 3.772-2 2.21 0 4 1.343 4 3 0 1.4-1.278 2.575-3.006 2.907-.542.104-.994.54-.994 1.093m0 3h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span className="flex-1">{t.guestHome.guideLinkLabel}</span>
          <svg className="h-3.5 w-3.5 shrink-0 transition-transform group-hover:translate-x-0.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5l7 7-7 7" />
          </svg>
        </Link>
      </section>

      {/* ====================================================================== */}
      {/* PUBLICATIONS BY PUBLICATION YEAR — real data from the public list */}
      {/* endpoint, one fetch reused for both the total and the list below; */}
      {/* named for what the ordering actually is (publication year, not */}
      {/* import time — `publication_queries.py` orders by `year DESC`). */}
      {/* ====================================================================== */}
      <section className="overflow-hidden rounded-card border border-slate-200/80 bg-white">
        <div className="flex flex-col gap-3 border-b border-slate-200/80 bg-slate-50/50 px-4 py-3.5 sm:flex-row sm:items-start sm:justify-between sm:px-5">
          <div className="min-w-0 sm:flex-1">
            <h2 className="text-base font-semibold text-slate-800">{t.guestHome.recentSectionTitle}</h2>
            <p className="mt-1 text-sm leading-6 text-slate-500">{t.guestHome.recentSectionSubtitle}</p>
          </div>
          {pubState.status === "ok" && (
            <dl className="flex items-center justify-between gap-3 border-t border-slate-200/80 pt-3 sm:shrink-0 sm:flex-col-reverse sm:items-end sm:gap-1 sm:border-0 sm:pt-0">
              <dt className="text-xs font-medium text-slate-500">{t.guestHome.totalPublicationsLabel}</dt>
              <dd className="text-2xl font-bold leading-none tabular-nums text-slate-800 sm:text-[28px]">{pubState.data.total}</dd>
            </dl>
          )}
        </div>

        <div className="min-w-0 p-4 sm:p-5">
          {pubState.status === "loading" ? (
            <div role="status" className="my-4 flex min-h-32 items-center justify-center gap-2 text-sm font-medium text-slate-500">
              <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-brand" />
              {t.common.loading}
            </div>
          ) : pubState.status === "error" ? (
            <div className="my-4 flex min-h-32 flex-col items-center justify-center gap-3 text-center text-sm text-slate-500" role="alert">
              <p>{t.guestHome.publicationsError}</p>
              <Button variant="secondary" size="sm" onClick={() => setRetryKey((key) => key + 1)}>
                {t.home.retry}
              </Button>
            </div>
          ) : pubState.data.items.length === 0 ? (
            <div className="my-4 flex min-h-32 items-center justify-center text-center text-sm leading-6 text-slate-500">
              {t.guestHome.publicationsEmpty}
            </div>
          ) : (
            <div className="space-y-3">
              <ul className="divide-y divide-slate-100 overflow-hidden rounded-control border border-slate-200/80">
                {pubState.data.items.map((pub) => (
                  <li key={pub.publication_id}>
                    <Link
                      to={`/publications/${encodeURIComponent(pub.eid)}`}
                      state={{ from: "/" }}
                      className="block min-w-0 px-3 py-3 hover:bg-slate-50"
                    >
                      <p className="line-clamp-2 break-words text-sm font-semibold leading-6 text-slate-800" title={pub.title}>
                        {pub.title}
                      </p>
                      <p className="mt-1 break-words text-sm leading-5 text-slate-500">
                        {[pub.year, pub.source_title].filter((value) => value != null && value !== "").join(" - ") || "-"}
                      </p>
                    </Link>
                  </li>
                ))}
              </ul>
              <Link to="/publications" className="inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline">
                {t.guestHome.viewAllPublications}
                <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5l7 7-7 7" />
                </svg>
              </Link>
            </div>
          )}
        </div>
      </section>

      <footer className="!mt-3 border-t border-slate-200 py-2.5 text-center text-xs leading-5 text-slate-500">
        {t.guestHome.copyright.replace("{year}", String(new Date().getFullYear()))}
      </footer>
    </div>
  );
}
