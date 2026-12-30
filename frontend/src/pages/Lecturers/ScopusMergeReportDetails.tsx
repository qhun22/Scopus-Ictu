import type { ScopusMergeListItem } from "../../api/lecturers";
import { useI18n } from "../../i18n";
import { Link } from "react-router-dom";
import { reviewLinkClass } from "./ScopusIdentityReviewLinks";

/** Render backend decisions; eligibility and warning rules live in the service. */
export default function ScopusMergeReportDetails({ report }: { report: ScopusMergeListItem }) {
  const { t } = useI18n();
  const copy = t.scopusMergeReport;
  const c = t.scopusReconciliation;
  return (
    <div className="space-y-2 text-xs">
      <div className="space-y-1">
        {report.ids.map((id) => (
          <div key={id.scopus_id}>
            <span className="font-mono font-semibold">{id.scopus_id} ({id.publication_count})</span>
            <span className="ml-2 text-slate-600">
              {id.scopus_id === report.confirmed_primary_scopus_id
                ? copy.confirmed
                : id.scopus_id === report.suggested_primary_scopus_id ? copy.suggested : copy.secondary}
            </span>
          </div>
        ))}
      </div>
      <p className="text-slate-600">
        {copy.distinctTotal}: {report.distinct_publication_count}
        {" · "}{copy.sumTotal}: {report.publication_count_sum}
      </p>
      <p className={report.ready_for_scopus ? "font-semibold text-emerald-700" : "font-semibold text-amber-700"}>
        {report.ready_for_scopus ? copy.ready : copy.needsReview}
      </p>
      <ul className="space-y-1 text-amber-700">
        {report.warning_codes.map((code) => (
          <li key={code}>{copy.warnings[code as keyof typeof copy.warnings] ?? report.note}</li>
        ))}
      </ul>
      {report.pending_scopus_ids.length > 0 && (
        <p className="text-amber-700">{copy.pendingIds}: {report.pending_scopus_ids.join(", ")}</p>
      )}
      {(report.conflicting_scopus_ids ?? []).length > 0 && <div className="space-y-1 text-rose-700">
        <p>{copy.conflictingIds}: {report.conflicting_scopus_ids.join(", ")}</p>
        {report.conflicting_scopus_ids.map((id) => <Link key={id} className={reviewLinkClass}
          target="_blank" rel="noopener noreferrer" to={`/reviews?q=${encodeURIComponent(id)}`}>
          {c.queue}: {id}
        </Link>)}
      </div>}
      {report.warning_codes.length > 0 && <div className="space-y-1 text-slate-600">
        <p className="font-semibold">{c.next}</p>
        <ul>{report.warning_codes.map((code) => c.steps[code] && <li key={code}>{c.steps[code]}</li>)}</ul>
      </div>}
      <div className="flex flex-wrap gap-3">
        <Link className={reviewLinkClass} target="_blank" rel="noopener noreferrer" to={`/lecturers?lecturer_id=${encodeURIComponent(report.lecturer_id)}`}>{c.profile}</Link>
        <Link className={reviewLinkClass} target="_blank" rel="noopener noreferrer" to={`/reviews?q=${encodeURIComponent(report.email || report.full_name)}`}>{c.queue}</Link>
      </div>
    </div>
  );
}
