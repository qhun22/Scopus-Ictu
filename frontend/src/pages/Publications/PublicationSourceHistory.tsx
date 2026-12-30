import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { getPublicationSourceVersions, type PublicationSourceVersions } from "../../api/publications";
import { getApiErrorMessage } from "../../api/errors";
import { buttonClass } from "../../components/ui/Button";
import { useI18n } from "../../i18n";
import LoadingState from "../../components/ui/LoadingState";

/** Immutable source observations; never replaces canonical metadata. */
export default function PublicationSourceHistory({ eid }: { eid: string }) {
  const { t, locale } = useI18n();
  const c = t.publicationSourceHistory;
  const fieldLabels = { ...c.fields,
    author_keywords: t.publicationExploration.authorKeywords,
    index_keywords: t.publicationExploration.indexKeywords,
    abstract: t.publicationExploration.abstract,
  } as Record<string, string>;
  const [searchParams] = useSearchParams();
  const selectedRawId = searchParams.get("source_raw_id");
  const [data, setData] = useState<PublicationSourceVersions | null>(null);
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const activeRequest = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    activeRequest.current?.abort(); activeRequest.current = controller;
    const requestId = ++generation.current;
    setData(null); setBefore(""); setAfter(""); setBusy(true); setError("");
    const load = async () => {
      let result = await getPublicationSourceVersions(eid, undefined, { signal: controller.signal });
      if (selectedRawId) {
        const selected = result.versions.find((v) => v.raw_id === selectedRawId);
        if (selected) {
          const preceding = result.versions.filter((v) => v.import_id !== selected.import_id &&
            new Date(v.imported_at).getTime() < new Date(selected.imported_at).getTime());
          const previous = preceding[preceding.length - 1];
          result = previous ? await getPublicationSourceVersions(eid,
            { before_raw_id: previous.raw_id, after_raw_id: selected.raw_id }, { signal: controller.signal })
            : { ...result, comparison: null };
          if (!controller.signal.aborted && requestId === generation.current) setAfter(selected.raw_id);
        } else result = { ...result, comparison: null };
      }
      return result;
    };
    load().then((result) => {
        if (controller.signal.aborted || requestId !== generation.current) return;
        setData(result);
        setBefore(result.comparison?.before_raw_id ?? "");
        if (result.comparison) setAfter(result.comparison.after_raw_id);
      })
      .catch((err) => { if (!controller.signal.aborted) setError(getApiErrorMessage(err, c.error)); })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => { controller.abort(); activeRequest.current?.abort(); generation.current++; };
  }, [eid, c.error, selectedRawId]);
  const compare = async () => {
    activeRequest.current?.abort();
    const controller = new AbortController(); activeRequest.current = controller;
    const requestId = ++generation.current;
    setBusy(true); setError("");
    try {
      const result = await getPublicationSourceVersions(eid,
        { before_raw_id: before, after_raw_id: after }, { signal: controller.signal });
      if (requestId === generation.current && !controller.signal.aborted) setData(result);
    }
    catch (err) { if (!controller.signal.aborted && requestId === generation.current) setError(getApiErrorMessage(err, c.error)); }
    finally { if (!controller.signal.aborted && requestId === generation.current) setBusy(false); }
  };
  const edit = (side: "before" | "after", value: string) => {
    if (side === "before") setBefore(value); else setAfter(value);
    setData((old) => old ? { ...old, comparison: null } : null);
  };
  const date = (value: string) => new Date(value).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB");
  const label = (v: PublicationSourceVersions["versions"][number]) =>
    v.file_name + " · " + c.row + " " + v.row_number + " · " + date(v.imported_at);
  const value = (text: string | null, present = true) =>
    text === null ? <span className="text-slate-400">{present ? c.empty : c.absent}</span> : text;
  return <section className="min-w-0 rounded-[5px] border border-slate-200 bg-white p-4 shadow-xs" data-testid="source-history">
    <h2 className="mb-2 text-base font-bold text-slate-800">{c.title}</h2>
    <p className="mb-3 text-sm text-slate-600">{c.description}</p>
    <p className="mb-3 text-xs text-slate-500">{c.retention}</p>
    {error && <p className="my-2 text-sm text-rose-700" role="alert">{error}</p>}
    {busy && <LoadingState label={c.loading} className="py-6" />}
    {data && <>
      <details className="mb-3 text-xs text-slate-600">
        <summary className="cursor-pointer font-semibold">{c.sources} ({data.versions.length})</summary>
        <ul className="mt-2 space-y-2">
          {data.versions.map((v) => <li key={v.raw_id} className="break-words rounded-[5px] bg-slate-50 p-2">
            <p>{label(v)}</p><p>{c.outcomes[v.outcome] ?? v.outcome}</p>
            <p className="break-all">{c.importId}: {v.import_id} · {c.hash}: {v.row_hash}</p>
          </li>)}
        </ul>
      </details>
      {!data.comparison_available && <p className="text-sm text-amber-700">{c.insufficient}</p>}
      {data.comparison_available && <>
        <div className="mb-3 grid gap-3 md:grid-cols-2">
          {(["before", "after"] as const).map((side) => <label key={side} className="min-w-0 text-sm font-semibold text-slate-700">
            {side === "before" ? c.before : c.after}
            <select aria-label={side === "before" ? c.before : c.after}
              className="mt-1 block w-full min-w-0 rounded-[5px] border border-slate-300 bg-white p-2 text-xs"
              disabled={busy} value={side === "before" ? before : after} onChange={(e) => edit(side, e.target.value)}>
              <option value="">{c.choose}</option>
              {data.versions.map((v) => <option key={v.raw_id} value={v.raw_id}>{label(v)}</option>)}
            </select>
          </label>)}
        </div>
        <button className={buttonClass("secondary", "md")} type="button" onClick={compare}
          disabled={busy || !before || !after || before === after}>{c.compare}</button>
        {!data.comparison && <p className="my-2 text-sm text-slate-500">{c.choosePair}</p>}
      </>}
      {data.comparison && <>
        <p className="my-3 font-semibold text-sm">{c.outcomes[data.comparison.outcome] ?? data.comparison.outcome}</p>
        {data.comparison.same_import && <p className="mb-2 text-sm text-amber-700">{c.sameImport}</p>}
        {data.comparison.author_list_changed && <p className="mb-2 rounded-[5px] border border-amber-200 p-2 text-sm text-amber-800">{c.authorWarning}</p>}
        <p className="mb-2 text-xs text-slate-500">{c.normalizedHint}</p>
        <div className="max-w-full overflow-x-auto">
          <table className="w-full min-w-[650px] table-fixed text-left text-xs" data-testid="source-version-fields">
            <thead className="border-b border-slate-200 bg-slate-50"><tr>
              {[c.field, c.beforeValue, c.afterValue, c.canonical, c.status].map((heading) => <th key={heading} className="p-2">{heading}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {data.comparison.fields.map((f) => <tr key={f.field} className={["CHANGED", "ADDED", "REMOVED"].includes(f.status) ? "bg-amber-50" : ""}>
                <td className="p-2 align-top font-semibold">{fieldLabels[f.field] ?? f.field}</td>
                <td className="break-words p-2 align-top whitespace-pre-wrap">{value(f.before, f.before_present)}</td>
                <td className="break-words p-2 align-top whitespace-pre-wrap">{value(f.after, f.after_present)}</td>
                <td className="break-words p-2 align-top whitespace-pre-wrap">{f.canonical_supported ? value(f.canonical) : c.notCanonical}</td>
                <td className="p-2 align-top font-semibold">{c.statuses[f.status] ?? f.status}</td>
              </tr>)}
            </tbody>
          </table>
        </div>
      </>}
    </>}
  </section>;
}
