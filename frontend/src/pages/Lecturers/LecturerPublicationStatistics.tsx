import { useEffect, useState } from "react";
import { apiGet } from "../../api/client";
import { useI18n } from "../../i18n";
import type { LecturerPublicationsResponse } from "../../types/lecturerScopus";
import type { ExplorationStatistics } from "../../types/publication";
import { PublicationStatistics } from "../Publications/PublicationExploration";

/** Uses the existing ADMIN-only projection endpoint; no candidate IDs or raw joins in UI. */
export default function LecturerPublicationStatistics({ lecturerId }: { lecturerId: string }) {
  const { t } = useI18n();
  const [value, setValue] = useState<ExplorationStatistics | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setValue(null); setError(false);
    apiGet<LecturerPublicationsResponse>(`/api/v1/lecturers/${encodeURIComponent(lecturerId)}/scopus/publications?page_size=1`, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setValue(data.aggregates.exploration_statistics ?? null); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [lecturerId]);
  return <details className="mt-3"><summary className="cursor-pointer text-sm font-semibold text-[#3A5FC3]">{t.publicationExploration.statistics}</summary>
    {error ? <p role="alert" className="text-sm text-rose-700">{t.myPublications.loadError}</p> : <PublicationStatistics value={value} />}
  </details>;
}
