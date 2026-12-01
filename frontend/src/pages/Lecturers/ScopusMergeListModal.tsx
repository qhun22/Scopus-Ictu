import { useEffect, useState } from "react";
import { getApiErrorMessage } from "../../api/errors";
import { downloadScopusMergeList, getScopusMergeList, type ScopusMergeList } from "../../api/lecturers";
import ModalPortal from "../../components/common/ModalPortal";
import { buttonClass } from "../../components/ui/Button";
import { useToast } from "../../contexts/ToastContext";
import ScopusMergeCompare from "./ScopusMergeCompare";

/**
 * Read-only list of active lecturers with 2+ approved Scopus IDs, in the form sent to Scopus to
 * request a merge: "Name ID (papers) ID (papers)", the ID with the most papers first (kept).
 */
export default function ScopusMergeListModal({ locale, onClose }: { locale: string; onClose: () => void }) {
  const vi = locale === "vi";
  const toast = useToast();
  const [data, setData] = useState<ScopusMergeList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"csv" | "txt" | null>(null);
  const [tab, setTab] = useState<"list" | "compare">("list");

  useEffect(() => {
    getScopusMergeList()
      .then(setData)
      .catch((err) => setError(getApiErrorMessage(err, vi ? "Không tải được danh sách." : "Could not load the list.")));
  }, [vi]);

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
      toast.error(vi ? "Lỗi xuất tệp" : "Export error", getApiErrorMessage(err, vi ? "Không xuất được tệp." : "Could not export."));
    } finally {
      setBusy(null);
    }
  };

  const copyText = async () => {
    if (!data) return;
    try {
      await navigator.clipboard.writeText(data.text);
      toast.success(vi ? "Đã sao chép" : "Copied", vi ? `${data.total} dòng gửi Scopus` : `${data.total} lines for Scopus`);
    } catch {
      toast.error(vi ? "Không sao chép được" : "Copy failed", vi ? "Hãy tải tệp TXT." : "Download the TXT file instead.");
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
                {vi ? "Danh sách đề nghị gộp Scopus ID" : "Scopus ID merge request list"}
              </h3>
              <p className="text-xs text-slate-500">
                {vi
                  ? "Giảng viên đang công tác có từ 2 Scopus ID đã duyệt. ID nhiều bài nhất đứng đầu (ID giữ lại). Chỉ để xem và xuất, không gộp hay đổi liên kết nào."
                  : "Active lecturers with 2+ approved Scopus IDs. The ID with the most papers comes first (the one to keep). View and export only; nothing is merged or changed."}
              </p>
            </div>
            <button type="button" onClick={onClose} aria-label={vi ? "Đóng" : "Close"}
              className="rounded-[5px] p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 cursor-pointer">
              <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>

          <div className="flex gap-1 border-b border-slate-200 px-5 shrink-0">
            {(["list", "compare"] as const).map((k) => (
              <button key={k} type="button" onClick={() => setTab(k)}
                className={`-mb-px border-b-2 px-3 py-2 text-sm font-semibold cursor-pointer ${tab === k ? "border-[#3A5FC3] text-[#3A5FC3]" : "border-transparent text-slate-500 hover:text-slate-700"}`}>
                {k === "list" ? (vi ? "Danh sách của hệ thống" : "System list") : (vi ? "Đối chiếu danh sách bên ngoài" : "Compare an external list")}
              </button>
            ))}
          </div>

          <div className="min-h-0 flex-1 overflow-auto p-5 text-sm">
            {tab === "compare" && <ScopusMergeCompare locale={locale} />}
            {tab === "list" && error && <p className="text-rose-600">{error}</p>}
            {tab === "list" && !data && !error && <p className="text-slate-500">{vi ? "Đang tải..." : "Loading..."}</p>}
            {tab === "list" && data && (
              <>
                <p className="mb-3 text-slate-600">
                  {vi ? `${data.total} giảng viên cần đề nghị gộp.` : `${data.total} lecturers to request a merge for.`}
                </p>
                <div className="overflow-x-auto rounded-[5px] border border-slate-200">
                  <table className="w-full text-left text-sm">
                    <thead className="bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-3 py-2 font-semibold">#</th>
                        <th className="px-3 py-2 font-semibold">{vi ? "Giảng viên" : "Lecturer"}</th>
                        <th className="px-3 py-2 font-semibold">{vi ? "Các Scopus ID (số bài)" : "Scopus IDs (papers)"}</th>
                        <th className="px-3 py-2 font-semibold">{vi ? "Ghi chú" : "Note"}</th>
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
                          <td className="px-3 py-2 font-mono text-xs">
                            {r.ids.map((i, k) => (
                              <span key={i.scopus_id} className={`mr-2 inline-block ${k === 0 ? "font-bold text-emerald-700" : "text-slate-700"}`}>
                                {i.scopus_id} ({i.publication_count})
                              </span>
                            ))}
                          </td>
                          <td className="px-3 py-2 text-xs text-amber-700">{r.note || ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>

          <div className={`${tab === "list" ? "flex" : "hidden"} flex-wrap justify-end gap-2 border-t border-slate-100 px-5 py-3 shrink-0`}>
            <button type="button" className={buttonClass("secondary", "md")} disabled={!data} onClick={copyText}>
              {vi ? "Sao chép dạng gửi Scopus" : "Copy Scopus lines"}
            </button>
            <button type="button" className={buttonClass("secondary", "md")} disabled={!data || busy !== null} onClick={() => download("txt")}>
              {busy === "txt" ? (vi ? "Đang xuất..." : "Exporting...") : (vi ? "Tải TXT" : "Download TXT")}
            </button>
            <button type="button" className={buttonClass("primary", "md")} disabled={!data || busy !== null} onClick={() => download("csv")}>
              {busy === "csv" ? (vi ? "Đang xuất..." : "Exporting...") : (vi ? "Tải CSV (Excel)" : "Download CSV (Excel)")}
            </button>
          </div>
        </div>
      </div>
    </ModalPortal>
  );
}
