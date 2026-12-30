import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { getDashboardCharts, getDashboardSummary } from "../../api/dashboard";
import { getApiErrorMessage } from "../../api/errors";
import { getSystemResetStatus, resetSystem, SystemResetStatus } from "../../api/system";
import Button from "../../components/ui/Button";
import TextConfirmModal from "../../components/common/TextConfirmModal";
import { useAuth } from "../../contexts/AuthContext";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n";
import {
  DashboardCharts,
  DashboardIdentityStatus,
  DashboardSummary,
} from "../../types/dashboard";
import { AuditListItem } from "../../types/audit";
import { formatTimestamp } from "../../utils/dateTime";
import { clearAllPendingImportCaches } from "../../utils/pendingImportCache";
import PublicationsByYearChart from "./charts/PublicationsByYearChart";
import DocumentTypeDonutChart from "./charts/DocumentTypeDonutChart";
import AffiliationCoverageChart from "./charts/AffiliationCoverageChart";


function ActorCell({
  item,
  userFallback,
  systemFallback,
}: {
  item: AuditListItem;
  userFallback: string;
  systemFallback: string;
}) {
  if (item.actor_type === "USER") {
    return <span>{item.actor_display_name ?? userFallback}</span>;
  }
  return (
    <span className="italic text-gray-500">{item.actor_service ?? systemFallback}</span>
  );
}

const IDENTITY_STATUSES: DashboardIdentityStatus[] = [
  "CANDIDATE",
  "APPROVED",
  "REJECTED",
  "REVOKED",
];

const IDENTITY_COLORS: Record<DashboardIdentityStatus, string> = {
  CANDIDATE: "bg-blue-50 border-blue-200 text-blue-700",
  APPROVED: "bg-green-50 border-green-200 text-green-700",
  REJECTED: "bg-red-50 border-red-200 text-red-700",
  REVOKED: "bg-gray-50 border-gray-200 text-gray-600",
};

const IDENTITY_LABEL_KEYS: Record<DashboardIdentityStatus, "identityCandidate" | "identityApproved" | "identityRejected" | "identityRevoked"> = {
  CANDIDATE: "identityCandidate",
  APPROVED: "identityApproved",
  REJECTED: "identityRejected",
  REVOKED: "identityRevoked",
};

export default function DashboardPage() {
  const { t, locale } = useI18n();
  const copy = t.dashboard;
  const { user } = useAuth();
  const toast = useToast();

  const isAdmin = user?.role === "ADMIN";
  const [showResetModal, setShowResetModal] = useState(false);
  const [isResetting, setIsResetting] = useState(false);
  const resetInFlightRef = useRef(false);
  const [resetStatus, setResetStatus] = useState<SystemResetStatus | null>(null);
  const [resetStatusLoading, setResetStatusLoading] = useState(false);
  const [resetStatusError, setResetStatusError] = useState<string | null>(null);

  // The button only exists when the server says the reset is enabled (SYSTEM_RESET_ENABLED);
  // the API refuses on its own when it is off.
  const loadResetStatus = useCallback(() => {
    if (!isAdmin) return Promise.resolve();
    setResetStatusLoading(true);
    setResetStatusError(null);
    return getSystemResetStatus()
      .then((data) => setResetStatus(data))
      .catch((err: unknown) => {
        setResetStatusError(getApiErrorMessage(err, copy.resetStatusError));
      })
      .finally(() => setResetStatusLoading(false));
  }, [isAdmin, copy.resetStatusError]);

  useEffect(() => {
    void loadResetStatus();
  }, [loadResetStatus]);

  const resetBlocked =
    resetStatusLoading ||
    !!resetStatusError ||
    !resetStatus?.enabled ||
    !resetStatus.backup_configured ||
    (resetStatus.running_jobs?.length ?? 0) > 0;

  const openResetModal = () => {
    setShowResetModal(true);
    void loadResetStatus(); // fresh counts every time the dialog opens
  };
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const [charts, setCharts] = useState<DashboardCharts | null>(null);
  const [chartsLoading, setChartsLoading] = useState(true);
  const [chartsError, setChartsError] = useState<string | null>(null);
  const chartsControllerRef = useRef<AbortController | null>(null);

  const fetchSummary = useCallback(() => {
    if (controllerRef.current) {
      controllerRef.current.abort();
    }
    const controller = new AbortController();
    controllerRef.current = controller;

    setLoading(true);
    setError(null);

    getDashboardSummary({ signal: controller.signal })
      .then((data) => {
        setSummary(data);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (err instanceof Error && err.name === "AbortError") return;
        setError(getApiErrorMessage(err, copy.loadError));
        setLoading(false);
      });
  }, [copy.loadError]);

  useEffect(() => {
    fetchSummary();
    return () => {
      controllerRef.current?.abort();
    };
  }, [fetchSummary]);

  const fetchCharts = useCallback(() => {
    if (chartsControllerRef.current) {
      chartsControllerRef.current.abort();
    }
    const controller = new AbortController();
    chartsControllerRef.current = controller;

    setChartsLoading(true);
    setChartsError(null);

    getDashboardCharts({ signal: controller.signal })
      .then((data) => {
        setCharts(data);
        setChartsLoading(false);
      })
      .catch((err: unknown) => {
        if (err instanceof Error && err.name === "AbortError") return;
        setChartsError(getApiErrorMessage(err, copy.loadError));
        setChartsLoading(false);
      });
  }, [copy.loadError]);

  useEffect(() => {
    fetchCharts();
    return () => {
      chartsControllerRef.current?.abort();
    };
  }, [fetchCharts]);

  const handleReset = async () => {
    if (resetInFlightRef.current) return; // double click / Enter while the request runs
    resetInFlightRef.current = true;
    setIsResetting(true);
    try {
      const result = await resetSystem(resetStatus?.confirmation_phrase ?? "RESET");
      // Reset wipes server data but not the browser's own caches (pending
      // import previews, confirmed-import ids) — clear those too so a stale
      // "Bất thường" preview from before the reset doesn't reappear.
      clearAllPendingImportCaches();
      setShowResetModal(false);
      toast.success(
        copy.resetSuccessTitle,
        `${copy.resetSuccessMessage} ${copy.resetBackupReference}: ${result.backup_reference}`,
      );
      fetchSummary();
      fetchCharts();
      void loadResetStatus();
    } catch (err) {
      toast.error(copy.resetErrorTitle, getApiErrorMessage(err, copy.resetErrorMessage));
      setShowResetModal(false);
      void loadResetStatus();
    } finally {
      resetInFlightRef.current = false;
      setIsResetting(false);
    }
  };

  return (
    <div className="app-page-container space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-gray-900">{copy.title}</h1>
        </div>
        <div className="page-action-group">
          <Button
            variant="secondary"
            fullWidth
            onClick={fetchSummary}
            loading={loading}
            icon={
              <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
            }
          >
            {copy.refresh}
          </Button>
          {isAdmin && resetStatus?.enabled && (
            <Button
              variant="danger"
              fullWidth
              onClick={openResetModal}
              disabled={isResetting}
            >
              {copy.resetSystem}
            </Button>
          )}
        </div>
      </div>

      {/* Error state */}
      {error && !loading && (
        <div className="rounded-[5px] border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {/* Loading skeleton */}
      {loading && !summary && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
            {Array.from({ length: 5 }).map((_, i) => (
              <div
                key={i}
                className="h-24 animate-pulse rounded-[5px] border border-gray-200 bg-gray-100"
              />
            ))}
          </div>
        </div>
      )}

      {summary && (
        <>
          {/* Summary cards — 5 main metrics */}
          <section>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
              <SummaryCard
                label={copy.totalPublications}
                value={summary.total_publications}
                href="/publications"
                hint={
                  summary.approved_ictu_publications !== undefined
                    ? copy.publicationsLinkedHint.replace("{count}", String(summary.approved_ictu_publications))
                    : undefined
                }
              />
              <SummaryCard
                label={copy.totalLecturers}
                value={summary.total_lecturers}
                href="/lecturers"
              />
              <SummaryCard
                label={copy.activeLecturers}
                value={summary.active_lecturers}
                hint={
                  summary.active_lecturers_with_approved_id !== undefined
                    ? copy.activeLecturersHint
                        .replace("{withId}", String(summary.active_lecturers_with_approved_id))
                        .replace("{multi}", String(summary.active_lecturers_multi_id ?? 0))
                    : undefined
                }
              />
              <SummaryCard
                label={copy.totalScopusAuthors}
                value={summary.total_scopus_authors}
                hint={
                  summary.scopus_authors_in_publications !== undefined
                    ? copy.scopusAuthorsHint.replace("{count}", String(summary.scopus_authors_in_publications))
                    : undefined
                }
              />
              <SummaryCard
                label={copy.pendingReviews}
                value={summary.pending_review_count}
                href="/reviews"
                highlight={summary.pending_review_count > 0}
              />
            </div>
          </section>

          {/* Identity link counts (lecturer_scopus_identities.status) — not the candidate review queue */}
          <section className="rounded-[5px] border border-gray-200 bg-white p-5 shadow-sm">
            <h2 className="text-base font-semibold text-gray-800">
              {copy.identityTitle}
            </h2>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {IDENTITY_STATUSES.map((status) => (
                <div
                  key={status}
                  className={`rounded-[5px] border px-4 py-3 ${IDENTITY_COLORS[status]}`}
                >
                  <div className="text-sm font-medium uppercase tracking-wide opacity-75">
                    {copy[IDENTITY_LABEL_KEYS[status]]}
                  </div>
                  <div className="mt-1 text-2xl font-bold">
                    {summary.identity_counts[status] ?? 0}
                  </div>
                </div>
              ))}
            </div>
            {summary.approved_identities_total !== undefined && (
              <p className="mt-3 text-xs text-gray-500">
                {copy.identityAllApproved.replace("{count}", String(summary.approved_identities_total))}
              </p>
            )}
          </section>

          {/* Charts — publications by year, document type mix, affiliation coverage */}
          <section className="rounded-[5px] border border-gray-200 bg-white p-5 shadow-sm">
            <h2 className="mb-4 text-base font-semibold text-gray-800">
              {copy.chartsTitle}
            </h2>

            {chartsLoading && !charts && (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <div className="h-64 animate-pulse rounded-[5px] bg-gray-100" />
                <div className="h-64 animate-pulse rounded-[5px] bg-gray-100" />
              </div>
            )}

            {chartsError && !chartsLoading && (
              <div className="flex flex-wrap items-center gap-3 rounded-[5px] border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                <span>{chartsError}</span>
                <Button variant="secondary" size="sm" onClick={fetchCharts}>
                  {copy.chartsRetry}
                </Button>
              </div>
            )}

            {charts && !chartsLoading && (
              <div className="space-y-6">
                <div className="grid grid-cols-1 items-stretch gap-6 lg:grid-cols-2">
                  {/* Document type breakdown */}
                  <div className="flex h-full flex-col">
                    <h3 className="mb-1 text-sm font-semibold text-slate-700">
                      {copy.documentTypeTitle}
                    </h3>
                    {charts.publications_by_document_type.length === 0 ? (
                      <div className="flex h-64 flex-col items-center justify-center gap-1.5 rounded-[5px] border border-dashed border-slate-200 text-center">
                        <p className="text-sm font-medium text-slate-500">
                          {copy.documentTypeEmptyTitle}
                        </p>
                      </div>
                    ) : (
                      <DocumentTypeDonutChart data={charts.publications_by_document_type} locale={locale} />
                    )}
                  </div>

                  {/* Affiliation coverage */}
                  <div className="flex h-full flex-col">
                    <h3 className="mb-1 text-sm font-semibold text-slate-700">
                      {copy.affiliationCoverageTitle}
                    </h3>
                    {charts.affiliation_coverage.total_author_positions === 0 ? (
                      <div className="flex h-64 flex-col items-center justify-center gap-1.5 rounded-[5px] border border-dashed border-slate-200 text-center">
                        <p className="text-sm font-medium text-slate-500">
                          {copy.affiliationCoverageEmptyTitle}
                        </p>
                        <p className="text-sm text-slate-400">
                          {copy.affiliationCoverageEmptySubtitle}
                        </p>
                      </div>
                    ) : (
                      <AffiliationCoverageChart data={charts.affiliation_coverage} locale={locale} />
                    )}
                  </div>
                </div>

                {/* Publications by year */}
                <div className="border-t border-gray-100 pt-5">
                  <h3 className="mb-1 text-sm font-semibold text-slate-700">
                    {copy.publicationsByYearTitle}
                  </h3>
                  {charts.publications_by_year.length === 0 ? (
                    <div className="flex h-64 flex-col items-center justify-center gap-1.5 rounded-[5px] border border-dashed border-slate-200 text-center">
                      <p className="text-sm font-medium text-slate-500">
                        {copy.publicationsByYearEmptyTitle}
                      </p>
                      <p className="text-sm text-slate-400">
                        {copy.publicationsByYearEmptySubtitle}
                      </p>
                    </div>
                  ) : (
                    <>
                      <PublicationsByYearChart data={charts.publications_by_year} locale={locale} fontSize={14} />
                      {charts.publications_total_without_year > 0 && (
                        <p className="mt-2 text-sm text-slate-400">
                          {charts.publications_total_without_year.toLocaleString(
                            locale === "vi" ? "vi-VN" : "en-US",
                          )}{" "}
                          {copy.publicationsWithoutYearNote}
                        </p>
                      )}
                    </>
                  )}
                </div>
              </div>
            )}
          </section>

          {/* Latest Scopus import */}
          <section className="rounded-[5px] border border-gray-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold text-gray-800">
                {copy.latestImportTitle}
              </h2>
              <Link
                to="/imports"
                className="text-sm text-blue-600 hover:underline"
              >
                {t.nav.imports}
              </Link>
            </div>
            {summary.latest_scopus_import === null ? (
              <div className="py-6 text-center">
                <p className="text-sm font-medium text-gray-600">{copy.noImportTitle}</p>
                <p className="mt-1 text-sm text-gray-400">{copy.noImportSubtitle}</p>
              </div>
            ) : (
              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-4">
                <div>
                  <dt className="font-medium text-gray-500">{copy.fileName}</dt>
                  <dd className="mt-0.5 break-all text-gray-900">
                    {summary.latest_scopus_import.file_name}
                  </dd>
                </div>
                <div>
                  <dt className="font-medium text-gray-500">{copy.totalRecords}</dt>
                  <dd className="mt-0.5 text-gray-900">
                    {summary.latest_scopus_import.total_records}
                  </dd>
                </div>
                <div>
                  <dt className="font-medium text-gray-500">{copy.validRecords}</dt>
                  <dd className="mt-0.5 text-green-700">
                    {summary.latest_scopus_import.valid_records}
                  </dd>
                </div>
                <div>
                  <dt className="font-medium text-gray-500">{copy.invalidRecords}</dt>
                  <dd className="mt-0.5 text-red-600">
                    {summary.latest_scopus_import.invalid_records}
                  </dd>
                </div>
                <div>
                  <dt className="font-medium text-gray-500">{copy.createdAt}</dt>
                  <dd className="mt-0.5 text-gray-900">
                    {formatTimestamp(summary.latest_scopus_import.created_at)}
                  </dd>
                </div>
                <div>
                  <dt className="font-medium text-gray-500">{copy.updatedAt}</dt>
                  <dd className="mt-0.5 text-gray-900">
                    {formatTimestamp(summary.latest_scopus_import.updated_at)}
                  </dd>
                </div>
              </dl>
            )}
          </section>

          {/* Recent audit actions */}
          <section className="rounded-[5px] border border-gray-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold text-gray-800">
                {copy.recentAuditTitle}
              </h2>
              <Link
                to="/audit-logs"
                className="text-sm text-blue-600 hover:underline"
              >
                {copy.viewAuditLogs}
              </Link>
            </div>
            {summary.recent_audit_actions.length === 0 ? (
              <div className="py-6 text-center">
                <p className="text-sm font-medium text-gray-600">{copy.noRecentAudit}</p>
                <p className="mt-1 text-sm text-gray-400">{copy.noRecentAuditSubtitle}</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-200 text-left text-sm font-medium uppercase tracking-wide text-gray-500">
                      <th className="pb-2 pr-4">{copy.time}</th>
                      <th className="pb-2 pr-4">{copy.entityType}</th>
                      <th className="pb-2 pr-4">{copy.action}</th>
                      <th className="pb-2 pr-4">{copy.actor}</th>
                      <th className="pb-2">{copy.reason}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {summary.recent_audit_actions.map((item) => (
                      <tr key={item.id} className="align-top">
                        <td className="py-2 pr-4 whitespace-nowrap text-gray-500">
                          {formatTimestamp(item.created_at)}
                        </td>
                        <td className="py-2 pr-4 text-gray-700">
                          {copy.entityLabels[item.entity_type] ?? item.entity_type}
                        </td>
                        <td className="py-2 pr-4 text-gray-700">
                          {copy.actionLabels[item.action] ?? item.action}
                        </td>
                        <td className="py-2 pr-4">
                          <ActorCell
                            item={item}
                            userFallback={copy.userFallback}
                            systemFallback={copy.systemFallback}
                          />
                        </td>
                        <td className="py-2 text-gray-500">
                          {item.reason ?? copy.noReason}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}

      <TextConfirmModal
        open={showResetModal}
        title={copy.resetModalTitle}
        subtitle={copy.resetModalSubtitle}
        description={copy.resetModalDescription}
        confirmWord={resetStatus?.confirmation_phrase ?? "RESET"}
        confirmLabel={copy.resetModalConfirmLabel}
        cancelLabel={copy.resetModalCancelLabel}
        loading={isResetting}
        confirmDisabled={resetBlocked}
        onConfirm={handleReset}
        onCancel={() => { if (!isResetting) setShowResetModal(false); }}
      >
        <ResetScope
          status={resetStatus}
          loading={resetStatusLoading}
          error={resetStatusError}
          copy={copy}
          locale={locale}
        />
      </TextConfirmModal>
    </div>
  );
}

function ResetScope({
  status,
  loading,
  error,
  copy,
  locale,
}: {
  status: SystemResetStatus | null;
  loading: boolean;
  error: string | null;
  copy: ReturnType<typeof useI18n>["t"]["dashboard"];
  locale: string;
}) {
  if (error) {
    return <p className="rounded-control border border-red-200 bg-red-50 px-3 py-2 text-[13px] text-red-700">{error}</p>;
  }
  if (loading && !status?.will_delete) {
    return (
      <p className="flex items-center gap-2 text-[13px] text-gray-500">
        <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-gray-300 border-t-gray-600" />
        {copy.resetScopeLoading}
      </p>
    );
  }
  if (!status?.will_delete || !status.will_keep) return null;
  const fmt = (n: number) => n.toLocaleString(locale === "vi" ? "vi-VN" : "en-US");
  const rows: [string, number][] = [
    [copy.resetScopePublications, status.will_delete.publications],
    [copy.resetScopeLecturers, status.will_delete.lecturers],
    [copy.resetScopeActiveLecturers, status.will_delete.active_lecturers],
    [copy.resetScopeScopusAuthors, status.will_delete.scopus_authors],
    [copy.resetScopePendingCandidates, status.will_delete.pending_candidates],
    [copy.resetScopeIdentityLinks, status.will_delete.identity_links],
    [copy.resetScopeImports, status.will_delete.scopus_imports],
    [copy.resetScopeLecturerAccounts, status.will_delete.lecturer_accounts],
  ];
  const running = status.running_jobs ?? [];
  return (
    <div className="space-y-2">
      <p className="text-[13px] font-semibold text-gray-800">{copy.resetScopeDeleteTitle}</p>
      <table className="w-full text-[13px]">
        <tbody>
          {rows.map(([label, value]) => (
            <tr key={label} className="border-b border-gray-100 last:border-0">
              <td className="py-1 text-gray-600">{label}</td>
              <td className="py-1 text-right font-semibold tabular-nums text-gray-900">{fmt(value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[13px] text-gray-600">
        {copy.resetScopeKeep
          .replace("{admins}", fmt(status.will_keep.admin_accounts))
          .replace("{reviewers}", fmt(status.will_keep.reviewer_accounts))}
      </p>
      <p className="text-[13px] text-gray-600">{copy.resetScopeBackupNote}</p>
      {!status.backup_configured && (
        <p className="rounded-control border border-red-200 bg-red-50 px-3 py-2 text-[13px] text-red-700">
          {copy.resetBackupNotConfigured}
        </p>
      )}
      {running.length > 0 && (
        <div className="space-y-1 rounded-control border border-amber-200 bg-amber-50 px-3 py-2 text-[13px] text-amber-800">
          <p>{copy.resetJobsRunning.replace("{count}", fmt(running.length))}</p>
          <ul className="list-disc space-y-0.5 pl-5">
            {running.map((job) => (
              <li key={`${job.kind}-${job.id}`}>
                {jobKindLabel(job.kind, copy)} · {job.status}
                {job.stale && <span className="font-semibold"> · {copy.resetJobStale}</span>}
              </li>
            ))}
          </ul>
          {running.some((job) => job.stale) && <p>{copy.resetJobsStaleHelp}</p>}
        </div>
      )}
    </div>
  );
}

function jobKindLabel(kind: string, copy: ReturnType<typeof useI18n>["t"]["dashboard"]): string {
  const labels: Record<string, string> = {
    scopus_import: copy.resetJobKindImport,
    publication_normalization: copy.resetJobKindPublicationNormalization,
    author_normalization: copy.resetJobKindAuthorNormalization,
    candidate_generation: copy.resetJobKindCandidateGeneration,
    affiliation_enrichment: copy.resetJobKindAffiliationEnrichment,
  };
  return labels[kind] ?? kind;
}

function SummaryCard({
  label,
  value,
  href,
  highlight,
  hint,
}: {
  label: string;
  value: number;
  href?: string;
  highlight?: boolean;
  /** Short scope note under the value (what is and is not counted). */
  hint?: string;
}) {
  /* Figma 9:25 Stat Card: r10 (rounded-card), p20 (p-5), value 28px */
  const inner = (
    <div
      className={`h-full rounded-card border p-5 shadow-sm transition ${
        highlight
          ? "border-amber-300 bg-amber-50"
          : "border-gray-200 bg-white hover:border-blue-200 hover:bg-blue-50"
      }`}
    >
      <div className="text-sm font-medium text-gray-500">{label}</div>
      <div
        className={`mt-1 text-[28px] font-bold leading-none ${
          highlight ? "text-amber-700" : "text-gray-900"
        }`}
      >
        {value}
      </div>
      {hint && <div className="mt-2 text-xs leading-snug text-gray-500">{hint}</div>}
    </div>
  );

  if (href) {
    return (
      <Link to={href} className="block h-full">
        {inner}
      </Link>
    );
  }
  return inner;
}
