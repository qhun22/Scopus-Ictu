import { apiDelete, apiDownload, apiGet, apiPost, apiPut, type ApiRequestOptions } from "./client";

export interface LecturerAccount {
  user_id: string;
  email: string;
  role: string;
  is_active: boolean;
  version: number;
  avatar_url: string | null;
  // Real login-method facts — independent, not exclusive: an account can have
  // a real password, be Google-linked, both, or (briefly, pre-Google) neither.
  has_password: boolean;
  google_linked: boolean;
}

export interface LecturerStats {
  total_lecturers: number;
  account_linked: number;
  account_not_linked: number;
  account_locked: number;
  warning_count: number;
  manually_added?: number;
  active_lecturers?: number;
  inactive_lecturers?: number;
  missing_email?: number;
}

export interface LecturerUser {
  id: string;
  email: string;
  display_name: string;
  role: string;
  lecturer_id: string | null;
  staff_code: string | null;
  academic_rank: string | null;
  academic_degree: string | null;
  position: string | null;
  department: string | null;
  faculty: string | null;
  orcid: string | null;
  is_active: boolean;
  version: number;
  created_at?: string;
  updated_at?: string;
  has_warning?: boolean;
  warning_reason?: string | null;
  avatar_url?: string | null;
  has_password?: boolean;
  google_linked?: boolean;
}

export interface LecturerForm {
  full_name: string;
  email: string;
  password?: string;
  // staff_code is OPTIONAL: blank/omitted -> stored as NULL on the server.
  staff_code: string | null;
  role: string;
  academic_degree: string;
  // Dropped from the "Add lecturer" form: specialization replaces it there.
  // Still a real column used elsewhere (Search, Profile, …), so kept optional
  // here rather than removed, in case a future create flow wants it again.
  department?: string | null;
  academic_rank?: string | null;
  position?: string | null;
  specialization?: string | null;
  gender?: string | null;
  date_of_birth?: string | null;
  phone?: string | null;
}

export interface LecturerUpdatePayload {
  version: number;
  full_name?: string;
  email?: string;
  // staff_code update contract:
  //   * non-empty string -> trim & set
  //   * null              -> clear to NULL
  //   * undefined         -> unchanged (field omitted)
  staff_code?: string | null;
  role?: string;
  academic_degree?: string | null;
  academic_rank?: string | null;
  position?: string | null;
  faculty?: string | null;
  department?: string | null;
  orcid?: string | null;
  specialization?: string | null;
  gender?: string | null;
  date_of_birth?: string | null;
  phone?: string | null;
  grant_account?: boolean;
  password?: string;
}

export interface LecturerMasterItem {
  id: string;
  full_name: string;
  full_name_normalized: string;
  staff_code: string | null;
  institutional_email: string | null;
  academic_degree: string | null;
  academic_rank: string | null;
  position: string | null;
  faculty: string | null;
  department: string | null;
  orcid: string | null;
  specialization: string | null;
  gender: string | null;
  date_of_birth: string | null;
  phone: string | null;
  profile_url: string | null;
  is_active: boolean;
  has_user_account: boolean;
  has_warning?: boolean;
  warning_reason?: string | null;
  manually_added?: boolean;
  merged_into_id?: string | null;
  merged_into_name?: string | null;
  merged_into_email?: string | null;
  account: LecturerAccount | null;
  version: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface LecturerMasterResponse {
  items: LecturerMasterItem[];
  total: number;
  page: number;
  page_size: number;
  stats: LecturerStats;
}

export interface LecturerMasterQuery {
  page?: number;
  page_size?: number;
  search?: string;
  faculty?: string;
  department?: string;
}

export async function getLecturers(
  query: LecturerMasterQuery = {},
): Promise<LecturerMasterResponse> {
  const params = new URLSearchParams();
  if (query.page) params.set("page", String(query.page));
  if (query.page_size) params.set("page_size", String(query.page_size));
  if (query.search) params.set("search", query.search);
  if (query.faculty) params.set("faculty", query.faculty);
  if (query.department) params.set("department", query.department);
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return apiGet<LecturerMasterResponse>(`/api/v1/lecturers${suffix}`);
}

export async function getLecturerMaster(
  query: LecturerMasterQuery = {},
): Promise<LecturerMasterResponse> {
  return getLecturers(query);
}

export async function createLecturer(payload: LecturerForm): Promise<LecturerUser> {
  return apiPost<LecturerUser, LecturerForm>("/api/v1/lecturers", payload);
}

export async function updateLecturer(
  id: string,
  payload: LecturerUpdatePayload,
): Promise<LecturerUser> {
  return apiPut<LecturerUser, LecturerUpdatePayload>(`/api/v1/lecturers/${id}`, payload);
}

export interface LecturerMergePayload {
  primary_email: string;
  reason: string;
  version: number;
}

export interface LecturerMergeResult {
  duplicate_id: string;
  primary_id: string;
  primary_name: string;
  primary_email: string | null;
  rejected_candidates: number;
  orcid_moved: boolean;
}

/** Merge this (duplicate) profile into the kept profile with `primary_email`. */
export async function mergeLecturer(
  id: string,
  payload: LecturerMergePayload,
): Promise<LecturerMergeResult> {
  return apiPost<LecturerMergeResult, LecturerMergePayload>(`/api/v1/lecturers/${id}/merge`, payload);
}

export async function deleteLecturer(id: string): Promise<{ message: string }> {
  return apiDelete(`/api/v1/lecturers/${id}`);
}

export async function exportLecturersJson(
  options: ApiRequestOptions = {},
): Promise<{ blob: Blob; filename: string; recordCount: number }> {
  const { blob, filename } = await apiDownload("/api/v1/lecturers/export", options);

  let recordCount = 0;
  try {
    const text = await blob.text();
    const parsed = JSON.parse(text) as {
      dataset?: { record_count?: number };
      lecturers?: unknown[];
    };
    recordCount = parsed?.dataset?.record_count ?? parsed?.lecturers?.length ?? 0;
  } catch {
    // ignore
  }

  return { blob, filename, recordCount };
}

export interface ScopusMergeListItem {
  lecturer_id: string;
  full_name: string;
  email: string | null;
  faculty: string | null;
  /** Legacy deterministic most-papers ID; never use as a confirmed primary. */
  keep_scopus_id: string;
  chosen_primary_scopus_id: string | null;
  confirmed_primary_scopus_id: string | null;
  suggested_primary_scopus_id: string | null;
  has_max_publication_tie: boolean;
  ready_for_scopus: boolean;
  warning_codes: string[];
  ids: { scopus_id: string; publication_count: number }[];
  /** Legacy sum of per-ID counts; overlaps are possible. */
  total_publications: number;
  publication_count_sum: number;
  distinct_publication_count: number;
  pending_scopus_ids: string[];
  conflicting_scopus_ids: string[];
  line: string;
  note: string;
}

export interface ScopusMergeList {
  total: number;
  items: ScopusMergeListItem[];
  ready_total: number;
  needs_review_total: number;
  text_scope: "READY_FOR_SCOPUS";
  /** Only confirmed-primary groups without warnings, in the existing simple TXT format. */
  text: string;
}

export function getScopusMergeList(options: ApiRequestOptions = {}): Promise<ScopusMergeList> {
  return apiGet<ScopusMergeList>("/api/v1/lecturers/scopus-merge-list", options);
}

export function downloadScopusMergeList(
  format: "csv" | "txt",
  options: ApiRequestOptions = {},
): Promise<{ blob: Blob; filename: string }> {
  return apiDownload(`/api/v1/lecturers/scopus-merge-list?format=${format}`, options);
}

export interface MergeIdView {
  scopus_id: string;
  publication_count: number;
  preferred_name: string | null;
  in_data: boolean;
  approved_for: string[];
  pending_for: string[];
  approved_profiles: { lecturer_id: string; full_name: string; is_active: boolean }[];
  review_candidates: { candidate_id: string; lecturer_id: string; full_name: string; is_active: boolean; status: string }[];
  has_identity_conflict: boolean;
}

/** One ID on the simple compare screen. Read-only; acting on it uses the review endpoints. */
export interface MergeIdRow {
  scopus_id: string;
  /** LINKED: approved for this lecturer · MISSING: not linked (ADMIN may accept) ·
   * OTHER: approved for another lecturer · DECIDED: an earlier review decision stands. */
  state: "LINKED" | "MISSING" | "OTHER" | "DECIDED";
  publication_count: number;
  listed_count: number | null;
  in_list: boolean;
  in_data: boolean;
  identity_id: string | null;
  pending: boolean;
  decided_status: string | null;
  owners: string[];
  candidate_id: string | null;
  candidate_version: number | null;
}

export interface MergeIdRows {
  id_rows: MergeIdRow[];
  primary_scopus_id: string | null;
  suggested_primary_scopus_id: string | null;
}

export interface MergeComparePerson extends MergeIdRows {
  name: string;
  email: string | null;
  lecturer: { id: string; full_name: string; email: string | null; is_active: boolean } | null;
  matched_by: string;
  verdict: string;
  matched_ids: MergeIdView[];
  new_ids: MergeIdView[];
  unlinked_ids: MergeIdView[];
  pending_ids: MergeIdView[];
  merge_report: ScopusMergeListItem | null;
  review_note: string;
  line: string;
}

export interface MergeCompareResult {
  scope_counts: {
    reference_people: number; system_only: number; compared_people: number;
    inactive_reference: number; unresolved_reference: number;
    active_merge_groups: number; ready_groups: number; needs_review_groups: number;
  };
  id_context: MergeIdView[];
  people: MergeComparePerson[];
  scopus_ids: (MergeIdView & { name: string; verdict: string })[];
  /** Internal review groups not mentioned in the pasted list. */
  system_only: (ScopusMergeListItem & MergeIdRows & {
    lecturer: { id: string; full_name: string; email: string | null; faculty: string | null };
    verdict: string;
  })[];
  summary: Record<string, number>;
  parsed_lines: number;
  text_scope: "INTERNAL_REVIEW";
  /** Annotated INTERNAL review text including unverified external claims; never send to Scopus. */
  text: string;
}

export function compareScopusMergeList(text: string, options: ApiRequestOptions = {}): Promise<MergeCompareResult> {
  return apiPost<MergeCompareResult, { text: string }>("/api/v1/lecturers/scopus-merge-list/compare", { text }, options);
}
