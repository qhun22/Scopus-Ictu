import { pickLang } from "../../utils/uiLocale";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { getApiErrorMessage } from "../../api/errors";
import { getPublicationByEid } from "../../api/publications";
import { PublicationDetailResponse } from "../../types/publication";
import { useAuth } from "../../contexts/AuthContext";
import NormalizationCompareCard from "./NormalizationCompareCard";
import PublicationSourceHistory from "./PublicationSourceHistory";
import { PublicationBibtex, PublicationSourceContent } from "./PublicationExploration";
import { useI18n } from "../../i18n";
import { AffiliationSummaryBar, AuthorAffiliationCell } from "./AuthorAffiliations";
import { EvidenceBasisCell, LinkStatusBadge, ReviewDecisionCell } from "./LinkEvidence";

const NULL_YEAR = (): string => pickLang("Chưa rõ", "Unknown");
const NULL_CITATION = (): string => pickLang("Chưa có dữ liệu", "No data");
const NULL_STRING = (): string => pickLang("Chưa cập nhật", "Not available");

export interface PublicationDetailBodyProps {
  eid: string;
  /** Called right before following an in-content link that navigates away
   * (e.g. "this author's other publications") — lets a modal host close
   * itself instead of leaving a stale dialog open over a changed page. */
  onNavigateAway?: () => void;
  /** Error-state "retry" trigger is always shown; this optionally renders an
   * extra action next to it (e.g. a modal's own "Back to list"). */
  errorActions?: React.ReactNode;
}

/**
 * Publication detail content: fetch-by-EID + metadata/authors/links/provenance
 * sections. Shared by the standalone `/publications/:eid` page and the
 * Publications list's "Chi tiết" modal — same data, same rendering, so the
 * two never drift apart.
 */
export default function PublicationDetailBody({ eid, onNavigateAway, errorActions }: PublicationDetailBodyProps) {
  const { locale, t } = useI18n();
  const { user } = useAuth();
  // Approved lecturer links and import provenance are ADMIN-only — everyone
  // else (guests, LECTURER, REVIEWER) gets the same academic-only view.
  const isAdmin = user?.role === "ADMIN";

  const [publication, setPublication] = useState<PublicationDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showAllProvenance, setShowAllProvenance] = useState(false);

  // ── Stale-request defenses: AbortController + monotonic generation ─────
  const abortRef = useRef<AbortController | null>(null);
  const genRef = useRef(0);

  const fetchDetail = useCallback(async () => {
    if (!eid) return;

    const currentGen = ++genRef.current;

    // Establish the complete loading state for THIS request BEFORE awaiting.
    setLoading(true);
    setError(null);

    // Abort any previous in-flight request and create a new controller.
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const data = await getPublicationByEid(eid, { signal: controller.signal });
      // Generation guard: only commit if THIS request is still current.
      if (currentGen !== genRef.current) return;
      setPublication(data);
    } catch (err) {
      // AbortError is silent — neither error nor state is updated.
      if ((err as Error).name === "AbortError") return;
      if (currentGen !== genRef.current) return;

      if (err instanceof ApiError && err.status === 404) {
        setError(
          locale === "vi"
            ? "Không tìm thấy công bố này."
            : "Publication not found.",
        );
      } else {
        setError(
          err instanceof ApiError
            ? getApiErrorMessage(err)
            : (locale === "vi"
              ? "Không thể tải thông tin công bố. Vui lòng thử lại."
              : "Unable to load publication details. Please try again."),
        );
      }
    } finally {
      // Only the CURRENT request clears its own loading flag. A stale
      // request's finally is a no-op, so loading can never stick.
      if (currentGen !== genRef.current) return;
      setLoading(false);
    }
  }, [eid, locale]);

  useEffect(() => {
    fetchDetail();
    // Cleanup on unmount or before the next effect run: abort in-flight.
    return () => {
      abortRef.current?.abort();
    };
  }, [fetchDetail]);

  // ── Display helpers ──────────────────────────────────────────────────────
  const fmtField = (v: string | null | undefined): string =>
    (v === null || v === undefined || v === "") ? NULL_STRING() : v;

  const fmtYear = (y: number | null | undefined): string =>
    (y === null || y === undefined) ? NULL_YEAR() : String(y);

  const fmtCitations = (c: number | null | undefined): string => {
    if (c === null || c === undefined) return NULL_CITATION();
    return String(c);
  };

  const fmtProvenanceDate = (iso: string): string => {
    try {
      return new Date(iso).toLocaleString("vi-VN", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return iso;
    }
  };

  // ── Labels ────────────────────────────────────────────────────────────────
  const sectionMeta = locale === "vi" ? "Thông tin công bố" : "Publication Metadata";
  const sectionAuthors = locale === "vi" ? "Danh sách tác giả Scopus" : "Scopus Authors";
  const sectionLinks = locale === "vi" ? "Liên kết giảng viên ICTU" : "ICTU Lecturer Links";
  const sectionProvenance = locale === "vi" ? "Nguồn dữ liệu & truy vết" : "Data Provenance";
  const loadingLabel = locale === "vi" ? "Đang tải dữ liệu..." : "Loading publication details...";
  const retryLabel = locale === "vi" ? "Thử lại" : "Retry";
  const colAuthorOrder = locale === "vi" ? "STT" : "#";
  const colScopusId = "Scopus ID";
  const colAffiliation = !user ? (locale === "vi" ? "Đơn vị" : "Affiliation") : locale === "vi" ? "Đơn vị theo tác giả & độ tin cậy" : "Author affiliation & confidence";
  const colName = locale === "vi" ? "Tên ưu tiên" : "Preferred Name";
  const colStaffCode = locale === "vi" ? "Mã cán bộ" : "Staff Code";
  const colDepartment = locale === "vi" ? "Khoa / Bộ môn" : "Faculty / Dept";
  const colFaculty = locale === "vi" ? "Khoa" : "Faculty";
  const colOrcid = "ORCID";
  const colFileName = locale === "vi" ? "Tên tệp" : "File Name";
  const colRowNum = locale === "vi" ? "Dòng" : "Row";
  const colImportedAt = locale === "vi" ? "Thời gian nhập" : "Imported At";
  const colSha256 = "SHA-256";

  const emptyAuthorsLabel = locale === "vi"
    ? "Không có dữ liệu tác giả."
    : "No author data available.";
  const emptyLinksLabel = locale === "vi"
    ? "Chưa có liên kết giảng viên được phê duyệt."
    : "No approved lecturer links yet.";
  const emptyProvenanceLabel = locale === "vi"
    ? "Không có dữ liệu truy vết."
    : "No provenance data available.";

  if (loading) {
    return (
      <div role="status" className="flex min-h-[calc(100dvh-11rem)] items-center justify-center">
        <div className="flex flex-col items-center gap-3 text-slate-400">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-slate-200 border-t-[#3A5FC3]" />
          <span className="text-sm">{loadingLabel}</span>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 py-16 text-center">
        <div className="rounded-full bg-rose-50 p-4">
          <svg className="h-10 w-10 text-rose-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5"
              d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
          </svg>
        </div>
        <div>
          <p className="text-sm font-semibold text-slate-700">{error}</p>
        </div>
        <div className="flex items-center gap-3">
          {errorActions}
          <button
            type="button"
            onClick={fetchDetail}
            className="rounded-[5px] bg-[#3A5FC3] px-4 py-2 text-sm font-bold text-white hover:bg-[#2f4ea6] transition-colors cursor-pointer"
          >
            {retryLabel}
          </button>
        </div>
      </div>
    );
  }

  if (!publication) return null;

  const {
    title, eid: pubEid, doi, year, source_title,
    volume, issue, art_no, page_start, page_end,
    cited_by_count, document_type, publication_stage, open_access_status,
    authors, approved_lecturer_links, provenance,
  } = publication;

  const provenanceToShow = showAllProvenance ? provenance : provenance.slice(0, 3);
  const hasMoreProvenance = provenance.length > 3;
  const normalizedDoi = (doi ?? "").trim()
    .replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)/i, "").trim().toLowerCase();
  const doiUrl = /^10\.\d{4,9}\/[^\s{}\\]+$/.test(normalizedDoi)
    ? `https://doi.org/${normalizedDoi.split("/").map(encodeURIComponent).join("/")}` : undefined;

  return (
    <div className="publication-detail-body min-w-0 space-y-5">
      {/* ── Section A: Canonical Metadata ─────────────────────────────── */}
      <section className="rounded-[5px] border border-slate-200/80 bg-white p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <h2 className="text-base font-bold text-slate-800">
            {sectionMeta}
          </h2>
          {user && doiUrl && (
            <a
              href={doiUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="shrink-0 text-sm font-medium text-[#3A5FC3] hover:underline"
            >
              {locale === "vi" ? "Xem bài gốc" : "View original"}
            </a>
          )}
        </div>

        <h3 className="mb-3 text-sm font-bold text-[#3A5FC3]">{fmtField(title)}</h3>

        <div className="grid grid-cols-1 gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <MetaItem label="EID" value={pubEid} />
          <MetaItem label="DOI" value={fmtField(doi)} href={doiUrl} />
          <MetaItem label={locale === "vi" ? "Năm xuất bản" : "Year"} value={fmtYear(year)} />
          <MetaItem label={locale === "vi" ? "Nguồn xuất bản" : "Source title"} value={fmtField(source_title)} />
          <MetaItem label={locale === "vi" ? "Tập" : "Volume"} value={fmtField(volume)} />
          <MetaItem label={locale === "vi" ? "Số tạp chí" : "Issue"} value={fmtField(issue)} />
          <MetaItem label={locale === "vi" ? "Số bài (Art. No.)" : "Article No."} value={fmtField(art_no)} />
          <MetaItem label={locale === "vi" ? "Trang đầu" : "Page Start"} value={fmtField(page_start)} />
          <MetaItem label={locale === "vi" ? "Trang cuối" : "Page End"} value={fmtField(page_end)} />
          <MetaItem
            label={locale === "vi" ? "Số lượt trích dẫn" : "Citation Count"}
            value={fmtCitations(cited_by_count)}
            highlight={cited_by_count !== null && cited_by_count !== undefined}
          />
          <MetaItem label={locale === "vi" ? "Loại tài liệu" : "Document Type"} value={fmtField(document_type)} />
          <MetaItem label={locale === "vi" ? "Giai đoạn xuất bản" : "Publication Stage"} value={fmtField(publication_stage)} />
          <MetaItem label={locale === "vi" ? "Tình trạng truy cập mở" : "Open Access Status"} value={fmtField(open_access_status)} />
        </div>
      </section>

      {/* ── Section B: Ordered Scopus Authors (always visible) ─────────── */}
      <PublicationSourceContent key={publication.eid} publication={publication} onNavigateAway={onNavigateAway} />
      <PublicationBibtex key={`bib-${publication.eid}`} publication={publication} />
      <section className="rounded-[5px] border border-slate-200/80 bg-white p-5 shadow-xs">
        <h2 className="mb-4 text-base font-bold text-slate-800 border-b border-slate-100 pb-3">
          {sectionAuthors}
        </h2>
        {!publication.author_list_complete && <p className="mb-3 text-sm text-amber-800">{t.publicationExploration.incomplete}</p>}

        {authors.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-400">{emptyAuthorsLabel}</p>
        ) : (
          <div className="relative overflow-x-auto">
            <AffiliationSummaryBar authors={authors} locale={locale} />
            {/* Phone: each author is one block (order, name, ID on a line, the unit below, full width).
                From md up it is the usual table. */}
            <table className="block w-full text-left text-sm xl:table">
              <thead className="hidden border-b border-slate-200/80 bg-slate-50 text-slate-600 xl:table-header-group">
                <tr>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">{colAuthorOrder}</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colName}</th>
                  <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{colScopusId}</th>
                  <th className="px-2.5 py-3.5 font-medium text-slate-700">{colAffiliation}</th>
                </tr>
              </thead>
              <tbody className="block xl:table-row-group">
                {authors.map((a) => (
                  <tr
                    key={`${a.scopus_id}-${a.author_order}`}
                    className="flex flex-wrap items-baseline gap-x-3 border-b border-slate-100 px-2.5 py-3 transition-colors duration-300 hover:bg-slate-50/50 xl:table-row xl:border-b-0 xl:p-0"
                  >
                    <td className="text-slate-500 xl:table-cell xl:border-b xl:border-r xl:border-slate-100 xl:px-2.5 xl:py-3.5 xl:text-center xl:align-top">{a.author_order}<span className="block text-xs">{t.publicationExploration.positionLabels[publication.author_positions?.[a.author_order] ?? "UNKNOWN"]}</span></td>
                    <td className="font-medium text-slate-800 xl:table-cell xl:border-b xl:border-r xl:border-slate-100 xl:px-2.5 xl:py-3.5 xl:align-top">
                      <Link
                        to={`/publications?scopus_id=${encodeURIComponent(a.scopus_id)}`}
                        onClick={onNavigateAway}
                        className="text-[#3A5FC3] hover:underline"
                        title={locale === "vi" ? "Xem các công bố của tác giả này" : "List this author's publications"}
                        data-testid="author-link"
                      >
                        {a.preferred_name}
                      </Link>
                    </td>
                    <td className="font-mono text-sm font-medium text-slate-500 whitespace-nowrap xl:table-cell xl:border-b xl:border-r xl:border-slate-100 xl:px-2.5 xl:py-3.5 xl:align-top">{a.scopus_id}</td>
                    <td className="mt-2 w-full basis-full xl:mt-0 xl:table-cell xl:w-auto xl:basis-auto xl:border-b xl:border-slate-100 xl:px-2.5 xl:py-3.5 xl:align-top">
                      <AuthorAffiliationCell author={a} locale={locale} isAdmin={isAdmin} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {isAdmin && (
        <>
      {/* ── Section C: Approved Lecturer Links — ADMIN only ─────────── */}
      <section className="rounded-[5px] border border-slate-200/80 bg-white p-5 shadow-xs">
        <h2 className="mb-4 text-base font-bold text-slate-800 border-b border-slate-100 pb-3">
          {sectionLinks}
        </h2>
        {approved_lecturer_links.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-400">{emptyLinksLabel}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-100 bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{colAuthorOrder}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{locale === "vi" ? "Họ tên giảng viên" : "Lecturer Name"}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{colStaffCode}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{colDepartment}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{colFaculty}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{colOrcid}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{colScopusId}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{locale === "vi" ? "Trạng thái liên kết" : "Link status"}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{locale === "vi" ? "Mức chứng cứ" : "Evidence level"}</th>
                  <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{locale === "vi" ? "Quyết định duyệt" : "Review decision"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-50">
                {approved_lecturer_links.map((link, idx) => (
                  <tr key={`link-${idx}-${link.author_order}-${link.scopus_id}`} className="hover:bg-slate-50/50 transition-colors">
                    <td className="px-3 py-2.5 text-center text-slate-500">{link.author_order}</td>
                    <td className="px-3 py-2.5 font-medium text-slate-800">{link.lecturer_id ? <Link to={`/lecturers?lecturer_id=${encodeURIComponent(link.lecturer_id)}`} onClick={onNavigateAway} title={t.publicationExploration.lecturerProfile} className="text-[#3A5FC3] hover:underline">{link.full_name}</Link> : link.full_name}</td>
                    <td className="px-3 py-2.5 text-slate-600">{fmtField(link.staff_code)}</td>
                    <td className="px-3 py-2.5 text-slate-700">{fmtField(link.department)}</td>
                    <td className="px-3 py-2.5 text-slate-700">{fmtField(link.faculty)}</td>
                    <td className="px-3 py-2.5 text-slate-500 text-sm">{fmtField(link.orcid)}</td>
                    <td className="px-3 py-2.5 text-slate-500">{link.scopus_id}</td>
                    <td className="px-3 py-2.5 align-top"><LinkStatusBadge locale={locale} /></td>
                    <td className="px-3 py-2.5 align-top"><EvidenceBasisCell basis={link.evidence_basis} locale={locale} /></td>
                    <td className="px-3 py-2.5 align-top">
                      <ReviewDecisionCell decision={link.review_decision} locale={locale} formatDate={fmtProvenanceDate} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {isAdmin && <PublicationSourceHistory eid={publication.eid} />}
      {user && <NormalizationCompareCard eid={publication.eid} locale={locale === "en" ? "en" : "vi"} />}
        </>
      )}

      {/* ── Section D: Safe Provenance — ADMIN only, not public/guest/lecturer facing ── */}
      {isAdmin && (
      <section className="rounded-[5px] border border-slate-200/80 bg-white p-5 shadow-xs">
        <h2 className="mb-4 text-base font-bold text-slate-800 border-b border-slate-100 pb-3">
          {sectionProvenance}
        </h2>

        {provenance.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-400">{emptyProvenanceLabel}</p>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-100 bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-3 py-2.5 text-left font-semibold whitespace-nowrap">{colFileName}</th>
                    <th className="px-3 py-2.5 text-center font-semibold whitespace-nowrap">{colRowNum}</th>
                    <th className="px-3 py-2.5 text-left font-semibold whitespace-nowrap">{colImportedAt}</th>
                    <th className="px-3 py-2.5 text-left font-semibold whitespace-nowrap">{colSha256}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-50">
                  {provenanceToShow.map((p, idx) => (
                    <tr key={`${p.file_name}-${p.row_number}-${idx}`} className="hover:bg-slate-50/50 transition-colors">
                      <td className="px-3 py-2.5 font-medium text-slate-800">{p.file_name}</td>
                      <td className="px-3 py-2.5 text-center text-slate-600">{p.row_number}</td>
                      <td className="px-3 py-2.5 text-slate-600 whitespace-nowrap">{fmtProvenanceDate(p.imported_at)}</td>
                      <td className="px-3 py-2.5 text-slate-500">
                        <span className="block max-w-[220px] truncate" title={p.file_sha256}>{p.file_sha256}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {hasMoreProvenance && (
              <div className="mt-3 text-center">
                <button
                  type="button"
                  onClick={() => setShowAllProvenance((v) => !v)}
                  className="inline-flex items-center gap-1.5 rounded-[5px] border border-slate-300 bg-white px-4 py-1.5 text-sm font-semibold text-slate-600 hover:border-[#3A5FC3] hover:text-[#3A5FC3] transition-colors cursor-pointer shadow-2xs"
                >
                  {showAllProvenance
                    ? (locale === "vi" ? "Thu gọn" : "Show less")
                    : `${locale === "vi" ? "Xem thêm" : "Show all"} (${provenance.length})`}
                </button>
              </div>
            )}
          </>
        )}
      </section>
      )}
    </div>
  );
}

// ── Small helper component ──────────────────────────────────────────────────
interface MetaItemProps {
  label: string;
  value: string;
  highlight?: boolean;
  /** When set, the value renders as an external link (e.g. the DOI resolver). */
  href?: string;
}

function MetaItem({ label, value, highlight, href }: MetaItemProps) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 [overflow-wrap:anywhere]">
      <span className="text-sm font-bold text-slate-800">{label}</span>
      {href ? (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className="text-sm font-medium text-[#3A5FC3] hover:underline break-all"
        >
          {value}
        </a>
      ) : (
        <span
          className={[
            "text-sm font-medium",
            highlight ? "text-emerald-700" : "text-slate-800",
          ].join(" ")}
        >
          {value}
        </span>
      )}
    </div>
  );
}
