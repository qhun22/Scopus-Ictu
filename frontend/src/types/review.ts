/** Types exposed by the M2.7B human-review API. */

export type CandidateStatus = "PENDING" | "ACCEPTED" | "REJECTED" | "SUPERSEDED";
export type ReviewAction = "ACCEPT" | "REJECT";
export type EvidenceCategory = "publication-supported" | "name-only";
export type AmbiguityFilter = "ambiguous" | "unique";

export interface ReviewLecturerSummary {
  id: string;
  full_name: string;
  /** Shown under the name so lecturers who share a full name can be told apart. */
  email?: string | null;
  faculty?: string | null;
  department?: string | null;
  academic_degree?: string | null;
}

export interface ReviewAuthorSummary {
  id: string;
  scopus_id: string;
  preferred_name: string;
}

/** Degree of fit with its grounds: an aid for the reviewer, never a decision or a probability. */
export interface ReviewFit {
  level: "HIGH" | "MEDIUM" | "LOW" | "INSUFFICIENT";
  reasons: string[];
  ictu_affiliation_papers: number;
}

export interface ReviewQueueItem {
  candidate_id: string;
  candidate_status: CandidateStatus;
  candidate_version: number;
  current_observation_id: string;
  lecturer: ReviewLecturerSummary;
  scopus_author: ReviewAuthorSummary;
  name_evidence_count: number;
  publication_evidence_count: number;
  publication_support_count: number;
  candidate_count_for_lecturer: number;
  is_ambiguous: boolean;
  /** Number of candidate roots proposing the SAME Scopus Author ID (any lecturer). */
  candidate_count_for_scopus_author?: number;
  is_shared_scopus_author?: boolean;
  /** Another lecturer (active or not) has the same name as Scopus prints it. */
  homonym_group_size?: number;
  is_homonym_group?: boolean;
  fit?: ReviewFit | null;
  created_at: string;
  updated_at: string;
  last_seen_at: string;
}

export type ReviewQueueState =
  | "NO_LECTURERS"
  | "NO_CANDIDATE_RUN"
  | "RUN_WITHOUT_CANDIDATES"
  | "HAS_CANDIDATES";

/** Why the queue is (or is not) empty; read-only counters, no candidate data. */
export interface ReviewContext {
  state: ReviewQueueState;
  lecturers_total: number;
  publications_total: number;
  scopus_authors_total: number;
  completed_generation_runs: number;
  candidates_by_status: Record<string, number>;
}

export interface ReviewQueueResponse {
  items: ReviewQueueItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface ReviewObservation {
  observation_id: string;
  generation_run_id: string;
  generation_run_rule_set_version: string;
  observed_at: string;
  observation_hash: string;
}

export interface ReviewNameEvidence {
  evidence_id: string;
  evidence_kind: "NAME";
  rule_id: string;
  rule_version: string;
  lecturer_source_value: string | null;
  lecturer_comparison_value: string | null;
  scopus_surface_type: string | null;
  scopus_surface_value: string | null;
  scopus_comparison_value: string | null;
  source_refs: unknown[];
  evidence_fingerprint: string;
}

export interface ReviewPublicationEvidence {
  evidence_id: string;
  evidence_kind: "PUBLICATION";
  rule_id: string;
  rule_version: string;
  reconciliation: "DOI_EXACT" | "TITLE_EXACT" | null;
  known_publication_id: string | null;
  lecturer_source_snapshot_id: string | null;
  canonical_publication_id: string | null;
  title: string | null;
  doi: string | null;
  eid: string | null;
  candidate_scopus_author_id: string | null;
  lecturer_source?: { source_system: string; url: string | null } | null;
  scopus_author_order?: number | null;
  source_refs: unknown[];
  evidence_fingerprint: string;
}

export interface ReviewOtherCandidate {
  candidate_id: string;
  candidate_status: CandidateStatus;
  candidate_version: number;
  scopus_author: ReviewAuthorSummary;
}

export interface ReviewCandidateDetail {
  candidate_id: string;
  candidate_status: CandidateStatus;
  candidate_version: number;
  created_at: string;
  updated_at: string;
  last_seen_at: string;
  lecturer: ReviewLecturerSummary & {
    repository_profile_url: string | null;
    academic_degree: string | null;
    academic_rank: string | null;
  };
  scopus_author: ReviewAuthorSummary & { name_variants: string[] };
  current_observation: ReviewObservation;
  name_evidence: ReviewNameEvidence[];
  publication_evidence: ReviewPublicationEvidence[];
  fit?: ReviewFit | null;
  ambiguity: {
    candidate_count_for_lecturer: number;
    is_ambiguous: boolean;
    candidate_count_for_scopus_author?: number;
    is_shared_scopus_author?: boolean;
    other_candidates: ReviewOtherCandidate[];
  };
  /** Server-computed (D-2). Optional so an older backend without it still works; the server re-checks on submit. */
  review_policy?: ReviewDecisionPolicy;
  homonym?: ReviewHomonymContext;
}

export type ReviewReasonTrigger =
  | "NAME_EVIDENCE_ONLY"
  | "SHARED_SCOPUS_AUTHOR"
  | "MULTIPLE_CANDIDATES_FOR_LECTURER"
  | "HOMONYM_GROUP"
  | "REACCEPT_AFTER_REVOCATION"
  | "MANUAL_ASSIGNMENT";

export type IdentityBasisKind = "ORCID_MATCH" | "EMAIL_ON_PUBLICATION" | "LECTURER_CONFIRMATION";

export interface IdentityBasisInput {
  kind: IdentityBasisKind;
  reference: string;
}

export interface ReviewHomonymMember {
  lecturer_id: string;
  full_name: string;
  email: string | null;
  faculty: string | null;
  department: string | null;
  is_active: boolean;
  has_orcid: boolean;
  approved_scopus_ids: string[];
}

export interface ReviewHomonymContext {
  is_homonym_group: boolean;
  group_size: number;
  namesakes: ReviewHomonymMember[];
  lecturer_has_orcid: boolean;
  lecturer_has_email: boolean;
}

export interface ReviewDecisionPolicy {
  accept_reason_required: boolean;
  accept_reason_triggers: ReviewReasonTrigger[];
  reject_reason_required: boolean;
  identity_basis_required?: boolean;
  identity_basis_kinds?: IdentityBasisKind[];
}

export type ReviewDecisionRequest =
  | {
      observation_id: string;
      candidate_version: number;
      action: "ACCEPT";
      reason?: string;
      identity_basis?: IdentityBasisInput;
    }
  | {
      observation_id: string;
      candidate_version: number;
      action: "REJECT";
      reason: string;
    };

// --- Review History (C2-A3) ---

export type ReviewHistoryAction = "ACCEPT" | "REJECT" | "REOPEN";
export type ReviewHistoryStatus = "PENDING" | "ACCEPTED" | "REJECTED" | "SUPERSEDED";

export interface ReviewHistoryItem {
  id: string;
  action: ReviewHistoryAction;
  from_status: ReviewHistoryStatus;
  to_status: ReviewHistoryStatus;
  reason: string | null;
  created_at: string;
  // Non-null: DB contract guarantees reviewer, lecturer, scopus_author projections
  reviewer_display_name: string;
  lecturer_full_name: string;
  lecturer_staff_code: string | null;
  scopus_author_scopus_id: string;
  scopus_author_preferred_name: string;
  /** "REVOKE" when a REOPEN row revoked an approved identity. */
  compensation?: string | null;
}

export interface ReviewHistoryResponse {
  items: ReviewHistoryItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface ReviewHistoryQueryParams {
  page: number;
  page_size: number;
  action?: ReviewHistoryAction;
  date_from?: string;
  date_to?: string;
}

export interface ReviewDecisionResponse {
  review_id: string;
  candidate_id: string;
  observation_id: string;
  action: ReviewAction;
  candidate_status: "ACCEPTED" | "REJECTED";
  candidate_version: number;
  resulting_identity_id: string | null;
  idempotent: boolean;
}

export interface ReviewRevocationRequest {
  candidate_version: number;
  reason: string;
}

export interface ReviewRevocationResponse {
  review_id: string;
  candidate_id: string;
  candidate_status: "PENDING";
  candidate_version: number;
  revoked_identity_id: string;
  identity_status: "REVOKED";
}

export interface ReopenRejectedRequest {
  candidate_version: number;
  reason: string;
}

export interface ReopenRejectedResponse {
  review_id: string;
  candidate_id: string;
  candidate_status: "PENDING";
  candidate_version: number;
}

export interface ReviewGroupItem {
  candidate_id: string;
  observation_id: string;
  candidate_version: number;
}

export interface ReviewGroupAcceptRequest {
  items: ReviewGroupItem[];
  reason: string;
  primary_candidate_id: string | null;
}

export interface ReviewGroupAcceptedItem {
  candidate_id: string;
  review_id: string;
  resulting_identity_id: string;
  candidate_version: number;
}

export interface ReviewGroupAcceptResponse {
  lecturer_id: string;
  accepted: ReviewGroupAcceptedItem[];
  primary_identity_id: string | null;
}
