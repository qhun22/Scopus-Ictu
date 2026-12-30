import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getImportPublicationChanges, type ImportPublicationChanges as Changes } from "../../api/publications";
import { getApiErrorMessage } from "../../api/errors";
import { useI18n } from "../../i18n";
import { buttonClass } from "../../components/ui/Button";
import LoadingState from "../../components/ui/LoadingState";

export default function ImportPublicationChanges({ importId }: { importId: string }) {
  const { t } = useI18n();
  const c = t.publicationSourceHistory;
  const [data, setData] = useState<Changes | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => { setOffset(0); }, [importId]);
  useEffect(() => {
    const controller = new AbortController();
    setData(null); setError("");
    getImportPublicationChanges(importId, offset, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setData(result); })
      .catch((err) => { if (!controller.signal.aborted) setError(getApiErrorMessage(err, c.error)); });
    return () => controller.abort();
  }, [importId, offset, c.error]);
  return <section className="min-w-0 rounded-[5px] border border-slate-200 bg-white p-4" data-testid="import-publication-changes">
    <h3 className="mb-2 text-base font-bold">{c.importResults}</h3>
    <p className="mb-3 text-xs text-slate-500">{c.importResultsHint}</p>
    {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
    {!data && !error && <LoadingState label={c.loading} className="py-6" />}
    {data && !data.available && <p className="text-sm text-amber-700">{c.noLedger}</p>}
    {data?.available && <>
      {!data.complete && <p className="mb-2 text-sm text-amber-700">{c.partial}</p>}
      <div className="mb-3 flex flex-wrap gap-2 text-xs">
        {Object.entries(data.counts).map(([key, count]) => <span key={key} className="rounded-[5px] border border-slate-200 p-2">
          {c.outcomes[key] ?? key}: {count}
        </span>)}
      </div>
      <div className="max-w-full overflow-x-auto">
        <table className="w-full min-w-[550px] text-left text-xs"><thead className="bg-slate-50"><tr>
          {[c.row, c.publication, c.status, c.fieldsChanged].map((heading) => <th key={heading} className="p-2">{heading}</th>)}
        </tr></thead><tbody className="divide-y divide-slate-100">
          {data.items.map((item) => <tr key={item.raw_record_id}>
            <td className="p-2">{item.row_number}{item.intra_duplicate && <p>{c.duplicate}</p>}</td>
            <td className="p-2">{item.eid ? <Link className="text-[#3A5FC3] underline" target="_blank" rel="noopener noreferrer"
              to={"/publications/" + encodeURIComponent(item.eid) + "?source_raw_id=" + encodeURIComponent(item.raw_record_id)}>
              {item.eid}
            </Link> : c.empty}</td>
            <td className="p-2">{c.outcomes[item.outcome] ?? item.outcome}</td>
            <td className="p-2">{item.changed_fields.map((f) => c.fields[f] ?? f).join(", ") || c.statuses.SAME}</td>
          </tr>)}
        </tbody></table>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" className={buttonClass("secondary", "sm")} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - data.limit))}>{c.previous}</button>
        <span className="text-xs">{Math.min(offset + 1, data.total)}–{Math.min(offset + data.items.length, data.total)} / {data.total}</span>
        <button type="button" className={buttonClass("secondary", "sm")} disabled={offset + data.limit >= data.total} onClick={() => setOffset(offset + data.limit)}>{c.next}</button>
      </div>
    </>}
  </section>;
}
