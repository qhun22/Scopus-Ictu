import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import { getApiErrorMessage } from "../../api/errors";
import { getSearch } from "../../api/search";
import { SearchResponse } from "../../types/search";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n";
import Button from "../../components/ui/Button";
import LoadingState from "../../components/ui/LoadingState";

const MIN_QUERY_LENGTH = 2;
const GROUP_LIMIT = 5;

export default function SearchPage() {
  const { t, locale } = useI18n();
  const toast = useToast();
  // Giảng viên công khai hiển thị cho tất cả người dùng (kể cả khách)
  const showLecturers = true;
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();

  const urlQuery = searchParams.get("q") ?? "";

  const [inputValue, setInputValue] = useState(urlQuery);
  const [activeQuery, setActiveQuery] = useState("");
  const [results, setResults] = useState<SearchResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [validationError, setValidationError] = useState("");

  // Only the latest request may write state. An AbortController cancels the
  // in-flight fetch, and the request id guards against a stale response that
  // resolves after a newer one has already been applied.
  const abortRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);

  const runSearch = useCallback(async (rawQuery: string) => {
    const trimmed = rawQuery.trim();
    if (trimmed.length < MIN_QUERY_LENGTH) {
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const requestId = requestIdRef.current + 1;
    requestIdRef.current = requestId;

    setActiveQuery(trimmed);
    setIsLoading(true);
    setErrorMessage("");

    try {
      const response = await getSearch(
        { q: trimmed, limit: GROUP_LIMIT },
        { signal: controller.signal },
      );
      if (requestId !== requestIdRef.current) return;
      setResults(response);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (requestId !== requestIdRef.current) return;
      setResults(null);
      const message = getApiErrorMessage(error, t.search.errorTitle);
      setErrorMessage(message);
      toast.error(t.search.errorTitle, message, 0);
    } finally {
      if (requestId === requestIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [t.search.errorTitle, toast]);

  // Auto-search on entry when the URL already carries a usable term.
  // If the trimmed term is non-empty but too short, populate the input and
  // show the inline validation error without issuing any API request.
  useEffect(() => {
    const trimmed = urlQuery.trim();
    setInputValue((current) => (current === trimmed ? current : trimmed));
  }, [urlQuery]);

  useEffect(() => {
    const trimmed = inputValue.trim();

    if (trimmed.length === 0) {
      abortRef.current?.abort();
      requestIdRef.current += 1;
      setActiveQuery("");
      setResults(null);
      setIsLoading(false);
      setErrorMessage("");
      setValidationError("");
      if (searchParams.has("q")) setSearchParams((prev) => { const next = new URLSearchParams(prev); next.delete("q"); return next; }, { replace: true, state: location.state });
      return;
    }

    if (trimmed.length < MIN_QUERY_LENGTH) {
      abortRef.current?.abort();
      requestIdRef.current += 1;
      setActiveQuery("");
      setResults(null);
      setIsLoading(false);
      setErrorMessage("");
      setValidationError(t.search.tooShort);
      if (searchParams.has("q")) setSearchParams((prev) => { const next = new URLSearchParams(prev); next.delete("q"); return next; }, { replace: true, state: location.state });
      return;
    }

    setValidationError("");
    const timer = window.setTimeout(() => {
      if (urlQuery !== trimmed) setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set("q", trimmed); return next; }, { replace: true, state: location.state });
      void runSearch(trimmed);
    }, 350);

    return () => window.clearTimeout(timer);
  }, [inputValue, runSearch, setSearchParams, urlQuery, location.state, t.search.tooShort]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = inputValue.trim();
    if (trimmed.length < MIN_QUERY_LENGTH) {
      setValidationError(t.search.tooShort);
      return;
    }

    setValidationError("");
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set("q", trimmed); return next; }, { replace: true, state: location.state });
    void runSearch(trimmed);
  };

  const handleReset = () => {
    abortRef.current?.abort();
    requestIdRef.current += 1;
    setInputValue("");
    setActiveQuery("");
    setResults(null);
    setIsLoading(false);
    setErrorMessage("");
    setValidationError("");
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.delete("q"); return next; }, { replace: true, state: location.state });
  };

  const handleChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    setInputValue(event.target.value);
    if (validationError) setValidationError("");
  };

  const hasAnyResult =
    results !== null &&
    (results.lecturers.length > 0 ||
      results.scopus_authors.length > 0);

  return (
    <div className="app-page-container space-y-4 sm:space-y-5">
      <header>
        <h1 className="text-xl font-bold text-slate-800 sm:text-2xl">{t.search.title}</h1>
        <p className="mt-1 text-sm text-slate-500">{t.search.subtitle}</p>
      </header>

      <section className="rounded-[5px] border border-slate-200/80 bg-white p-4 shadow-xs sm:p-5">
        <form onSubmit={handleSubmit}>
          <div className="flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-400">
                <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                </svg>
              </div>
              <input
                type="text"
                value={inputValue}
                onChange={handleChange}
                placeholder={t.search.placeholder}
                className="h-control w-full rounded-[5px] border border-slate-200 bg-slate-50/50 pl-9 pr-3 text-sm text-slate-800 placeholder:text-slate-400 transition-all focus:border-[#3A5FC3] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20"
              />
            </div>
            <Button
              type="button"
              variant="secondary"
              onClick={handleReset}
              disabled={!inputValue && !activeQuery && !results && !errorMessage}
              className="!text-sm"
            >
              <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
              <span className="truncate">{t.search.button}</span>
            </Button>
          </div>
          {validationError && (
            <p className="mt-1 text-sm font-medium text-rose-500">{validationError}</p>
          )}
        </form>
      </section>

      {isLoading && (
        <div className="rounded-[5px] border border-slate-200/80 bg-white p-6">
          <LoadingState label={t.search.loading} />
        </div>
      )}

      {!isLoading && !errorMessage && !activeQuery && (
        <div className="rounded-[5px] border border-slate-200/80 bg-white p-8 text-center">
          <h2 className="text-sm font-bold text-slate-700">{t.search.promptTitle}</h2>
        </div>
      )}

      {!isLoading && !errorMessage && activeQuery && results && !hasAnyResult && (
        <div className="rounded-[5px] border border-slate-200/80 bg-white p-8 text-center">
          <h2 className="text-sm font-bold text-slate-700">{t.search.emptyTitle}</h2>
        </div>
      )}

      {!isLoading && !errorMessage && results && hasAnyResult && (
        <div className="space-y-4">
          {showLecturers && (
            <ResultSection title={t.search.lecturersTitle} empty={t.search.noLecturers} count={results.lecturers.length}>
              <ul className="divide-y divide-slate-300">
                  {results.lecturers.map((item, idx) => (
                    <li key={`${item.full_name}|${item.staff_code ?? ""}|${item.orcid ?? ""}|${item.department ?? ""}|${item.faculty ?? ""}|${idx}`} className="py-2.5">
                      <dl className="space-y-1 text-sm">
                        <div className="flex items-baseline gap-1.5">
                          <dt className="font-medium text-slate-400">{t.search.lecturerName}:</dt>
                          <dd className="font-semibold text-slate-800">{item.full_name}</dd>
                        </div>
                        <div className="flex items-baseline gap-1.5">
                          <dt className="font-medium text-slate-400">{t.search.orcid}:</dt>
                          <dd className="text-slate-600">{item.orcid || "-"}</dd>
                        </div>
                        <div className="flex items-baseline gap-1.5">
                          <dt className="font-medium text-slate-400">{t.search.lecturerId}:</dt>
                          <dd className="flex flex-wrap gap-1">
                            {item.scopus_ids && item.scopus_ids.length > 0 ? item.scopus_ids.map((sid) => (
                              <Link
                                key={sid}
                                to={`/publications?scopus_id=${encodeURIComponent(sid)}`}
                                className="rounded bg-blue-50 px-1.5 py-0.5 text-xs font-semibold text-[#3A5FC3] hover:bg-blue-100 hover:underline"
                                title={locale === "vi" ? "Xem công bố của Scopus ID này" : "View publications"}
                              >
                                {sid}
                              </Link>
                            )) : "-"}
                          </dd>
                        </div>
                      </dl>
                    </li>
                  ))}
              </ul>
            </ResultSection>
          )}


          <div>
            <ResultSection title={t.search.scopusAuthorsTitle} empty={t.search.noScopusAuthors} count={results.scopus_authors.length}>
              <ul className="divide-y divide-slate-300">
                  {results.scopus_authors.map((item) => (
                    <li key={item.scopus_id} className="py-2.5">
                      <dl className="space-y-1 text-sm">
                        <div className="flex items-baseline gap-1.5">
                          <dt className="font-medium text-slate-400">{t.search.scopusAuthorName}:</dt>
                          <dd>
                            <Link
                              to={`/publications?scopus_id=${encodeURIComponent(item.scopus_id)}`}
                              className="font-semibold text-[#3A5FC3] hover:underline"
                              data-testid="author-publications-link"
                            >
                              {item.preferred_name}
                            </Link>
                          </dd>
                        </div>
                        <div className="flex items-baseline gap-1.5">
                          <dt className="font-medium text-slate-400">{t.search.scopusAuthorId}:</dt>
                          <dd>
                            <Link
                              to={`/publications?scopus_id=${encodeURIComponent(item.scopus_id)}`}
                              className="font-semibold text-[#3A5FC3] hover:underline"
                              title={locale === "vi" ? "Xem công bố của tác giả này" : "View this author's publications"}
                            >
                              {item.scopus_id}
                            </Link>
                          </dd>
                        </div>
                      </dl>
                    </li>
                  ))}
              </ul>
            </ResultSection>
          </div>
        </div>
      )}
    </div>
  );
}

function ResultSection({
  title,
  empty,
  count,
  children,
}: {
  title: string;
  empty: string;
  count: number;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-[5px] border border-slate-200/80 bg-white p-4 shadow-xs sm:p-5">
      <div className="mb-1 flex items-center justify-between">
        <h2 className="text-base font-semibold text-slate-800">{title}</h2>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-600">
          {count}
        </span>
      </div>
      {count === 0 ? (
        <p className="py-2 text-sm text-slate-400">{empty}</p>
      ) : (
        children
      )}
    </section>
  );
}
