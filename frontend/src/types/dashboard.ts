// Safe read-only types for the dashboard summary API — C2-A4/A5.

import type { AuditListItem } from "./audit";

export type DashboardIdentityStatus = "CANDIDATE" | "APPROVED" | "REJECTED" | "REVOKED";

export type DashboardImportStatus =
  | "RECEIVED"
  | "PARSING"
  | "VALIDATED"
  | "STAGED"
  | "APPLIED"
  | "FAILED"
  | "CANCELLED";

export interface DashboardLatestImport {
  file_name: string;
  status: DashboardImportStatus;
  total_records: number;
  valid_records: number;
  invalid_records: number;
  created_at: string;
  updated_at: string;
}

export interface DashboardSummary {
  total_publications: number;
  total_lecturers: number;
  active_lecturers: number;
  total_scopus_authors: number;
  scopus_authors_in_publications?: number;
  approved_identities_total?: number;
  active_lecturers_with_approved_id?: number;
  active_lecturers_multi_id?: number;
  approved_ictu_publications?: number;
  identity_counts: Record<DashboardIdentityStatus, number>;
  pending_review_count: number;
  latest_scopus_import: DashboardLatestImport | null;
  recent_audit_actions: AuditListItem[];
}

export interface PublicationsByYearItem {
  year: number;
  count: number;
}

export interface PublicationsByDocumentTypeItem {
  document_type: string;
  count: number;
}

export type AffiliationLinkStatus = "VERIFIED" | "CORROBORATED" | "UNRESOLVED";

export interface AffiliationCoverage {
  total_author_positions: number;
  positions_with_affiliation: number;
  positions_without_affiliation: number;
  by_link_status: Record<AffiliationLinkStatus, number>;
}

export interface DashboardCharts {
  publications_total_with_year: number;
  publications_total_without_year: number;
  publications_by_year: PublicationsByYearItem[];
  publications_by_document_type: PublicationsByDocumentTypeItem[];
  affiliation_coverage: AffiliationCoverage;
}
