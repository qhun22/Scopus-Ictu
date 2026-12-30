import { Link } from "react-router-dom";
import type { MergeIdView } from "../../api/lecturers";
import { useI18n } from "../../i18n";

export const reviewLinkClass = "text-[#3A5FC3] underline underline-offset-2";

/** Approved ownership never conceals proposals for a different person. */
export default function ScopusIdentityReviewLinks({ id }: { id: MergeIdView }) {
  const { t } = useI18n();
  const c = t.scopusReconciliation;
  const statuses: Record<string, string> = {
    PENDING: t.approvalQueue.statusPending, ACCEPTED: t.approvalQueue.statusAccepted,
    REJECTED: t.approvalQueue.statusRejected, SUPERSEDED: t.approvalQueue.statusSuperseded,
  };
  return <div className="my-1 space-y-1 text-xs" data-testid="id-review-context">
    {id.has_identity_conflict && <div className="rounded-[5px] border border-rose-200 p-2 text-rose-700" data-testid="identity-conflict">
      <p className="font-semibold">{c.conflict}</p><p>{c.conflictHint}</p>
    </div>}
    <div className="flex flex-wrap gap-x-3 gap-y-1">
      <Link className={reviewLinkClass} target="_blank" rel="noopener noreferrer" to={`/publications?scopus_id=${encodeURIComponent(id.scopus_id)}`}>{c.publications}</Link>
      {(id.approved_profiles ?? []).map((profile) => <Link key={profile.lecturer_id} className={reviewLinkClass} target="_blank" rel="noopener noreferrer"
        to={`/lecturers?lecturer_id=${encodeURIComponent(profile.lecturer_id)}`}>{c.profile}: {profile.full_name}</Link>)}
      {(id.review_candidates ?? []).map((candidate) => <Link key={candidate.candidate_id} className={reviewLinkClass} target="_blank" rel="noopener noreferrer"
        to={`/reviews?candidate_id=${encodeURIComponent(candidate.candidate_id)}&status=${encodeURIComponent(candidate.status)}&q=${encodeURIComponent(id.scopus_id)}`}>
        {c.evidence}: {candidate.full_name} ({statuses[candidate.status] ?? candidate.status})
      </Link>)}
    </div>
  </div>;
}
