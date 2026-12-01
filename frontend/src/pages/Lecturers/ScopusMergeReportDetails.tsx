import type { ScopusMergeListItem } from "../../api/lecturers";
import { useI18n } from "../../i18n";

/** Render backend decisions; eligibility and warning rules live in the service. */
export default function ScopusMergeReportDetails({ report }: { report: ScopusMergeListItem }) {
  const { t } = useI18n();
  const copy = t.scopusMergeReport;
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
    </div>
  );
}
