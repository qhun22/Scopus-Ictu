import { useEffect, useState } from "react";
import { getApiErrorMessage } from "../../api/errors";
import { downloadScopusMergeList, getScopusMergeList, type ScopusMergeList } from "../../api/lecturers";
import ModalPortal from "../../components/common/ModalPortal";
import { buttonClass } from "../../components/ui/Button";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n";
import ScopusMergeCompare from "./ScopusMergeCompare";
import ScopusMergeReportDetails from "./ScopusMergeReportDetails";
import LoadingState from "../../components/ui/LoadingState";

/**
 * Full internal review, with a separate confirmed-only submission TXT/clipboard.
 */
export default function ScopusMergeListModal({ locale, onClose }: { locale: string; onClose: () => void }) {
  const { t } = useI18n();
  const copy = t.scopusMergeReport;
  const toast = useToast();
  const [data, setData] = useState<ScopusMergeList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"csv" | "txt" | null>(null);
  const [tab, setTab] = useState<"list" | "compare">("list");
  const showSystem = () => {
    setTab("list"); setData(null); setError(null);
    getScopusMergeList().then(setData).catch((err) => setError(getApiErrorMessage(err, copy.loadError)));
  };

  useEffect(() => {
    getScopusMergeList()
      .then(setData)
      .catch((err) => setError(getApiErrorMessage(err, copy.loadError)));
  }, [copy.loadError]);

  const download = async (format: "csv" | "txt") => {
    setBusy(format);
    try {
      const { blob, filename } = await downloadScopusMergeList(format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(copy.exportError, getApiErrorMessage(err, copy.exportError));
    } finally {
      setBusy(null);
    }
  };

  const copyText = async () => {
    if (!data?.ready_total || !data.text) return;
    try {
      await navigator.clipboard.writeText(data.text);
      toast.success(copy.copy, copy.copied.replace("{count}", String(data.ready_total)));
    } catch {
      toast.error(copy.copyError, copy.copyHint);
    }
  };

  return (
    <ModalPortal>
      <div className="fixed inset-x-0 top-16 bottom-0 md:left-[var(--app-sidebar-w)] z-50 flex items-center justify-center overflow-hidden bg-black/60 p-4 modal-backdrop-in">
        <div role="dialog" aria-modal="true" aria-labelledby="merge-list-title"
          className="flex h-full w-full flex-col overflow-hidden rounded-card border border-blue-200 bg-white shadow-2xl modal-panel-in">
          <div className="flex items-center justify-between border-b border-blue-100 bg-blue-50 px-5 py-4 shrink-0">
            <div>
              <h3 id="merge-list-title" className="text-base font-bold text-[#2f4ea6] sm:text-lg">
                {copy.title}
              </h3>
              <p className="text-xs text-slate-500">
                {copy.description}
              </p>
            </div>
            <button type="button" onClick={onClose} aria-label={copy.close}
              className="rounded-[5px] p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 cursor-pointer">
              <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>

          <div className="flex gap-1 border-b border-slate-200 px-5 shrink-0">
            {(["list", "compare"] as const).map((k) => (
              <button key={k} type="button" onClick={() => k === "list" ? showSystem() : setTab(k)}
                className={`-mb-px border-b-2 px-3 py-2 text-sm font-semibold cursor-pointer ${tab === k ? "border-[#3A5FC3] text-[#3A5FC3]" : "border-transparent text-slate-500 hover:text-slate-700"}`}>
                {k === "list" ? copy.systemTab : copy.compareTab}
              </button>
            ))}
          </div>

          <div className="min-h-0 flex-1 overflow-auto p-5 text-sm">
            {tab === "compare" && <ScopusMergeCompare locale={locale} onShowSystem={showSystem} />}
            {tab === "list" && error && <p className="text-rose-600">{error}</p>}
            {tab === "list" && !data && !error && <LoadingState label={copy.loading} className="py-12" />}
            {tab === "list" && data && (
              <>
                <p className="mb-3 text-slate-600">
                  {copy.summary.replace("{total}", String(data.total)).replace("{ready}", String(data.ready_total)).replace("{review}", String(data.needs_review_total))}
                </p>
                {data.ready_total === 0 && <p className="mb-3 text-amber-700">{copy.emptyReady}</p>}
                <div className="overflow-x-auto rounded-[5px] border border-slate-200">
                  <table className="w-full text-left text-sm">
                    <thead className="bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-3 py-2 font-semibold">#</th>
                        <th className="px-3 py-2 font-semibold">{copy.lecturer}</th>
                        <th className="px-3 py-2 font-semibold">{copy.ids} · {copy.review}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.items.map((r, n) => (
                        <tr key={r.lecturer_id} className="border-t border-slate-100 align-top">
                          <td className="px-3 py-2 text-slate-500">{n + 1}</td>
                          <td className="px-3 py-2">
                            <div className="font-semibold text-slate-800">{r.full_name}</div>
                            <div className="text-xs text-slate-500">{r.email ?? "-"}</div>
                          </td>
                          <td className="px-3 py-2">
                            <ScopusMergeReportDetails report={r} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>

          <div className={`${tab === "list" ? "flex" : "hidden"} flex-wrap justify-end gap-2 border-t border-slate-100 px-5 py-3 shrink-0`}>
            <button type="button" className={buttonClass("secondary", "md")} disabled={!data?.ready_total} onClick={copyText}>
              {copy.copy}
            </button>
            <button type="button" className={buttonClass("secondary", "md")} disabled={!data?.ready_total || busy !== null} onClick={() => download("txt")}>
              {busy === "txt" ? copy.exporting : copy.downloadTxt}
            </button>
            <button type="button" className={buttonClass("primary", "md")} disabled={!data || busy !== null} onClick={() => download("csv")}>
              {busy === "csv" ? copy.exporting : copy.downloadCsv}
            </button>
          </div>
        </div>
      </div>
    </ModalPortal>
  );
}
