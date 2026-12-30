import { apiGet, apiPost, ApiRequestOptions } from "./client";

export interface SystemResetJob {
  kind:
    | "scopus_import"
    | "publication_normalization"
    | "author_normalization"
    | "candidate_generation"
    | "affiliation_enrichment"
    | string;
  id: string;
  status: string;
  updated_at: string | null;
  /** Not updated for 6+ hours. Still blocks the reset: not proven to have stopped. */
  stale: boolean;
}

export interface SystemResetStatus {
  enabled: boolean;
  confirmation_phrase?: string;
  will_delete?: {
    publications: number;
    lecturers: number;
    active_lecturers: number;
    scopus_authors: number;
    pending_candidates: number;
    identity_links: number;
    scopus_imports: number;
    lecturer_accounts: number;
  };
  will_keep?: {
    admin_accounts: number;
    reviewer_accounts: number;
  };
  running_jobs?: SystemResetJob[];
  stale_jobs?: SystemResetJob[];
  backup_configured?: boolean;
}

export interface SystemResetResponse {
  status: string;
  message: string;
  reset_id: string;
  performed_at: string;
  backup_reference: string;
  backup_file: string;
  backup_sha256: string;
  deleted_rows: Record<string, number>;
  kept_accounts: number;
}

export function getSystemResetStatus(options: ApiRequestOptions = {}): Promise<SystemResetStatus> {
  return apiGet<SystemResetStatus>("/api/v1/system/reset/status", options);
}

export function resetSystem(
  confirmation: string,
  options: ApiRequestOptions = {},
): Promise<SystemResetResponse> {
  return apiPost<SystemResetResponse, { confirmation: string }>(
    "/api/v1/system/reset",
    { confirmation },
    options,
  );
}
