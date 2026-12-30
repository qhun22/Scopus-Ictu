import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigationType, useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { getApiErrorMessage } from "../../api/errors";
import {
  exportPublicationsCsv,
  exportPublicationsJson,
  getPublicationFilterOptions,
  getPublications,
  PublicationFilterOptions,
} from "../../api/publications";
import { useAuth } from "../../contexts/AuthContext";
import { PublicationListItem } from "../../types/publication";
import { useI18n } from "../../i18n";
import { saveBlob } from "../../utils/saveBlob";
import Button from "../../components/ui/Button";
import PublicationDetailModal from "./PublicationDetailModal";
import PublicationPortalStats, { PublicationPortalStatsSkeleton } from "./PublicationPortalStats";
import CitationEntry from "./citation";
import InfoTip from "./InfoTip";
import { formatTimestamp } from "../../utils/dateTime";
import type { ExplorationStatistics } from "../../types/publication";
import { getAppScrollTop, scrollAppTo } from "../../utils/appScroll";
import { getSearch } from "../../api/search";
import LoadingState from "../../components/ui/LoadingState";

const DEFAULT_PAGE_SIZE = 20;
const FILTER_DELAY_MS = 350;
const LIST_STATE_KEY = "pub-list-state";
const VIEW_MODE_KEY = "pub-view-mode";

type ViewMode = "table" | "citation";

function readViewMode(): ViewMode {
  try {
    return localStorage.getItem(VIEW_MODE_KEY) === "table" ? "table" : "citation";
  } catch {
    return "citation";
  }
}

const NULL_YEAR: Record<"vi" | "en", string> = { vi: "Chưa rõ", en: "Unknown" };
const NULL_STRING: Record<"vi" | "en", string> = { vi: "Chưa cập nhật", en: "Not available" };

interface AppliedFilters {
  year: number | undefined;
  document_type: string | undefined;
  publication_stage: string | undefined;
  open_access_status: string | undefined;
  missing_doi: boolean;
}

interface SavedListState {
  url: string;
  scrollTop: number;
  q: string;
  yearInput: string;
  authorInput?: string;
  appliedFilters: AppliedFilters;
  page: number;
  pageSize: number;
}

function readSavedListState(): SavedListState | null {
  try {
    const raw = sessionStorage.getItem(LIST_STATE_KEY);
    const saved = raw ? JSON.parse(raw) as SavedListState : null;
    return saved?.url === window.location.pathname + window.location.search ? saved : null;
  } catch {
    return null;
  }
}

export default function PublicationsPage() {
  const navigationType = useNavigationType();
  // Coming back from a publication: resume the list exactly as it was left.
  const [saved] = useState(() => (navigationType === "POP" ? readSavedListState() : null));
  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedEid, setSelectedEid] = useState<string | null>(null);
  const rawScopusId = searchParams.get("scopus_id") ?? "";
  const scopusIdFilter = /^\d{1,32}$/.test(rawScopusId) ? rawScopusId : undefined;
  const { locale, t } = useI18n();
  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === "ADMIN";

  // ── Data state ────────────────────────────────────────────────────────────
  const [items, setItems] = useState<PublicationListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [exploration, setExploration] = useState<ExplorationStatistics | null>(null);
  // Name of the author behind ?scopus_id=, looked up by that ID (never taken from the URL, so a
  // crafted link cannot show a wrong name). Null while unknown: the chip then shows the ID only.
  const [filterAuthorName, setFilterAuthorName] = useState<string | null>(null);
  useEffect(() => {
    setFilterAuthorName(null);
    if (!scopusIdFilter) return;
    const controller = new AbortController();
    getSearch({ q: scopusIdFilter, limit: 5 }, { signal: controller.signal })
      .then((res) => {
        const author = res.scopus_authors.find((a) => a.scopus_id === scopusIdFilter);
        const lecturer = res.lecturers.find((l) => (l.scopus_ids ?? []).includes(scopusIdFilter));
        setFilterAuthorName(author?.preferred_name ?? lecturer?.full_name ?? null);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [scopusIdFilter]);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);

  // ── Search state (publication fields only; author lookup uses /search) ───
  // A `?q=` on arrival (e.g. from the Guest home search, which only searches
  // publications) seeds the box once, exactly as if typed by hand — read
  // only at mount, same precedent as `scopus_id` above.
  const initialQ = saved?.q ?? searchParams.get("q") ?? "";
  const [q, setQ] = useState(initialQ);
  const [qDebounced, setQDebounced] = useState(initialQ);
  const qForApi = qDebounced || undefined;
  const linkedQ = searchParams.get("q") ?? "";
  const previousLinkedQ = useRef(linkedQ);
  useEffect(() => {
    if (previousLinkedQ.current === linkedQ) return;
    previousLinkedQ.current = linkedQ;
    setQ(linkedQ);
    setQDebounced(linkedQ);
    setPage(1);
  }, [linkedQ]);
  const effectiveScopusId = scopusIdFilter;

  // ── Year: free-text, debounced live filter (same pattern as the search box) ──
  const [yearInput, setYearInput] = useState(saved?.yearInput ?? "");

  // ── Author: Scopus preferred-name substring (existing `author_name` API filter) ──
  const initialAuthor = saved?.authorInput ?? "";
  const [authorInput, setAuthorInput] = useState(initialAuthor);
  const [authorDebounced, setAuthorDebounced] = useState(initialAuthor);
  const authorForApi = authorDebounced.trim() || undefined;

  // ── Table or citation list; a per-viewer preference only ──
  const [viewMode, setViewModeState] = useState<ViewMode>(readViewMode);
  const setViewMode = (mode: ViewMode) => {
    setViewModeState(mode);
    try { localStorage.setItem(VIEW_MODE_KEY, mode); } catch {}
  };

  // ── Applied filter state (each control writes here directly — filtering is
  //     live, no separate "Apply" step) ──────────────────────────────────

  const [appliedFilters, setAppliedFilters] = useState<AppliedFilters>(saved?.appliedFilters ?? {
    year: undefined,
    document_type: undefined,
    publication_stage: undefined,
    open_access_status: undefined,
    missing_doi: false,
  });
  const appliedYearRef = useRef(appliedFilters.year);
  appliedYearRef.current = appliedFilters.year;

  // ── Pagination state ─────────────────────────────────────────────────────
  const [page, setPage] = useState(saved?.page ?? 1);
  const [pageSize, setPageSize] = useState(saved?.pageSize ?? DEFAULT_PAGE_SIZE);
  const [displayedPagination, setDisplayedPagination] = useState<{ page: number; pageSize: number } | null>(null);
  const previousPaginationRef = useRef<typeof displayedPagination>(null);

  // Scroll the app's content container only after the new page is rendered.
  // The initial load is excluded so returning from a detail keeps its saved position.
  useLayoutEffect(() => {
    if (!displayedPagination) return;
    const previous = previousPaginationRef.current;
    previousPaginationRef.current = displayedPagination;
    if (previous && (previous.page !== displayedPagination.page || previous.pageSize !== displayedPagination.pageSize)) {
      scrollAppTo(0);
    }
  }, [displayedPagination]);

  // ── Error state ──────────────────────────────────────────────────────────
  const [error, setError] = useState<string | null>(null);

  // ── Filter options (distinct values, counted within the OTHER filters
  //     currently applied — re-fetched alongside the list so counts stay
  //     truthful instead of always showing the dataset-wide totals) ───────
  const [filterOptions, setFilterOptions] = useState<PublicationFilterOptions | null>(null);
  // Dropdowns wait (visibly) for their real options instead of opening empty.
  const optionsLoading = filterOptions === null;

  useEffect(() => {
    let cancelled = false;
    getPublicationFilterOptions({
      q: qForApi,
      scopus_id: effectiveScopusId,
      author_name: authorForApi,
      ...appliedFilters,
    })
      .then((opts) => {
        if (!cancelled) setFilterOptions(opts);
      })
      .catch(() => {
        // Non-critical: dropdowns just keep their last-known counts if this fails.
      });
    return () => {
      cancelled = true;
    };
  }, [qForApi, effectiveScopusId, authorForApi, appliedFilters]);

  // ── Export state (ADMIN only) ─────────────────────────────────────────────
  const [exportingFormat, setExportingFormat] = useState<"csv" | "json" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  // ── Stale-request defenses: AbortController + monotonic generation ─────
  const abortRef = useRef<AbortController | null>(null);
  const genRef = useRef(0);

  // ── Return to the list: save it before opening a publication, put the
  //     scroll back once the first data load has rendered the rows. ───────
  const scrollRestoredRef = useRef(false);
  const saveListState = () => {
    const state: SavedListState = {
      url: window.location.pathname + window.location.search,
      scrollTop: getAppScrollTop(),
      q,
      yearInput,
      authorInput,
      appliedFilters,
      page,
      pageSize,
    };
    try { sessionStorage.setItem(LIST_STATE_KEY, JSON.stringify(state)); } catch {}
  };

  const fetchPublications = useCallback(
    async (currentPage: number, currentPageSize: number, currentGen: number) => {
      // Explicitly establish the complete loading state for THIS request
      // BEFORE awaiting. This prevents a stale earlier request from leaving
      // the UI in an indeterminate loading state.
      const isFirstPage = currentPage === 1;
      if (isFirstPage) {
        setLoading(true);
        setLoadingMore(false);
      } else {
        setLoading(false);
        setLoadingMore(true);
      }
      setError(null);

      // Abort any previous in-flight request and create a new controller
      // for THIS request.
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const data = await getPublications(
          {
            page: currentPage,
            page_size: currentPageSize,
            q: qForApi,
            scopus_id: effectiveScopusId,
            author_name: authorForApi,
            ...appliedFilters,
          },
          { signal: controller.signal },
        );

        // Generation guard: only commit if THIS request is still current.
        if (currentGen !== genRef.current) return;

        setItems(data.items);
        setTotal(data.total);
        setExploration(data.exploration_statistics ?? null);
        setDisplayedPagination({ page: currentPage, pageSize: currentPageSize });
      } catch (err) {
        // AbortError is silent — neither error nor state is updated.
        if ((err as Error).name === "AbortError") return;
        // Generation guard also blocks state updates for stale non-aborted
        // requests (defensive even though we already aborted the previous).
        if (currentGen !== genRef.current) return;

        setError(
          err instanceof ApiError
            ? getApiErrorMessage(err)
            : "Không thể tải danh sách công bố. Vui lòng thử lại.",
        );
      } finally {
        // Only the CURRENT request clears its own loading flag. A stale
        // request's finally is a no-op, so loading can never stick.
        if (currentGen !== genRef.current) return;
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [qForApi, effectiveScopusId, authorForApi, appliedFilters],
  );

  // Restore scroll once, after the first data load on mount (a page other than
  // the first reports loadingMore, not loading, while its rows are on the way).
  useEffect(() => {
    if (loading || loadingMore || scrollRestoredRef.current) return;
    scrollRestoredRef.current = true;
    // Retain a valid snapshot for repeated browser Forward/Back between list and detail.
    if (!saved) {
      try { sessionStorage.removeItem(LIST_STATE_KEY); } catch {}
    }
    if (saved && saved.scrollTop > 0) {
      scrollAppTo(saved.scrollTop);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, loadingMore]);

  // ── Single trigger: appliedFilters + page + pageSize + qDebounced ────────
  useEffect(() => {
    genRef.current += 1;
    const currentGen = genRef.current;
    fetchPublications(page, pageSize, currentGen);
    // Cleanup: on unmount or before the next effect run, abort in-flight.
    return () => {
      abortRef.current?.abort();
    };
    // fetchPublications is stable wrt appliedFilters/qDebounced (captured in
    // closure); we list page + pageSize + appliedFilters + qDebounced to drive
    // the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, pageSize, appliedFilters, qDebounced, authorDebounced, scopusIdFilter]);

  // ── Debounce the author box the same way as the search box ──────────────
  useEffect(() => {
    if (authorInput === authorDebounced) return;
    const timer = window.setTimeout(() => {
      setAuthorDebounced(authorInput);
      setPage(1);
    }, FILTER_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [authorInput, authorDebounced]);

  // ── Debounce free-text search + reset to page 1 when it changes ─────────
  useEffect(() => {
    if (q === qDebounced) return;
    const timer = window.setTimeout(() => {
      setQDebounced(q);
      setPage(1);
    }, FILTER_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [q, qDebounced]);

  // ── Debounce the year box — only filters once it's a complete 4-digit
  //     year (or empty); a partial typed year like "20" filters nothing yet.
  useEffect(() => {
    const trimmed = yearInput.trim();
    const timer = window.setTimeout(() => {
      const parsed = /^\d{4}$/.test(trimmed) ? Number(trimmed) : undefined;
      if (parsed === appliedYearRef.current) return; // nothing changed: keep the current page
      setAppliedFilters((prev) => ({ ...prev, year: parsed }));
      setPage(1);
    }, FILTER_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [yearInput]);

  // ── Filter actions: each control sets appliedFilters directly (live) ────
  const setFilter = <K extends keyof AppliedFilters>(key: K, value: AppliedFilters[K]) => {
    setAppliedFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  };

  const handleClear = () => {
    if (scopusIdFilter) setSearchParams({}, { replace: true });
    setQ("");
    setQDebounced("");
    setYearInput("");
    setAuthorInput("");
    setAuthorDebounced("");
    setAppliedFilters({
      year: undefined,
      document_type: undefined,
      publication_stage: undefined,
      open_access_status: undefined,
      missing_doi: false,
    });
    setPage(1);
  };

  // A chart bar / year chip applies the same year filter as typing it in the year box.
  const handleSelectYear = (year: number | undefined) => {
    setYearInput(year === undefined ? "" : String(year));
    setFilter("year", year);
  };

  const handlePageSizeChange = (newSize: number) => {
    setPageSize(newSize);
    setPage(1);
  };

  // ── Derived ───────────────────────────────────────────────────────────
  const hasAnyInput =
    !!scopusIdFilter ||
    !!q ||
    !!qDebounced ||
    !!yearInput ||
    !!authorInput ||
    !!authorDebounced ||
    !!appliedFilters.year ||
    !!appliedFilters.document_type ||
    !!appliedFilters.publication_stage ||
    !!appliedFilters.open_access_status ||
    appliedFilters.missing_doi;

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const isFiltering = loading || loadingMore;

  // ── Display helpers ────────────────────────────────────────────────────
  const fmtYear = (y: number | null) =>
    y === null ? NULL_YEAR[locale] : String(y);

  const fmtField = (v: string | null) =>
    v && v.trim() ? v.trim() : NULL_STRING[locale];

  const pc = t.publicationPortal;
  // Scopus vocabulary values (Document Type, Publication Stage) shown in the current locale;
  // filters still send the raw value, unknown values fall back to the raw text.
  const labelOf = (labels: Record<string, string>, v: string | null) => {
    const raw = v?.trim();
    return raw ? labels[raw.toLowerCase()] ?? raw : NULL_STRING[locale];
  };
  const fmtDocType = (v: string | null) => labelOf(pc.docTypeLabels, v);
  const nfmt = (n: number) => n.toLocaleString(locale === "vi" ? "vi-VN" : "en-US");
  const fill = (template: string, values: Record<string, string>) =>
    template.replace(/\{(\w+)\}/g, (_, key: string) => values[key] ?? "");
  const fmtStage = (v: string | null) => labelOf(pc.stageLabels, v);
  const exportScopeLimited = !!authorDebounced.trim() || !!scopusIdFilter || appliedFilters.missing_doi;

  // ── Labels ────────────────────────────────────────────────────────────
  const colStt = "STT";
  const colTitle = locale === "vi" ? "Công bố" : "Publication";
  const colEid = "EID";
  const colYear = locale === "vi" ? "Năm" : "Year";
  const colSource = locale === "vi" ? "Nguồn xuất bản" : "Source title";
  const colDocType = locale === "vi" ? "Loại tài liệu" : "Document Type";
  const colStage = locale === "vi" ? "Giai đoạn" : "Stage";
  const colOa = locale === "vi" ? "Truy cập mở" : "Open Access";
  const colAction = locale === "vi" ? "Thao tác" : "Actions";
  const pageLabel = locale === "vi" ? "Trang" : "Page";
  const prevLabel = locale === "vi" ? "Trang trước" : "Previous";
  const nextLabel = locale === "vi" ? "Trang sau" : "Next";
  const showLabel = locale === "vi" ? "Hiển thị:" : "Show:";
  const loadingLabel = locale === "vi" ? "Đang tải dữ liệu..." : "Loading...";
  const noDataLabel = locale === "vi" ? "Không tìm thấy công bố nào." : "No publications found.";
  const resetLabel = locale === "vi" ? "Đặt lại" : "Reset";
  const viewDetailLabel = locale === "vi" ? "Chi tiết" : "Details";
  const subtitleText = locale === "vi"
    ? "Danh mục công bố khoa học đã được chuẩn hóa."
    : "Catalog of canonically normalized scientific publications.";

  const exportingLabel = locale === "vi" ? "Đang xuất..." : "Exporting...";
  const exportLabels: Record<"csv" | "json", string> = {
    csv: locale === "vi" ? "Xuất CSV" : "Export CSV",
    json: locale === "vi" ? "Xuất JSON" : "Export JSON",
  };
  const exportHints: Record<"csv" | "json", string> = {
    csv: locale === "vi"
      ? "Mỗi dòng là một tác giả, kèm đơn vị, mức tin cậy và nguồn. Mở được bằng Excel."
      : "One row per author, with affiliation, confidence and source. Opens in Excel.",
    json: locale === "vi"
      ? "Dữ liệu đầy đủ theo bài, kèm đơn vị từng tác giả."
      : "Full data per publication, with each author's affiliations.",
  };

  const handleExport = async (format: "csv" | "json") => {
    if (!isAdmin || exportingFormat) return;
    setExportingFormat(format);
    setExportError(null);
    try {
      const filters = {
        q: qDebounced || undefined,
        year: appliedFilters.year,
        document_type: appliedFilters.document_type,
        publication_stage: appliedFilters.publication_stage,
        open_access_status: appliedFilters.open_access_status,
      };
      const { blob, filename } =
        format === "csv" ? await exportPublicationsCsv(filters) : await exportPublicationsJson(filters);
      saveBlob(blob, filename);
    } catch (err) {
      setExportError(
        err instanceof ApiError
          ? (err.detail ?? "Không thể xuất dữ liệu công bố.")
          : "Không thể xuất dữ liệu công bố.",
      );
    } finally {
      setExportingFormat(null);
    }
  };

  return (
    <div className="publications-page app-page-container min-w-0 space-y-4 pb-24 xl:pb-0">
      {/* ── Page Header ──────────────────────────────────────────────────── */}
      <div className="flex flex-col items-stretch justify-between gap-3 xl:flex-row xl:items-start">
        <div className="min-w-0">
          <h1 className="text-lg font-bold text-slate-800 sm:text-2xl">
            {t.publicationMobile.title}
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">{subtitleText}</p>
        </div>
        <div className="flex flex-col items-start gap-1.5 xl:items-end">
        {!exploration && loading && !error && (
          <span className="h-4 w-44 animate-pulse rounded bg-slate-200/80" aria-hidden="true" />
        )}
        {exploration?.data_updated_at && (
          <p className="text-xs text-slate-500" title={pc.updatedHint} data-testid="overview-updated">
            {pc.updatedShort}: <span className="font-semibold text-slate-700">{formatTimestamp(exploration.data_updated_at)}</span>
          </p>
        )}
        {isAdmin && (
          <div className="flex flex-col items-end gap-1">
            <div className="flex flex-wrap items-center justify-end gap-2">
              {(["csv", "json"] as const).map((format) => (
                <Button
                  key={format}
                  variant="secondary"
                  title={exportHints[format]}
                  onClick={() => { void handleExport(format); }}
                  disabled={exportingFormat !== null}
                  data-testid={`export-${format}`}
                  icon={
                <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
                </svg>
              }
                >
                  {exportingFormat === format ? exportingLabel : exportLabels[format]}
                </Button>
              ))}
            </div>
            {exportScopeLimited && (
              <p className="max-w-xs text-right text-xs text-amber-700" data-testid="export-scope-note">{pc.exportScopeNote}</p>
            )}
            {exportError && (
              <p className="text-sm font-medium text-rose-500">{exportError}</p>
            )}
          </div>
        )}
        </div>
      </div>

      {/* Overview of the filtered set; kept on screen (dimmed) while a new filter loads. */}
      {!exploration && loading && !error && <PublicationPortalStatsSkeleton label={loadingLabel} />}
      {exploration && !error && (
        <div className={`min-w-0 transition-opacity ${isFiltering ? "opacity-60" : ""}`} aria-busy={isFiltering}>
          <PublicationPortalStats
            value={exploration}
            selectedYear={appliedFilters.year}
            onSelectYear={handleSelectYear}
            yearFacet={filterOptions?.year_counts ? { counts: filterOptions.year_counts, unknown: filterOptions.unknown_year_count ?? 0 } : null}
          />
        </div>
      )}
      {scopusIdFilter && (
        <div
          className="rounded-[5px] border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700"
          data-testid="scopus-id-chip"
        >
          <span>
            {filterAuthorName ? (
              <>
                {locale === "vi" ? "Đang xem công bố của tác giả " : "Showing publications by "}
                <b>{filterAuthorName}</b>
                {` (Scopus ID ${scopusIdFilter})`}
              </>
            ) : (
              <>
                {locale === "vi" ? "Đang xem công bố của tác giả có Scopus ID " : "Showing publications by Scopus Author ID "}
                <b>{scopusIdFilter}</b>
              </>
            )}
            {!loading && (locale === "vi" ? ` - ${total} công bố` : ` - ${total} publications`)}
          </span>
        </div>
      )}

      {/* ── Filter Bar: row 1 = search + reset, row 2 = filters (apply live) ── */}
      <div className="pub-filters space-y-2 rounded-[5px] border border-slate-200 bg-white p-3" role="search" aria-label={pc.filtersRegion}>
        {/* Row 1: search + reset */}
        <div className="flex min-w-0 items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-400">
              <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </div>
            <input
              type="text"
              aria-label={locale === "vi" ? "Tìm kiếm công bố" : "Search publications"}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={t.publicationMobile.searchPlaceholder}
              title={t.publicationExploration.keywordHint}
              className="h-control w-full rounded-[5px] border border-slate-200 bg-slate-50/50 pl-9 pr-9 text-sm text-slate-800 placeholder:text-slate-400 focus:border-[#3A5FC3] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20"
            />
            <div className="absolute inset-y-0 right-0 flex items-center pr-2.5">
              <InfoTip label={pc.moreInfo} align="right" text={t.publicationExploration.keywordHint} />
            </div>
          </div>

          <Button
            variant="secondary"
            onClick={handleClear}
            aria-label={resetLabel}
            title={resetLabel}
            className="!h-10 !w-10 !min-w-0 !p-0 !text-[13px] sm:!h-9 sm:!w-auto sm:!px-4"
            disabled={!hasAnyInput}
          >
            <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
            <span className="hidden sm:inline">{resetLabel}</span>
          </Button>
        </div>

        {/* Row 2: filters — equal-width columns, apply live on change */}
        <div className={`grid min-w-0 grid-cols-2 gap-2 lg:grid-cols-3 ${isAdmin ? "xl:!grid-cols-6" : "xl:!grid-cols-5"}`}>
          {/* Author — Scopus preferred name, matched by the list API's author_name filter */}
          <input
            type="search"
            aria-label={pc.authorFilter}
            value={authorInput}
            onChange={(e) => setAuthorInput(e.target.value.slice(0, 255))}
            placeholder={pc.authorFilterPlaceholder}
            className="h-control w-full rounded-[5px] border border-slate-200 bg-white px-2.5 text-sm text-slate-800 placeholder:text-slate-500 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20"
            data-testid="author-filter"
          />
          {/* Year — free-text, filters live once a full 4-digit year is typed */}
          <input
            type="text"
            inputMode="numeric"
            list="pub-year-options"
            aria-label={locale === "vi" ? "Năm" : "Year"}
            value={yearInput}
            onChange={(e) => setYearInput(e.target.value.replace(/[^\d]/g, "").slice(0, 4))}
            placeholder={locale === "vi" ? "Năm (vd 2024)" : "Year (e.g. 2024)"}
            className="h-control w-full rounded-[5px] border border-slate-200 bg-white px-2.5 text-sm text-slate-800 placeholder:text-slate-400 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20"
          />
          <datalist id="pub-year-options">
            {filterOptions?.years.map((y) => (
              <option key={y} value={y} />
            ))}
          </datalist>

          {/* Document type */}
          <select
            aria-label={locale === "vi" ? "Loại tài liệu" : "Document type"}
            value={appliedFilters.document_type ?? ""}
            onChange={(e) => setFilter("document_type", e.target.value || undefined)}
            disabled={optionsLoading}
            aria-busy={optionsLoading}
            className={`h-control w-full rounded-[5px] border border-slate-200 bg-white px-2 text-sm text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer disabled:cursor-wait disabled:animate-pulse disabled:bg-slate-50 disabled:text-slate-400`}
          >
            <option value="">{locale === "vi" ? "Loại tài liệu: Tất cả" : "Doc. type: All"}</option>
            {filterOptions?.document_types.map((o) => (
              <option key={o.value} value={o.value}>{fmtDocType(o.value)} ({o.count})</option>
            ))}
          </select>

          {/* Publication stage */}
          <select
            aria-label={locale === "vi" ? "Giai đoạn" : "Stage"}
            value={appliedFilters.publication_stage ?? ""}
            onChange={(e) => setFilter("publication_stage", e.target.value || undefined)}
            disabled={optionsLoading}
            aria-busy={optionsLoading}
            className={`h-control w-full rounded-[5px] border border-slate-200 bg-white px-2 text-sm text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer disabled:cursor-wait disabled:animate-pulse disabled:bg-slate-50 disabled:text-slate-400`}
          >
            <option value="">{locale === "vi" ? "Giai đoạn: Tất cả" : "Stage: All"}</option>
            {filterOptions?.publication_stages.map((o) => (
              <option key={o.value} value={o.value}>{fmtStage(o.value)} ({o.count})</option>
            ))}
          </select>

          {/* Open access status */}
          <select
            aria-label={locale === "vi" ? "Truy cập mở" : "Open Access"}
            value={appliedFilters.open_access_status ?? ""}
            onChange={(e) => setFilter("open_access_status", e.target.value || undefined)}
            disabled={optionsLoading}
            aria-busy={optionsLoading}
            className={`h-control w-full rounded-[5px] border border-slate-200 bg-white px-2 text-sm text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer disabled:cursor-wait disabled:animate-pulse disabled:bg-slate-50 disabled:text-slate-400`}
          >
            <option value="">{locale === "vi" ? "Truy cập mở: Tất cả" : "Open Access: All"}</option>
            {filterOptions?.open_access_statuses.map((o) => (
              <option key={o.value} value={o.value}>{o.value} ({o.count})</option>
            ))}
          </select>

          {/* Missing DOI — admin only */}
          {isAdmin && (
            <label className="flex h-control w-full cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap rounded-[5px] border border-slate-200 bg-white px-2.5 text-sm font-semibold text-slate-600">
              <input
                type="checkbox"
                checked={appliedFilters.missing_doi}
                onChange={(e) => setFilter("missing_doi", e.target.checked)}
                className="cursor-pointer"
              />
              {locale === "vi" ? "Thiếu DOI" : "Missing DOI"}
              {filterOptions && <span className="text-slate-500">({filterOptions.missing_doi_count})</span>}
            </label>
          )}
        </div>
      </div>

      {/* ── Result count (left) + view mode: citation (default) | table (right) ── */}
      <div className="flex flex-wrap items-center justify-between gap-2" data-testid="result-bar">
        <p className="text-sm text-slate-600" aria-live="polite" data-testid="result-count">
          {loading && items.length === 0 ? loadingLabel : fill(pc.showingRange, {
            from: nfmt(items.length ? (page - 1) * pageSize + 1 : 0),
            to: nfmt((page - 1) * pageSize + items.length),
            n: nfmt(total),
          })}
        </p>
        <div className="flex items-center gap-2">
          {viewMode === "citation" && <InfoTip label={pc.moreInfo} align="right" text={pc.citationNote} />}
          <div role="group" aria-label={pc.viewMode} className="inline-flex rounded-[5px] border border-slate-200 bg-white p-0.5" data-testid="view-mode">
            {(["citation", "table"] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                aria-pressed={viewMode === mode}
                onClick={() => setViewMode(mode)}
                className={`h-8 rounded-[4px] px-3 text-sm font-semibold transition-colors ${viewMode === mode ? "bg-brand text-white" : "text-slate-600 hover:bg-slate-50"}`}
              >
                {mode === "table" ? pc.viewTable : pc.viewCitation}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* ── Table ───────────────────────────────────────────────────────── */}
      <div className="overflow-hidden rounded-[5px] border border-slate-200/80 bg-white shadow-xs">
        {viewMode === "citation" ? (
          <div className="relative" aria-busy={isFiltering} data-testid="citation-list">
            {error ? (
              <div role="alert" className="space-y-3 p-5 text-center text-sm text-slate-600">
                <p>{t.publicationMobile.loadError}</p>
                <Button variant="secondary" onClick={() => { void fetchPublications(page, pageSize, ++genRef.current); }}>{t.home.retry}</Button>
              </div>
            ) : loading && items.length === 0 ? (
              <div role="status" className="flex min-h-36 flex-col items-center justify-center gap-3 p-4 text-sm text-slate-500">
                <span className="h-8 w-8 shrink-0 animate-spin rounded-full border-4 border-slate-200 border-t-brand" />
                <span>{loadingLabel}</span>
              </div>
            ) : items.length === 0 ? (
              <p className="p-6 text-center text-sm text-slate-500">{noDataLabel}</p>
            ) : (
              <ol className="divide-y divide-slate-200/80">
                {items.map((pub, index) => {
                  const detailHref = `/publications/${encodeURIComponent(pub.eid)}`;
                  const stage = pub.publication_stage?.trim();
                  return (
                    <CitationEntry
                      key={pub.eid}
                      pub={pub}
                      number={(page - 1) * pageSize + index + 1}
                      labels={{
                        noAuthors: pc.noAuthors,
                        noYear: pc.noYear,
                        internalAuthorTitle: pc.citationInternalAuthor,
                        scopusAuthorTitle: pc.citationScopusAuthor,
                      }}
                      onInternalNavigate={saveListState}
                      highlightScopusId={scopusIdFilter}
                      numberDigits={String((page - 1) * pageSize + items.length).length}
                      title={isAdmin ? (
                        <button type="button" className="text-left font-semibold text-slate-900 hover:text-brand hover:underline" onClick={() => setSelectedEid(pub.eid)}>{pub.title}</button>
                      ) : (
                        <Link to={detailHref} onClick={saveListState} className="font-semibold text-slate-900 hover:text-brand hover:underline">{pub.title}</Link>
                      )}
                      badges={(pub.document_type || (stage && stage.toLowerCase() !== "final")) ? (
                        <div className="flex flex-wrap gap-1.5 pt-0.5 text-xs font-medium leading-5 text-slate-600">
                          {pub.document_type && <span className="inline-flex min-w-[7.5rem] justify-center rounded-[5px] border border-slate-200 bg-slate-50 px-2.5 py-0.5">{fmtDocType(pub.document_type)}</span>}
                          {stage && stage.toLowerCase() !== "final" && <span className="inline-flex min-w-[7.5rem] justify-center rounded-[5px] border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-amber-800">{fmtStage(stage)}</span>}
                        </div>
                      ) : null}
                    />
                  );
                })}
              </ol>
            )}
            {loadingMore && !error && <div className="absolute inset-0 z-10 flex items-center justify-center bg-white/80"><LoadingState label={loadingLabel} /></div>}
          </div>
        ) : (<>
        <div className="relative xl:hidden" aria-busy={isFiltering}>
          {error ? (
            <div role="alert" className="space-y-3 p-5 text-center text-sm text-slate-600">
              <p>{t.publicationMobile.loadError}</p>
              <Button variant="secondary" onClick={() => { void fetchPublications(page, pageSize, ++genRef.current); }}>{t.home.retry}</Button>
            </div>
          ) : loading && items.length === 0 ? (
            <div role="status" className="flex min-h-36 flex-col items-center justify-center gap-3 p-4 text-sm text-slate-500">
              <span className="h-8 w-8 shrink-0 animate-spin rounded-full border-4 border-slate-200 border-t-brand" />
                <span>{loadingLabel}</span>
            </div>
          ) : items.length === 0 ? (
            <p className="p-6 text-center text-sm text-slate-500">{noDataLabel}</p>
          ) : (
            <ul className="divide-y divide-slate-200/80">
              {items.map((pub, index) => (
                <li key={pub.eid} className="min-w-0 space-y-3 p-3.5 sm:p-4">
                  <div className="flex flex-wrap items-center gap-2 text-[13px] text-slate-500">
                    <span className="font-medium">#{(page - 1) * pageSize + index + 1}</span>
                    <span className="rounded border border-slate-200 bg-slate-50 px-2 py-1 font-semibold text-slate-700">{fmtYear(pub.year)}</span>
                    <span className="min-w-0 break-words">{fmtDocType(pub.document_type)}</span>
                  </div>
                  <h2 className="break-words text-sm font-semibold leading-6 text-slate-800">
                    {isAdmin ? (
                      <button type="button" className="w-full text-left" onClick={() => setSelectedEid(pub.eid)}>{pub.title}</button>
                    ) : (
                      <Link className="block" to={`/publications/${encodeURIComponent(pub.eid)}`} onClick={saveListState}>{pub.title}</Link>
                    )}
                  </h2>
                  <p className="break-words text-sm leading-5 text-slate-500">{fmtField(pub.source_title)}</p>
                  <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[13px] leading-5">
                    <dt className="text-slate-500">{colEid}</dt><dd className="break-all text-slate-700">{pub.eid}</dd>
                    <dt className="text-slate-500">{colStage}</dt><dd className="break-words text-slate-700">{fmtStage(pub.publication_stage)}</dd>
                    <dt className="text-slate-500">{colOa}</dt><dd className="break-words text-slate-700">{fmtField(pub.open_access_status)}</dd>
                  </dl>
                  {isAdmin ? (
                    <button type="button" onClick={() => setSelectedEid(pub.eid)} className="inline-flex h-9 min-w-24 items-center justify-center rounded-control border border-slate-300 px-4 text-xs font-semibold text-brand">{viewDetailLabel}</button>
                  ) : (
                    <Link to={`/publications/${encodeURIComponent(pub.eid)}`} onClick={saveListState} className="inline-flex h-9 min-w-24 items-center justify-center rounded-control border border-slate-300 px-4 text-xs font-semibold text-brand">{viewDetailLabel}</Link>
                  )}
                </li>
              ))}
            </ul>
          )}
          {loadingMore && !error && <div className="absolute inset-0 z-10 flex items-center justify-center bg-white/80"><LoadingState label={loadingLabel} /></div>}
        </div>
        <div className="relative hidden overflow-x-auto xl:block">
          {/* No table-fixed/colgroup: columns size to content (whitespace-nowrap keeps the
              short ones tight) and the actions column pins to the right edge at a fixed
              width - the same pattern already proven on the Imports history table (UI-10),
              so it can never get scrolled out of view regardless of window width. Only the
              long free-text columns (title, source, open access) wrap within a max-width. */}
          <table className="w-full text-left text-sm" aria-busy={isFiltering}>
            <thead className="border-b border-slate-200/80 bg-slate-50 text-slate-600">
              <tr>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">{colStt}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colTitle}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colEid}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colYear}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colSource}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colDocType}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colStage}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colOa}</th>
                <th className="sticky right-0 z-[1] w-40 whitespace-nowrap border-l border-slate-200/80 bg-slate-50 px-2.5 py-3.5 text-center font-medium text-slate-700">{colAction}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {/* ── Initial loading / error — on error just keep spinning ── */}
              {(loading && items.length === 0) || error ? (
                <tr>
                  <td colSpan={9} className="py-12 text-center text-slate-400">
                    <div className="flex flex-col items-center justify-center gap-3">
                      <div className="h-8 w-8 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                      {!error && <span className="text-xs font-medium">{loadingLabel}</span>}
                    </div>
                  </td>
                </tr>
              ) : /* ── Empty state ── */
              !loading && items.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-12 text-center text-slate-400">
                    <div className="flex flex-col items-center gap-1">
                      <svg className="h-8 w-8 text-slate-300" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                      </svg>
                      <span className="text-sm font-bold text-slate-700">{noDataLabel}</span>
                    </div>
                  </td>
                </tr>
              ) : /* ── Data rows ── */
                items.map((pub, index) => (
                  <tr key={pub.eid} className="transition-colors duration-300 hover:bg-slate-50/50">
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle text-slate-500">
                      {(page - 1) * pageSize + index + 1}
                    </td>
                    <td className="max-w-[320px] border-r border-b border-slate-100 px-2.5 py-3.5 align-middle">
                      <span
                        className="block line-clamp-2 break-words font-medium text-slate-800"
                        title={pub.title}
                      >
                        {pub.title}
                      </span>
                    </td>
                    <td className="whitespace-nowrap border-r border-b border-slate-100 px-2.5 py-3.5 font-medium text-slate-500 align-middle">
                      {pub.eid}
                    </td>
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 whitespace-nowrap font-medium text-slate-800 align-middle">
                      {fmtYear(pub.year)}
                    </td>
                    <td className="max-w-[220px] border-r border-b border-slate-100 px-2.5 py-3.5 align-middle">
                      <span className="block line-clamp-2 break-words font-medium text-slate-700" title={pub.source_title ?? ""}>
                        {fmtField(pub.source_title)}
                      </span>
                    </td>
                    <td className="whitespace-nowrap border-r border-b border-slate-100 px-2.5 py-3.5 font-medium text-slate-700 align-middle">
                      {fmtDocType(pub.document_type)}
                    </td>
                    <td className="whitespace-nowrap border-r border-b border-slate-100 px-2.5 py-3.5 font-medium text-slate-700 align-middle">
                      {fmtStage(pub.publication_stage)}
                    </td>
                    <td className="max-w-[160px] border-r border-b border-slate-100 px-2.5 py-3.5 align-middle">
                      <span className="block line-clamp-2 break-words font-medium text-slate-700">
                        {fmtField(pub.open_access_status)}
                      </span>
                    </td>
                    <td className="sticky right-0 z-[1] w-40 border-l border-b border-slate-100 bg-white px-2.5 py-3.5 text-center align-middle">
                      {isAdmin ? (
                        <button
                          type="button"
                          onClick={() => setSelectedEid(pub.eid)}
                          className="inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-semibold leading-none text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900 transition-colors cursor-pointer"
                        >
                          {viewDetailLabel}
                        </button>
                      ) : (
                        <Link
                          to={`/publications/${encodeURIComponent(pub.eid)}`}
                          onClick={saveListState}
                          className="inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-semibold leading-none text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900 transition-colors"
                        >
                          {viewDetailLabel}
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>

          {/* Loading overlay for filter/page transitions */}
          {loadingMore && (
            <div className="absolute inset-0 z-10 flex items-center justify-center bg-white/80 backdrop-blur-[1px]">
              <div role="status" className="flex flex-col items-center gap-2 rounded-[5px] border border-slate-100 bg-white px-4 py-2.5 text-sm font-medium text-slate-600 shadow-sm">
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                {loadingLabel}
              </div>
            </div>
          )}
        </div>
        </>)}

        {/* ── Footer: count + pagination ──────────────────────────────────── */}
        <div className="pub-pagination flex flex-col items-stretch justify-between gap-3 border-t border-slate-100 bg-slate-50/50 px-3.5 py-3 text-xs text-slate-500 xl:flex-row xl:flex-wrap xl:items-center xl:px-4 xl:text-sm">
          {/* Record count */}
          <div className="flex flex-wrap items-center justify-between gap-3 xl:justify-start">
            <span>
              {locale === "vi" ? "Hiển thị" : "Showing"}{" "}
              <strong>{items.length}</strong>{" "}
              {locale === "vi" ? "của" : "of"} <strong>{total}</strong>{" "}
              {locale === "vi" ? "công bố" : "publications"}
            </span>

            {/* Page size selector */}
            <div className="flex items-center gap-1.5 pl-2 border-l border-slate-200">
              <span className="text-slate-500">{showLabel}</span>
              <select
                aria-label={t.publicationMobile.pageSize}
                value={pageSize}
                onChange={(e) => handlePageSizeChange(Number(e.target.value))}
                className="h-6.5 rounded-[5px] border border-slate-200 bg-white px-1.5 text-sm font-semibold text-slate-700 focus:border-[#3A5FC3] focus:outline-none cursor-pointer"
              >
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </div>
          </div>

          {/* Server-driven pagination */}
          <nav aria-label={locale === "vi" ? "Phân trang công bố" : "Publication pagination"} className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-1.5 xl:flex">
            <Button
              variant="secondary"
              size="sm"
              className="!h-9 !w-9 !p-0 !text-xs sm:!w-auto sm:!px-2.5 xl:!h-7 xl:!text-[11px]"
              aria-label={prevLabel}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={isFiltering || page <= 1}
            >
              <span className="sm:hidden" aria-hidden="true">←</span><span className="hidden sm:inline">{prevLabel}</span>
            </Button>
            <div className="flex min-w-0 items-center justify-center gap-1.5">
            <span className="px-0.5 text-slate-400">{pageLabel}</span>
            <input
              type="number"
              aria-label={locale === "vi" ? "Đến trang" : "Go to page"}
              min={1}
              max={totalPages}
              value={page}
              disabled={isFiltering}
              onChange={(e) => {
                const val = Math.max(1, Math.min(totalPages, parseInt(e.target.value, 10) || 1));
                setPage(val);
              }}
              className="h-8 w-14 rounded-[5px] border border-slate-200 bg-white px-2 text-center text-sm font-bold text-slate-700 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:opacity-50 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
            />
            <span className="text-slate-400">/ <strong className="text-slate-600">{totalPages}</strong></span>
            </div>
            <Button
              variant="secondary"
              size="sm"
              className="!h-9 !w-9 !p-0 !text-xs sm:!w-auto sm:!px-2.5 xl:!h-7 xl:!text-[11px]"
              aria-label={nextLabel}
              onClick={() => setPage((p) => p + 1)}
              disabled={isFiltering || page >= totalPages}
            >
              <span className="sm:hidden" aria-hidden="true">→</span><span className="hidden sm:inline">{nextLabel}</span>
            </Button>
          </nav>
        </div>
      </div>

      <PublicationDetailModal eid={selectedEid} onClose={() => setSelectedEid(null)} />
    </div>
  );
}
