import { apiDelete, apiGet, apiPost, apiPostForm } from "./client";

export type ImportStatus =
  | "RECEIVED"
  | "PARSING"
  | "VALIDATED"
  | "STAGED"
  | "APPLIED"
  | "FAILED"
  | "CANCELLED"
  | "SUPERSEDED"
  | "IMPORTED";

export interface NormalizationData {
  status: "NORMALIZING" | "COMPLETED" | "CANCELLED" | "FAILED";
  total_records: number;
  progress_percent: number;
  canonical_new: number;
  canonical_existing: number;
  canonical_metadata_changed: number;
  canonical_failed: number;
  canonical_processed: number;
  canonical_intra_duplicate: number;
}

export interface LecturerImportSummaryData {
  created?: number;
  updated?: number;
  unchanged?: number;
  conflicts?: number;
  warnings?: number;
  dataset_name?: string;
  schema_version?: string;
  cancelled_before_import?: boolean;
  accounts_created?: number;
  accounts_skipped?: number;
  account_warnings?: Array<{
    record_full_name: string | null;
    matched_by?: string;
    existing_id?: string | null;
    existing_full_name?: string | null;
    existing_email?: string | null;
    blocking?: boolean;
    reason: string;
  }>;
}

export interface AuthorNormalizationSummary {
  status: "NORMALIZING" | "COMPLETED" | "FAILED";
  raw_records_processed: number;
  raw_records_failed: number;
  author_occurrences: number;
  unique_authors_seen: number;
  authors_created: number;
  authors_existing: number;
  publication_author_links_created: number;
  publication_author_links_existing: number;
  variants_created: number;
  variants_existing: number;
  conflicts: number;
  errors?: Array<{
    row_number?: number;
    code?: string;
    message?: string;
    [key: string]: unknown;
  }>;
}

export interface ImportNormalizationSummary {
  status?: NormalizationData["status"];
  authors?: AuthorNormalizationSummary | null;
  [key: string]: unknown;
}

export interface ScopusImport {
  id: string;
  type?: "SCOPUS" | "LECTURERS";
  file_name: string;
  status: ImportStatus;
  total_records: number;
  imported_records: number;
  failed_records: number;
  processed_records: number;
  progress_percent: number;
  duplicate_candidates: number;
  /** An earlier import holds the very same file content: allowed, but flagged "abnormal". */
  duplicate_of?: { import_id: string; file_name: string; imported_at: string } | null;
  // Server-side "Xác nhận nhập" (POST /imports/{id}/confirm); `confirmed` is also true
  // once the batch was normalized or applied.
  confirmed_at?: string | null;
  confirmed?: boolean;
  row_errors: Array<{ row_number?: number; code?: string; message?: string }>;
  error_summary: Record<string, unknown> | null;
  normalization: NormalizationData | null;
  version: number;
  created_at: string;
  updated_at: string;
  started_at: string;
  finished_at: string | null;
  duration_seconds: number;
  is_terminal: boolean;
  performed_by: string | null;
  can_delete?: boolean;
  // M2.6A follow-up: truthful import usage state.
  in_use?: boolean;
  archived?: boolean;
  usage?: {
    publication_source_links: number;
    author_variant_links: number;
  };
  scopus_summary?: Record<string, unknown> | null;
  lecturer_summary?: LecturerImportSummaryData | null;
  // M2.6B: nested author normalization counters
  normalization_summary?: ImportNormalizationSummary | null;
}

export interface UnifiedImportStats {
  total_imports: number;
  success_count: number;
  processing_count: number;
  failed_count: number;
}

export interface ImportHistoryResponse {
  items: ScopusImport[];
  stats?: UnifiedImportStats | null;
}

export interface ImportConfig {
  supported_extensions: string[];
  max_bytes: number;
}

export function getImportConfig(): Promise<ImportConfig> {
  return apiGet<ImportConfig>("/api/v1/imports/config");
}

export function getImportHistory(
  includeArchived = false,
): Promise<ImportHistoryResponse> {
  const query = includeArchived ? "?include_archived=true" : "";
  return apiGet<ImportHistoryResponse>(`/api/v1/imports${query}`);
}

export interface ImportPrerequisites {
  lecturer_count: number;
  scopus_import_ready: boolean;
}

/** The school's lecturer data must exist before a Scopus CSV can be imported. */
export function getImportPrerequisites(): Promise<ImportPrerequisites> {
  return apiGet<ImportPrerequisites>("/api/v1/imports/prerequisites");
}

export function getImportDetail(id: string): Promise<ScopusImport> {
  return apiGet<ScopusImport>(`/api/v1/imports/${id}`);
}

export function uploadScopusCsv(file: File, allowDuplicate = false): Promise<ScopusImport> {
  const form = new FormData();
  form.append("file", file, file.name);
  const suffix = allowDuplicate ? "?allow_duplicate=true" : "";
  return apiPostForm<ScopusImport>(`/api/v1/imports/scopus${suffix}`, form);
}

export function cancelImport(id: string): Promise<ScopusImport> {
  return apiPost<ScopusImport>(`/api/v1/imports/${id}/cancel`);
}

export function confirmImport(id: string): Promise<ScopusImport> {
  return apiPost<ScopusImport>(`/api/v1/imports/${id}/confirm`);
}

export function deleteImport(id: string): Promise<{ message: string; id: string }> {
  return apiDelete<{ message: string; id: string }>(`/api/v1/imports/${id}`);
}

export function rollbackLecturerImport(id: string): Promise<{ message: string; id: string }> {
  return apiPost<{ message: string; id: string }>(`/api/v1/imports/${id}/rollback`);
}

export function normalizeImport(id: string): Promise<ScopusImport> {
  return apiPost<ScopusImport>(`/api/v1/imports/${id}/normalize`);
}

export function archiveImport(id: string): Promise<ScopusImport> {
  return apiPost<ScopusImport>(`/api/v1/imports/${id}/archive`);
}

export function restoreImportHistory(id: string): Promise<ScopusImport> {
  return apiPost<ScopusImport>(`/api/v1/imports/${id}/restore-history`);
}

// Legacy key: "Xác nhận nhập" used to live only in this browser. Kept so that
// syncLegacyConfirmations can send those confirmations to the server once.
export const CONFIRMED_IMPORTS_KEY = "scopus-ictu.confirmed-imports";

/** Ids of Scopus imports the server reports as confirmed. */
export function confirmedImportIdsOf(items: ScopusImport[]): string[] {
  return items.filter((item) => item.confirmed).map((item) => item.id);
}

/**
 * One-time migration: confirmations made before they were stored on the server sit in
 * this browser's localStorage. Send the still-staged ones to the server, then drop the
 * key. Returns true when anything was confirmed (caller reloads the list).
 */
export async function syncLegacyConfirmations(items: ScopusImport[]): Promise<boolean> {
  let ids: string[] = [];
  try {
    const raw = localStorage.getItem(CONFIRMED_IMPORTS_KEY);
    ids = raw ? JSON.parse(raw) : [];
  } catch {
    return false;
  }
  if (!Array.isArray(ids) || ids.length === 0) return false;
  const pending = items.filter(
    (item) => item.type !== "LECTURERS" && item.status === "STAGED" && !item.confirmed && ids.includes(item.id),
  );
  const results = await Promise.allSettled(pending.map((item) => confirmImport(item.id)));
  try {
    localStorage.removeItem(CONFIRMED_IMPORTS_KEY);
  } catch {
    // nothing else to do
  }
  return results.some((result) => result.status === "fulfilled");
}

export function isImportConfirmed(item: ScopusImport, confirmedIds?: string[]): boolean {
  if (item.type === "LECTURERS") return true;
  // If normalization already ran or import was applied, it is definitely confirmed/active
  if (item.normalization || item.normalization_summary || item.status === "APPLIED") {
    return true;
  }
  // Staged imports must be explicitly confirmed by admin (stored on the server)
  if (item.status === "STAGED") {
    return Boolean(item.confirmed) || (confirmedIds ?? []).includes(item.id);
  }
  // Any other status without normalization (RECEIVED, PARSING, VALIDATED, CANCELLED, FAILED) is not confirmed/ready
  return false;
}

/**
 * True once a NEWER, confirmed, still-valid (not cancelled) Scopus import
 * with identical file content exists for `item`. Computed client-side from the
 * full item list and each item's server-side `confirmed` flag. Never true for an import whose data is still actually in use
 * (in_use): that data is real, not a stale duplicate, regardless of a newer
 * re-upload.
 */
export function isSupersededByNewerConfirmedDuplicate(
  item: ScopusImport,
  allItems: ScopusImport[],
  confirmedIds?: string[],
): boolean {
  if (item.type === "LECTURERS" || item.in_use) return false;
  const ids = confirmedIds ?? confirmedImportIdsOf(allItems);
  return allItems.some((other) => {
    if (other.id === item.id || other.type === "LECTURERS") return false;
    if (other.duplicate_of?.import_id !== item.id) return false;
    if (other.status === "CANCELLED") return false;
    return isImportConfirmed(other, ids);
  });
}
