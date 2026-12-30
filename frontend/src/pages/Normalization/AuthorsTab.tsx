import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AuthorDetail,
  AuthorListItem,
  getAuthorDetail,
  getAuthors,
  normalizeAuthors,
} from "../../api/authors";
import { ApiError } from "../../api/client";
import {
  normalizeImport as normalizePublicationImport,
  ScopusImport,
} from "../../api/imports";
import { useI18n } from "../../i18n";
import { buttonClass } from "../../components/ui/Button";
import PageNumberInput from "../../components/ui/PageNumberInput";
import { useToast } from "../../contexts/ToastContext";
import ModalPortal from "../../components/common/ModalPortal";

const badgeClassName =
  "inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-[#3A5FC3] bg-white px-2.5 text-center text-sm font-bold leading-none text-[#3A5FC3] hover:bg-blue-50";
// "Basic" neutral style — same as the "Chi tiết" action button, not the blue brand badge.
const basicBadgeClassName =
  "inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-bold leading-none text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900";
const neutralDetailButtonClassName =
  "inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-bold leading-none text-slate-700 hover:bg-slate-50";

// Same convention as the Imports page: the full id is a 36-char UUID, too
// long for a table cell. Show only the first 8 characters; the full value
// stays available via the `title` tooltip.
function shortId(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id;
}

interface AuthorsTabProps {
  scopusImports: ScopusImport[];
  loading: boolean;
  locale: "vi" | "en";
  onRefresh: () => void;
  onViewDetail: (item: ScopusImport) => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function isAuthorPending(item: ScopusImport): boolean {
  // Only re-queue COMPLETED imports that FAILED (system exception).
  // COMPLETED with row-level errors stays completed (no retry needed).
  const summary = item.normalization_summary?.authors;
  if (item.status !== "APPLIED") return false;
  if (!summary) return true;
  if (summary.status === "FAILED") return true;
  // COMPLETED (even with row errors) — do not re-queue
  return false;
}

function isAuthorCompleted(item: ScopusImport): boolean {
  const summary = item.normalization_summary?.authors;
  return (
    item.status === "APPLIED" &&
    summary?.status === "COMPLETED"
  );
}

// Extraction finished, but some rows failed (e.g. malformed author field) —
// not a full success. Same idea as hasRowErrors() on the Publications tab.
function hasAuthorErrors(item: ScopusImport): boolean {
  const summary = item.normalization_summary?.authors;
  return Boolean(
    summary && summary.status === "COMPLETED" && (summary.raw_records_failed ?? 0) > 0,
  );
}

function formatDate(isoString?: string | null): string {
  if (!isoString) return "-";
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return "-";
    return d.toLocaleString("vi-VN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "-";
  }
}

function formatCount(n: number): string {
  return new Intl.NumberFormat("vi-VN").format(n);
}

function variantTypeLabel(vt: string, locale: string): string {
  if (vt === "AUTHOR_FULL_NAME") return locale === "vi" ? "Tên đầy đủ" : "Full Name";
  return locale === "vi" ? "Tên hiển thị" : "Display";
}

// A reviewer-registered Scopus ID with no publication data yet gets a bare
// placeholder row (preferred_name === scopus_id — see manual_candidate.py's
// register_manual_scopus_id: "without inventing a name"). Showing the raw ID
// as if it were a real name reads as broken data, so flag it instead.
function isPendingName(preferredName: string, scopusId: string): boolean {
  return preferredName === scopusId;
}

// ---------------------------------------------------------------------------
// AuthorsTab Component
// ---------------------------------------------------------------------------

export default function AuthorsTab({ scopusImports, loading, locale, onRefresh, onViewDetail }: AuthorsTabProps) {
  const { t } = useI18n();
  // Destructure stable callbacks — avoid depending on the whole toast object
  // which changes identity when state (toast list) updates.
  const { error: toastError, success: toastSuccess } = useToast();

  // Pending imports for author extraction
  const [pendingImports, setPendingImports] = useState<ScopusImport[]>([]);
  const [normalizingId, setNormalizingId] = useState<string | null>(null);
  const [authorNormalizingId, setAuthorNormalizingId] = useState<string | null>(null);

  // Pending (Chờ xử lý) table search/filter/pagination
  const [pendingAuthorSearchInput, setPendingAuthorSearchInput] = useState("");
  const [pendingAuthorStatusFilter, setPendingAuthorStatusFilter] = useState<"ALL" | "PENDING" | "FAILED">("ALL");
  const [pendingAuthorPage, setPendingAuthorPage] = useState(1);
  const [pendingAuthorPageSize, setPendingAuthorPageSize] = useState(10);

  // Author list state
  const [authorSearchInput, setAuthorSearchInput] = useState("");
  const [authorPage, setAuthorPage] = useState(1);
  const [authorPageSize, setAuthorPageSize] = useState(10);
  // Default to the full list; the admin opts into the ICTU-only subset.
  const [authorScope, setAuthorScope] = useState<"ICTU" | "ALL">("ALL");

  const handleResetAuthorSearch = () => {
    setAuthorSearchInput("");
    setAuthorPage(1);
    setAuthorScope("ALL");
  };

  const isResetAuthorDisabled = !authorSearchInput && authorScope === "ALL";
  const [historySearchInput, setHistorySearchInput] = useState("");
  const [historyStatusFilter, setHistoryStatusFilter] = useState<"ALL" | "COMPLETED" | "COMPLETED_WITH_ERRORS">("ALL");
  const [historyPage, setHistoryPage] = useState(1);
  const [historyPageSize, setHistoryPageSize] = useState(10);

  const handleResetHistorySearch = () => {
    setHistorySearchInput("");
    setHistoryStatusFilter("ALL");
    setHistoryPage(1);
  };

  const isResetHistoryDisabled = !historySearchInput && historyStatusFilter === "ALL";
  const [authorTotal, setAuthorTotal] = useState(0);
  const [authors, setAuthors] = useState<AuthorListItem[]>([]);
  const [authorsLoading, setAuthorsLoading] = useState(false);

  const authorTotalPages = Math.max(1, Math.ceil(authorTotal / authorPageSize));
  const authorHistory = useMemo(
    () => scopusImports.filter(isAuthorCompleted),
    [scopusImports],
  );
  const historyCountAll = authorHistory.length;
  const historyCountCompleted = authorHistory.filter((item) => !hasAuthorErrors(item)).length;
  const historyCountWithErrors = authorHistory.filter(hasAuthorErrors).length;
  const filteredAuthorHistory = useMemo(() => {
    let list = authorHistory;
    if (historyStatusFilter === "COMPLETED") {
      list = list.filter((item) => !hasAuthorErrors(item));
    } else if (historyStatusFilter === "COMPLETED_WITH_ERRORS") {
      list = list.filter(hasAuthorErrors);
    }
    const q = historySearchInput.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (item) =>
        item.file_name.toLowerCase().includes(q) ||
        item.id.toLowerCase().includes(q) ||
        (item.performed_by && item.performed_by.toLowerCase().includes(q)),
    );
  }, [authorHistory, historyStatusFilter, historySearchInput]);
  const historyTotalPages = Math.max(1, Math.ceil(filteredAuthorHistory.length / historyPageSize));
  const paginatedHistory = useMemo(
    () =>
      filteredAuthorHistory.slice(
        (historyPage - 1) * historyPageSize,
        historyPage * historyPageSize,
      ),
    [filteredAuthorHistory, historyPage, historyPageSize],
  );

  // Author detail modal
  const [selectedAuthor, setSelectedAuthor] = useState<AuthorDetail | null>(null);
  const [authorDetailOpen, setAuthorDetailOpen] = useState(false);
  const [authorDetailLoading, setAuthorDetailLoading] = useState(false);

  const pendingAuthorCountAll = pendingImports.length;
  const pendingAuthorCountPending = pendingImports.filter(
    (item) => item.normalization_summary?.authors?.status !== "FAILED",
  ).length;
  const pendingAuthorCountFailed = pendingImports.filter(
    (item) => item.normalization_summary?.authors?.status === "FAILED",
  ).length;

  const filteredPendingAuthorImports = useMemo(() => {
    let list = pendingImports;
    if (pendingAuthorStatusFilter === "PENDING") {
      list = list.filter((item) => item.normalization_summary?.authors?.status !== "FAILED");
    } else if (pendingAuthorStatusFilter === "FAILED") {
      list = list.filter((item) => item.normalization_summary?.authors?.status === "FAILED");
    }
    const q = pendingAuthorSearchInput.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (item) =>
        item.file_name.toLowerCase().includes(q) ||
        item.id.toLowerCase().includes(q) ||
        (item.performed_by && item.performed_by.toLowerCase().includes(q)),
    );
  }, [pendingImports, pendingAuthorSearchInput, pendingAuthorStatusFilter]);

  const pendingAuthorTotalPages = Math.max(1, Math.ceil(filteredPendingAuthorImports.length / pendingAuthorPageSize));
  const currentPendingAuthorPage = Math.min(pendingAuthorPage, pendingAuthorTotalPages);
  const paginatedPendingAuthorImports = useMemo(
    () =>
      filteredPendingAuthorImports.slice(
        (currentPendingAuthorPage - 1) * pendingAuthorPageSize,
        currentPendingAuthorPage * pendingAuthorPageSize,
      ),
    [filteredPendingAuthorImports, currentPendingAuthorPage, pendingAuthorPageSize],
  );

  const handlePendingAuthorPageChange = (newPage: number) => {
    if (newPage === pendingAuthorPage || newPage < 1 || newPage > pendingAuthorTotalPages) return;
    setPendingAuthorPage(newPage);
  };

  const handlePendingAuthorPageSizeChange = (newSize: number) => {
    if (newSize === pendingAuthorPageSize) return;
    setPendingAuthorPageSize(newSize);
    setPendingAuthorPage(1);
  };

  // Keep pending imports in sync with scopusImports prop
  useEffect(() => {
    setPendingImports(scopusImports.filter(isAuthorPending));
  }, [scopusImports]);

  // Load author list
  const loadAuthors = useCallback(async (q: string, page: number, pageSize: number, scope: "ICTU" | "ALL") => {
    setAuthorsLoading(true);
    try {
      const res = await getAuthors({
        q: q || undefined,
        page,
        page_size: pageSize,
        ictu_related: scope === "ICTU",
      });
      setAuthors(res.items);
      setAuthorTotal(res.total);
    } catch (err: unknown) {
      toastError(
        locale === "vi" ? "Lỗi tải danh sách" : "Load error",
        err instanceof ApiError ? err.message : (locale === "vi" ? "Không thể tải danh sách tác giả." : "Unable to load author list."),
      );
    } finally {
      setAuthorsLoading(false);
    }
  }, [toastError, locale]);

  // Reload author list after a normalization action
  const reloadAuthorsAndStats = useCallback(async () => {
    await loadAuthors(authorSearchInput.trim(), authorPage, authorPageSize, authorScope);
  }, [authorSearchInput, authorPage, authorPageSize, authorScope, loadAuthors]);

  // Search filters live as you type, debounced so each keystroke doesn't fire
  // its own request to the server (this list is server-paginated, not a
  // client-side array like the two tables above).
  useEffect(() => {
    const handle = setTimeout(() => {
      void loadAuthors(authorSearchInput.trim(), authorPage, authorPageSize, authorScope);
    }, 300);
    return () => clearTimeout(handle);
  }, [authorSearchInput, authorPage, authorPageSize, authorScope, loadAuthors]);

  // Handlers
  const handleNormalizePublication = async (item: ScopusImport) => {
    if (normalizingId) return;
    setNormalizingId(item.id);
    try {
      await normalizePublicationImport(item.id);
      onRefresh();
      await reloadAuthorsAndStats();
      toastSuccess(
        locale === "vi" ? "Chuẩn hóa công bố hoàn tất" : "Publication normalization complete",
        locale === "vi"
          ? "Đã chuẩn hóa công bố thành công."
          : "Publication normalization complete.",
      );
    } catch (err: unknown) {
      toastError(
        locale === "vi" ? "Lỗi chuẩn hóa" : "Normalization error",
        err instanceof ApiError ? err.message : (locale === "vi" ? "Không thể chuẩn hóa." : "Unable to normalize."),
      );
    } finally {
      setNormalizingId(null);
    }
  };

  const handleNormalizeAuthors = async (item: ScopusImport) => {
    if (authorNormalizingId) return;
    setAuthorNormalizingId(item.id);
    try {
      await normalizeAuthors(item.id);
      onRefresh();
      await reloadAuthorsAndStats();
      toastSuccess(
        locale === "vi" ? "Bóc tách hoàn tất" : "Extraction complete",
        locale === "vi"
          ? "Đã bóc tách tác giả thành công."
          : "Author extraction complete.",
      );
    } catch (err: unknown) {
      toastError(
        locale === "vi" ? "Lỗi bóc tách" : "Extraction error",
        err instanceof ApiError ? err.message : (locale === "vi" ? "Không thể bóc tách tác giả." : "Unable to extract authors."),
      );
    } finally {
      setAuthorNormalizingId(null);
    }
  };

  const handleViewAuthorDetail = async (author: AuthorListItem) => {
    setAuthorDetailOpen(true);
    setSelectedAuthor(null);
    setAuthorDetailLoading(true);
    try {
      const detail = await getAuthorDetail(author.id);
      setSelectedAuthor(detail);
    } catch (err: unknown) {
      setAuthorDetailOpen(false);
      toastError(
        locale === "vi" ? "Lỗi tải chi tiết" : "Load error",
        err instanceof ApiError ? err.message : (locale === "vi" ? "Không thể tải chi tiết." : "Unable to load detail."),
      );
    } finally {
      setAuthorDetailLoading(false);
    }
  };

  const authorStatusLabel = (status?: string, hasErrors?: boolean) => {
    if (status === "FAILED") return t.normalization.authorsTab.status.failed;
    if (status === "NORMALIZING") return t.normalization.authorsTab.status.normalizing;
    if (status === "COMPLETED") {
      if (hasErrors) return t.normalization.authorsTab.status.completedWithErrors;
      return t.normalization.authorsTab.status.completed;
    }
    return t.normalization.authorsTab.status.pending;
  };

  return (
    <div className="space-y-5">
      {/* SECTION 1: Chờ xử lý */}
      <section className="space-y-3">
        <div>
          <h2 className="text-base font-bold text-slate-800 sm:text-lg">
            {t.normalization.authorsTab.pendingTitle}
          </h2>
          <p className="text-xs text-slate-500">
            {t.normalization.authorsTab.pendingSubtitle}
          </p>
        </div>

        {/* Toolbar: Search + status filter (both apply live) */}
        <div className="flex flex-col gap-3 rounded-[5px] border border-slate-200/80 bg-white p-3.5 shadow-xs sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-400">
              <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </div>
            <input
              type="text"
              aria-label={t.common.search}
              value={pendingAuthorSearchInput}
              onChange={(e) => { setPendingAuthorSearchInput(e.target.value); setPendingAuthorPage(1); }}
              placeholder={locale === "vi" ? "Tìm theo tên tệp, người thực hiện hoặc mã phiên..." : t.normalization.searchPlaceholder}
              className="h-control w-full rounded-control border border-line bg-slate-50 pl-9 pr-3 text-[13px] text-ink placeholder:text-ink-faint focus:border-brand focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand/20"
            />
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <select
              aria-label={locale === "vi" ? "Trạng thái" : "Status"}
              value={pendingAuthorStatusFilter}
              onChange={(e) => { setPendingAuthorStatusFilter(e.target.value as "ALL" | "PENDING" | "FAILED"); setPendingAuthorPage(1); }}
              className="h-control shrink-0 rounded-control border border-line bg-slate-50 px-3 text-[13px] font-semibold text-ink focus:border-brand focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand/20 cursor-pointer"
            >
              <option value="ALL">
                {locale === "vi" ? "Tất cả" : "All"} ({formatCount(pendingAuthorCountAll)})
              </option>
              <option value="PENDING">
                {t.normalization.authorsTab.status.pending} ({formatCount(pendingAuthorCountPending)})
              </option>
              <option value="FAILED">
                {t.normalization.authorsTab.status.failed} ({formatCount(pendingAuthorCountFailed)})
              </option>
            </select>

            <button
              type="button"
              onClick={() => {
                setPendingAuthorSearchInput("");
                setPendingAuthorStatusFilter("ALL");
                setPendingAuthorPage(1);
              }}
              disabled={!pendingAuthorSearchInput && pendingAuthorStatusFilter === "ALL"}
              className={buttonClass("secondary")}
            >
              <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
              <span className="truncate">{locale === "vi" ? "Đặt lại" : "Reset"}</span>
            </button>
          </div>
        </div>

        <div className="overflow-hidden rounded-[5px] border border-slate-200/80 bg-white shadow-xs">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200/80 bg-slate-50 text-slate-600">
                <tr>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">Tên tệp</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Đã ghi nạp</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Thời gian</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Loại dữ liệu</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Người thực hiện</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Trạng thái</th>
                  <th className="sticky right-0 z-[1] w-44 whitespace-nowrap border-l border-slate-200/80 bg-slate-50 px-2.5 py-3.5 text-center font-medium text-slate-700">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
        {loading ? (
          <tr>
            <td colSpan={7} className="py-12 text-center text-slate-400">
              <div className="flex flex-col items-center justify-center gap-2">
                <span className="h-6 w-6 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                <span className="text-xs font-medium">
                  {locale === "vi" ? "Đang tải dữ liệu..." : "Loading..."}
                </span>
              </div>
            </td>
          </tr>
        ) : filteredPendingAuthorImports.length === 0 ? (
          <tr>
            <td colSpan={7} className="py-12 text-center text-slate-400">
              <div className="flex flex-col items-center justify-center gap-1.5">
            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-[5px] bg-slate-100/80 text-slate-400 mb-2.5 border border-slate-200/80">
              <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
              </svg>
            </div>
            <h3 className="text-sm font-bold text-slate-700">
              {t.normalization.authorsTab.emptyPending}
            </h3>
            <p className="mt-1 text-xs text-slate-400">
              {t.normalization.authorsTab.emptyPendingSub}
            </p>
          </div>
            </td>
          </tr>
        ) : (
            paginatedPendingAuthorImports.map((item) => {
              const authorSummary = item.normalization_summary?.authors;
              const authorStatus = authorSummary?.status;
              const needsPublicationNormalization =
                !item.normalization || item.normalization.status !== "COMPLETED";
              const isNorm = normalizingId === item.id;
              const isAuthorNorm = authorNormalizingId === item.id;

              return (
                <tr
                  key={item.id}
                  className="transition-colors duration-300 hover:bg-slate-50/50"
                >
                    {/* Info */}
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 align-middle whitespace-nowrap">
                      <div className="flex items-center gap-2.5">
                        <div className="flex h-8 w-8 items-center justify-center rounded-[5px] border border-slate-200/80 bg-slate-100 text-slate-600 shrink-0">
                          <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                          </svg>
                        </div>
                        <div className="min-w-0 max-w-xs sm:max-w-sm">
                          <span className="block font-medium text-slate-800 truncate" title={item.file_name}>
                            {item.file_name}
                          </span>
                          <span className="block text-sm font-mono font-medium text-slate-400 truncate" title={item.id}>
                            ID: {shortId(item.id)}
                          </span>
                        </div>
                      </div>
                    </td>

                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap font-medium text-slate-800">{formatCount(item.total_records)}</td>
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap font-medium text-slate-600">{formatDate(item.created_at)}</td>
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap"><span className={basicBadgeClassName}>Scopus</span></td>
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap"><span className={basicBadgeClassName}>{item.performed_by || (locale === "vi" ? "Không xác định" : "Unknown")}</span></td>
                    <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap"><span className={badgeClassName}>{authorStatusLabel(authorStatus)}</span></td>

                    {/* Actions */}
                    <td className="sticky right-0 z-[1] whitespace-nowrap border-l border-b border-slate-100 bg-white px-2.5 py-3.5 text-center align-middle">
                      <div className="flex items-center justify-center gap-2">
                      {needsPublicationNormalization ? (
                        <button
                          type="button"
                          onClick={() => void handleNormalizePublication(item)}
                          disabled={isNorm}
                          className="inline-flex h-badge w-32 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-semibold leading-none text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900 transition-all duration-150 active:scale-[0.98] focus:outline-none focus:ring-2 focus:ring-slate-300/40 cursor-pointer disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          {isNorm ? (
                            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-700" />
                          ) : (
                            <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                            </svg>
                          )}
                          {isNorm ? t.normalization.actions.normalizing : (locale === "vi" ? "Chuẩn hóa" : "Normalize")}
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => void handleNormalizeAuthors(item)}
                          disabled={isAuthorNorm}
                          className="inline-flex h-badge w-32 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-semibold leading-none text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900 transition-all duration-150 active:scale-[0.98] focus:outline-none focus:ring-2 focus:ring-slate-300/40 cursor-pointer disabled:cursor-not-allowed disabled:opacity-60 group"
                        >
                          {isAuthorNorm ? (
                            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-700" />
                          ) : (
                            <svg className="h-3.5 w-3.5 transition-transform duration-150 group-hover:scale-110" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z" />
                            </svg>
                          )}
                          {isAuthorNorm
                            ? t.normalization.actions.normalizing
                            : (locale === "vi" ? "Bóc tách" : "Extract")}
                        </button>
                      )}
                      </div>
                    </td>
                </tr>
              );
            })
        )}
              </tbody>
            </table>
          </div>

          {/* Footer info & Pagination Controls */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/50 px-4 py-3 text-sm text-slate-500">
            <div className="flex items-center gap-3">
              <span>
                {locale === "vi" ? "Hiển thị" : "Showing"} <strong>{paginatedPendingAuthorImports.length}</strong> {locale === "vi" ? "trong" : "of"} <strong>{filteredPendingAuthorImports.length}</strong> {locale === "vi" ? "đợt nhập" : "imports"}
              </span>

              <div className="flex items-center gap-1.5 pl-2 border-l border-slate-200">
                <span className="text-slate-500">{locale === "vi" ? "Hiển thị:" : "Show:"}</span>
                <select
                  value={pendingAuthorPageSize}
                  onChange={(e) => handlePendingAuthorPageSizeChange(Number(e.target.value))}
                  className="h-7 rounded-[5px] border border-slate-200 bg-white px-1.5 text-sm font-semibold text-slate-700 focus:border-[#3A5FC3] focus:outline-none cursor-pointer"
                >
                  <option value={10}>10 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={30}>30 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={50}>50 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={100}>100 / {locale === "vi" ? "trang" : "page"}</option>
                </select>
              </div>
            </div>

            <nav aria-label="Pagination" className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => handlePendingAuthorPageChange(currentPendingAuthorPage - 1)}
                disabled={currentPendingAuthorPage <= 1}
                className={buttonClass("secondary", "sm")}
              >
                {locale === "vi" ? "Trang trước" : "Previous"}
              </button>
              <span className="text-slate-400 px-0.5">{locale === "vi" ? "Trang" : "Page"}</span>
              <PageNumberInput
                value={currentPendingAuthorPage}
                max={pendingAuthorTotalPages}
                ariaLabel={locale === "vi" ? "Đến trang" : "Go to page"}
                className="h-8 w-14 rounded-[5px] border border-slate-200 bg-white px-2 text-center text-[11px] font-bold text-slate-700 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                onChange={handlePendingAuthorPageChange}
              />
              <span className="text-slate-400">/ <strong className="text-slate-600">{pendingAuthorTotalPages}</strong></span>
              <button
                type="button"
                onClick={() => handlePendingAuthorPageChange(currentPendingAuthorPage + 1)}
                disabled={currentPendingAuthorPage >= pendingAuthorTotalPages}
                className={buttonClass("secondary", "sm")}
              >
                {locale === "vi" ? "Trang sau" : "Next"}
              </button>
            </nav>
          </div>
        </div>
      </section>

      {/* SECTION 2: Processed author extraction history */}
      <section className="space-y-3">
        <div>
          <h2 className="text-base font-bold text-slate-800 sm:text-lg">
            {t.normalization.authorsTab.historyTitle}
          </h2>
        </div>

        {/* Toolbar: Search + status filter (both apply live) */}
        <div className="flex flex-col gap-3 rounded-[5px] border border-slate-200/80 bg-white p-3.5 shadow-xs sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-400">
              <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </div>
            <input
              type="text"
              aria-label={t.common.search}
              value={historySearchInput}
              onChange={(e) => { setHistorySearchInput(e.target.value); setHistoryPage(1); }}
              placeholder={locale === "vi" ? "Tìm theo tên tệp, người thực hiện hoặc mã phiên..." : t.normalization.searchPlaceholder}
              className="h-control w-full rounded-control border border-line bg-slate-50 pl-9 pr-3 text-[13px] text-ink placeholder:text-ink-faint focus:border-brand focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand/20"
            />
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <select
              aria-label={locale === "vi" ? "Trạng thái" : "Status"}
              value={historyStatusFilter}
              onChange={(e) => { setHistoryStatusFilter(e.target.value as "ALL" | "COMPLETED" | "COMPLETED_WITH_ERRORS"); setHistoryPage(1); }}
              className="h-control shrink-0 rounded-control border border-line bg-slate-50 px-3 text-[13px] font-semibold text-ink focus:border-brand focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand/20 cursor-pointer"
            >
              <option value="ALL">
                {locale === "vi" ? "Tất cả" : "All"} ({formatCount(historyCountAll)})
              </option>
              <option value="COMPLETED">
                {t.normalization.authorsTab.status.completed} ({formatCount(historyCountCompleted)})
              </option>
              <option value="COMPLETED_WITH_ERRORS">
                {t.normalization.authorsTab.status.completedWithErrors} ({formatCount(historyCountWithErrors)})
              </option>
            </select>

            <button
              type="button"
              onClick={handleResetHistorySearch}
              disabled={isResetHistoryDisabled}
              className={buttonClass("secondary")}
            >
              <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
              <span className="truncate">{locale === "vi" ? "Đặt lại" : "Reset"}</span>
            </button>
          </div>
        </div>

        <div className="overflow-hidden rounded-[5px] border border-slate-200/80 bg-white shadow-xs">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200/80 bg-slate-50 text-slate-600">
                <tr>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">Tên tệp</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Đã ghi nạp</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Thời gian</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Loại dữ liệu</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Người thực hiện</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">Trạng thái</th>
                  <th className="sticky right-0 z-[1] w-44 whitespace-nowrap border-l border-slate-200/80 bg-slate-50 px-2.5 py-3.5 text-center font-medium text-slate-700">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading ? (
                  <tr>
                    <td colSpan={7} className="py-12 text-center text-slate-400">
                      <div className="flex flex-col items-center justify-center gap-2">
                        <span className="h-6 w-6 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                        <span className="text-xs font-medium">
                          {locale === "vi" ? "Đang tải dữ liệu..." : "Loading..."}
                        </span>
                      </div>
                    </td>
                  </tr>
                ) : paginatedHistory.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-12 text-center text-slate-400">
                      <div className="flex flex-col items-center justify-center gap-1.5">
                        <div className="flex h-10 w-10 items-center justify-center rounded-[5px] border border-slate-200/80 bg-slate-100/80 text-slate-400">
                          <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                          </svg>
                        </div>
                        <span className="text-sm font-bold text-slate-700">
                          {authorHistory.length === 0
                            ? t.common.noData
                            : (locale === "vi" ? "Không tìm thấy đợt nào khớp" : "No matching imports found")}
                        </span>
                      </div>
                    </td>
                  </tr>
                ) : (
                  paginatedHistory.map((item) => (
                    <tr key={item.id} className="transition-colors duration-300 hover:bg-slate-50/50">
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 align-middle whitespace-nowrap">
                        <div className="flex items-center gap-2.5">
                          <div className="flex h-8 w-8 items-center justify-center rounded-[5px] border border-slate-200/80 bg-slate-100 text-slate-600 shrink-0">
                            <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                            </svg>
                          </div>
                          <div className="min-w-0 max-w-xs sm:max-w-sm">
                            <span className="block font-medium text-slate-800 truncate" title={item.file_name}>
                              {item.file_name}
                            </span>
                            <span className="block text-sm font-mono font-medium text-slate-400 truncate" title={item.id}>
                              ID: {shortId(item.id)}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap font-medium text-slate-800">{formatCount(item.total_records)}</td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap font-medium text-slate-600">{formatDate(item.created_at)}</td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap"><span className={basicBadgeClassName}>Scopus</span></td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap"><span className={basicBadgeClassName}>{item.performed_by || (locale === "vi" ? "Không xác định" : "Unknown")}</span></td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap">
                        <span className={item.normalization_summary?.authors?.status === "COMPLETED" && !hasAuthorErrors(item) ? "inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-emerald-300 bg-white px-2.5 text-center text-sm font-bold leading-none text-emerald-700 hover:bg-emerald-50" : badgeClassName}>
                          {authorStatusLabel(item.normalization_summary?.authors?.status, hasAuthorErrors(item))}
                        </span>
                      </td>
                      <td className="sticky right-0 z-[1] border-l border-b border-slate-100 bg-white px-2.5 py-3.5 text-center align-middle">
                        <button
                          type="button"
                          onClick={() => onViewDetail(item)}
                          className="inline-flex h-badge w-32 shrink-0 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 text-center text-sm font-semibold leading-none text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900 transition-colors cursor-pointer"
                        >
                          {t.normalization.authorsTab.actions.viewDetail}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/50 px-4 py-3 text-sm text-slate-500">
            <div className="flex items-center gap-3">
              <span>
                {locale === "vi" ? "Hiển thị" : "Showing"} <strong>{paginatedHistory.length}</strong> {locale === "vi" ? "trong" : "of"} <strong>{filteredAuthorHistory.length}</strong> {locale === "vi" ? "đợt nhập" : "imports"}
              </span>
              <div className="flex items-center gap-1.5 border-l border-slate-200 pl-2">
                <span>{locale === "vi" ? "Hiển thị:" : "Show:"}</span>
                <select
                  value={historyPageSize}
                  onChange={(e) => {
                    setHistoryPageSize(Number(e.target.value));
                    setHistoryPage(1);
                  }}
                  className="h-7 cursor-pointer rounded-[5px] border border-slate-200 bg-white px-1.5 text-sm font-semibold text-slate-700 focus:border-[#3A5FC3] focus:outline-none"
                >
                  <option value={10}>10 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={30}>30 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={50}>50 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={100}>100 / {locale === "vi" ? "trang" : "page"}</option>
                </select>
              </div>
            </div>
            <nav aria-label="Pagination" className="flex items-center gap-1.5">
              <button type="button" onClick={() => setHistoryPage((page) => Math.max(1, page - 1))} disabled={historyPage <= 1} className={buttonClass("secondary", "sm")}>
                {locale === "vi" ? "Trang trước" : "Previous"}
              </button>
              <span className="px-0.5 text-slate-400">{locale === "vi" ? "Trang" : "Page"}</span>
              <PageNumberInput
                value={historyPage}
                max={historyTotalPages}
                ariaLabel={locale === "vi" ? "Đến trang" : "Go to page"}
                className="h-8 w-14 rounded-[5px] border border-slate-200 bg-white px-2 text-center text-[11px] font-bold text-slate-700 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                onChange={setHistoryPage}
              />
              <span className="text-slate-400">/ <strong className="text-slate-600">{historyTotalPages}</strong></span>
              <button type="button" onClick={() => setHistoryPage((page) => Math.min(historyTotalPages, page + 1))} disabled={historyPage >= historyTotalPages} className={buttonClass("secondary", "sm")}>
                {locale === "vi" ? "Trang sau" : "Next"}
              </button>
            </nav>
          </div>
        </div>
      </section>

      {/* SECTION 3: Tác giả Scopus */}
      <section className="space-y-3">
        <div>
          <h2 className="text-base font-bold text-slate-800 sm:text-lg">
            {t.normalization.authorsTab.scopusAuthorsTitle}
          </h2>
        </div>

        {/* Toolbar: Search input with Apply & Reset buttons */}
        <div className="flex flex-col gap-3 rounded-[5px] border border-slate-200/80 bg-white p-3.5 shadow-xs sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-400">
              <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </div>
            <input
              type="text"
              aria-label={t.common.search}
              value={authorSearchInput}
              onChange={(e) => { setAuthorSearchInput(e.target.value); setAuthorPage(1); }}
              placeholder={t.normalization.authorsTab.searchPlaceholder}
              className="h-control w-full rounded-control border border-line bg-slate-50 pl-9 pr-3 text-[13px] text-ink placeholder:text-ink-faint focus:border-brand focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand/20"
            />
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <select
              aria-label={t.common.status}
              value={authorScope}
              onChange={(e) => { setAuthorScope(e.target.value as "ICTU" | "ALL"); setAuthorPage(1); }}
              className="h-control shrink-0 rounded-control border border-line bg-slate-50 px-3 text-[13px] font-semibold text-ink focus:border-brand focus:bg-white focus:outline-none cursor-pointer"
            >
              <option value="ALL">{t.normalization.authorsTab.scopeAll}</option>
              <option value="ICTU">{t.normalization.authorsTab.scopeIctu}</option>
            </select>

            {/* Nút Đặt lại */}
            <button
              type="button"
              onClick={handleResetAuthorSearch}
              disabled={isResetAuthorDisabled}
              className={buttonClass("secondary")}
            >
              <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
              <span className="truncate">{locale === "vi" ? "Đặt lại" : "Reset"}</span>
            </button>
          </div>
        </div>

        {/* Table */}
        <div className="overflow-hidden rounded-[5px] border border-slate-200/80 bg-white shadow-xs">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200/80 bg-slate-50 text-slate-600">
                <tr>
                  <th className="border-r border-slate-200/80 whitespace-nowrap px-2.5 py-3.5 font-medium text-slate-700">
                    {t.normalization.authorsTab.table.authorName}
                  </th>
                  <th className="border-r border-slate-200/80 whitespace-nowrap px-2.5 py-3.5 font-medium text-slate-700">
                    {t.normalization.authorsTab.table.scopusId}
                  </th>
                  <th className="border-r border-slate-200/80 whitespace-nowrap px-2.5 py-3.5 text-center font-medium text-slate-700">
                    {t.normalization.authorsTab.table.publicationCount}
                  </th>
                  <th className="border-r border-slate-200/80 whitespace-nowrap px-2.5 py-3.5 text-center font-medium text-slate-700">
                    {t.normalization.authorsTab.table.variantCount}
                  </th>
                  <th className="sticky right-0 z-[1] w-44 whitespace-nowrap border-l border-slate-200/80 bg-slate-50 px-2.5 py-3.5 text-center font-medium text-slate-700">
                    {t.normalization.authorsTab.table.actions}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {authorsLoading ? (
                  <tr>
                    <td colSpan={5} className="py-12 text-center text-slate-400">
                      <div className="flex flex-col items-center justify-center gap-2">
                        <span className="h-6 w-6 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                        <span className="text-xs font-medium">
                          {locale === "vi" ? "Đang tải dữ liệu..." : "Loading..."}
                        </span>
                      </div>
                    </td>
                  </tr>
                ) : authors.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-12 text-center text-slate-400">
                      <div className="flex flex-col items-center justify-center gap-1.5">
                        <div className="flex h-10 w-10 items-center justify-center rounded-[5px] bg-slate-100/80 border border-slate-200/80 text-slate-400 mb-1">
                          <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z" />
                          </svg>
                        </div>
                        <span className="text-sm font-bold text-slate-700">
                          {t.common.noData}
                        </span>
                      </div>
                    </td>
                  </tr>
                ) : (
                  authors.map((author) => {
                    const pendingName = isPendingName(author.preferred_name, author.scopus_id);
                    return (
                    <tr key={author.id} className="transition-colors duration-300 hover:bg-slate-50/50">
                      <td
                        className={`border-r border-b border-slate-100 px-2.5 py-3.5 max-w-[200px] truncate ${pendingName ? "italic text-slate-400" : "font-medium text-slate-800"}`}
                        title={pendingName ? t.normalization.authorsTab.pendingNamePlaceholder : author.preferred_name}
                      >
                        {pendingName ? t.normalization.authorsTab.pendingNamePlaceholder : author.preferred_name}
                      </td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 font-medium text-slate-700">
                        {author.scopus_id}
                      </td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center text-slate-700 font-medium">
                        {formatCount(author.publication_count)}
                      </td>
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center">
                        {author.variant_count > 0 ? (
                          <span className="font-medium text-slate-700">
                            {author.variant_count}
                          </span>
                        ) : (
                          <span className="text-slate-300">-</span>
                        )}
                      </td>
                      <td className="sticky right-0 z-[1] w-44 border-l border-b border-slate-100 bg-white px-2.5 py-3.5 text-center">
                        <button
                          type="button"
                          onClick={() => void handleViewAuthorDetail(author)}
                          className={neutralDetailButtonClassName}
                        >
                          {t.normalization.authorsTab.actions.viewDetail}
                        </button>
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {/* Footer info & Pagination Controls (Visible even at total=0) */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/50 px-4 py-3 text-sm text-slate-500">
            <div className="flex items-center gap-3">
              <span>
                {locale === "vi" ? "Hiển thị" : "Showing"} <strong>{authors.length}</strong> {locale === "vi" ? "trong" : "of"} <strong>{authorTotal}</strong> {locale === "vi" ? "tác giả" : "authors"}
              </span>

              {/* Page Size Selector */}
              <div className="flex items-center gap-1.5 pl-2 border-l border-slate-200">
                <span className="text-slate-500">{locale === "vi" ? "Hiển thị:" : "Show:"}</span>
                <select
                  value={authorPageSize}
                  onChange={(e) => {
                    const newSize = Number(e.target.value);
                    setAuthorPageSize(newSize);
                    setAuthorPage(1);
                  }}
                  className="h-7 rounded-[5px] border border-slate-200 bg-white px-1.5 text-sm font-semibold text-slate-700 focus:border-[#3A5FC3] focus:outline-none cursor-pointer"
                >
                  <option value={10}>10 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={30}>30 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={50}>50 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={100}>100 / {locale === "vi" ? "trang" : "page"}</option>
                </select>
              </div>
            </div>

            <nav aria-label="Pagination" className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setAuthorPage((prev) => Math.max(1, prev - 1))}
                disabled={authorPage <= 1}
                className={buttonClass("secondary", "sm")}
              >
                {locale === "vi" ? "Trang trước" : "Previous"}
              </button>
              <span className="px-0.5 text-slate-400">{locale === "vi" ? "Trang" : "Page"}</span>
              <PageNumberInput
                value={authorPage}
                max={authorTotalPages}
                ariaLabel={locale === "vi" ? "Đến trang" : "Go to page"}
                className="h-8 w-14 rounded-[5px] border border-slate-200 bg-white px-2 text-center text-[11px] font-bold text-slate-700 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                onChange={setAuthorPage}
              />
              <span className="text-slate-400">/ <strong className="text-slate-600">{authorTotalPages}</strong></span>
              <button
                type="button"
                onClick={() => setAuthorPage((prev) => Math.min(authorTotalPages, prev + 1))}
                disabled={authorPage >= authorTotalPages}
                className={buttonClass("secondary", "sm")}
              >
                {locale === "vi" ? "Trang sau" : "Next"}
              </button>
            </nav>
          </div>
        </div>
      </section>

      {/* Author Detail Modal */}
      {authorDetailOpen && (
        <ModalPortal>
          <div
            className="fixed inset-x-0 top-16 bottom-0 md:left-[var(--app-sidebar-w)] z-50 flex items-center justify-center overflow-hidden bg-black/60 p-4 modal-backdrop-in transition-[left] duration-200 ease-out"
            onClick={() => {
              setAuthorDetailOpen(false);
              setSelectedAuthor(null);
            }}
          >
            <div
              className="flex h-full w-full max-w-none flex-col overflow-hidden rounded-card border border-blue-200 bg-white shadow-2xl modal-panel-in"
              onClick={(e) => e.stopPropagation()}
            >
              <header className="flex shrink-0 items-center justify-between border-b border-blue-100 bg-blue-50 px-5 py-4">
                <div className="flex items-center gap-2.5 min-w-0">
                  <h2 className="text-base font-bold text-[#2f4ea6] truncate">
                    {t.normalization.authorsTab.detail.title}
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setAuthorDetailOpen(false);
                    setSelectedAuthor(null);
                  }}
                  className="inline-flex shrink-0 items-center justify-center rounded-[5px] p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors cursor-pointer"
                >
                  <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </button>
              </header>

              <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
                {authorDetailLoading || !selectedAuthor ? (
                  <div className="flex min-h-40 items-center justify-center">
                    <div className="flex flex-col items-center gap-2 text-sm font-medium text-slate-400">
                      <span className="h-6 w-6 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                      <span>{locale === "vi" ? "Đang tải dữ liệu..." : "Loading..."}</span>
                    </div>
                  </div>
                ) : (
                <div className="space-y-4">
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-1">
                    <label className="text-sm font-medium uppercase text-slate-500">
                      {t.normalization.authorsTab.detail.preferredName}
                    </label>
                    {isPendingName(selectedAuthor.preferred_name, selectedAuthor.scopus_id) ? (
                      <p className="text-sm italic text-slate-400">
                        {t.normalization.authorsTab.pendingNamePlaceholder}
                      </p>
                    ) : (
                      <p className="font-bold text-slate-800 text-sm">{selectedAuthor.preferred_name}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <label className="text-sm font-medium uppercase text-slate-500">
                      {t.normalization.authorsTab.detail.scopusId}
                    </label>
                    <p className="text-sm font-semibold text-slate-600">{selectedAuthor.scopus_id}</p>
                  </div>
                </div>

                <div className="space-y-1">
                  <label className="text-sm font-medium uppercase text-slate-500">
                    {t.normalization.authorsTab.detail.nameVariants}
                  </label>
                  {selectedAuthor.variants.length === 0 ? (
                    <p className="text-xs text-slate-400 italic">
                      {t.normalization.authorsTab.detail.noVariants}
                    </p>
                  ) : (
                    <div className="space-y-1.5">
                      {selectedAuthor.variants.map((v) => (
                        <div key={v.id} className="flex items-start gap-2 rounded-[5px] border border-slate-100 bg-slate-50 px-3 py-2">
                          <span className={`mt-0.5 shrink-0 rounded-[5px] border bg-white px-1.5 py-0.5 text-xs font-bold ${
                            v.variant_type === "AUTHOR_FULL_NAME"
                              ? "border-[#3A5FC3] text-[#3A5FC3]"
                              : "border-slate-200 text-slate-700"
                          }`}>
                            {variantTypeLabel(v.variant_type, locale)}
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="text-sm font-semibold text-slate-700 truncate">{v.variant_name}</p>
                            <p className="text-sm text-slate-400 truncate">{v.variant_name_normalized}</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="space-y-1">
                  <label className="text-sm font-medium uppercase text-slate-500">
                    {t.normalization.authorsTab.detail.publicationCount}
                  </label>
                  <p className="text-sm font-bold text-slate-700">
                    {formatCount(selectedAuthor.publication_count)}
                  </p>
                </div>
                </div>
                )}
              </div>

              <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-slate-100 bg-white px-5 py-3">
                <button
                  type="button"
                  onClick={() => {
                    setAuthorDetailOpen(false);
                    setSelectedAuthor(null);
                  }}
                  className={buttonClass("secondary")}
                >
                  {t.common.close}
                </button>
              </footer>
            </div>
          </div>
        </ModalPortal>
      )}
    </div>
  );
}
