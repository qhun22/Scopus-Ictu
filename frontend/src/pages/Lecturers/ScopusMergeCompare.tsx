import { useState } from "react";
import { Link } from "react-router-dom";
import { getApiErrorMessage } from "../../api/errors";
import { compareScopusMergeList, type MergeCompareResult, type MergeIdView } from "../../api/lecturers";
import { buttonClass } from "../../components/ui/Button";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n";
import ScopusMergeReportDetails from "./ScopusMergeReportDetails";
import ScopusIdentityReviewLinks, { reviewLinkClass } from "./ScopusIdentityReviewLinks";

const VERDICT_STYLE: Record<string, string> = {
  "Khớp": "border-emerald-400 text-emerald-700",
  "Hệ thống tìm thêm ID mới": "border-[#3A5FC3] text-[#3A5FC3]",
  "Có ID mới và có ID chưa liên kết": "border-amber-400 text-amber-700",
  "Có ID trong danh sách chưa liên kết": "border-amber-400 text-amber-700",
  "Chưa khớp được hồ sơ giảng viên": "border-rose-300 text-rose-700",
};

function idText(v: MergeIdView, vi: boolean): string {
  const who = [v.approved_for.length
    ? (vi ? `đã gắn: ${v.approved_for.join(", ")}` : `linked: ${v.approved_for.join(", ")}`)
    : "", v.pending_for.length
      ? (vi ? `chờ duyệt: ${v.pending_for.join(", ")}` : `pending: ${v.pending_for.join(", ")}`)
      : ""].filter(Boolean).join("; ") || (v.in_data
        ? (vi ? "có trong dữ liệu, chưa gắn" : "in data, not linked")
        : (vi ? "không có trong dữ liệu đã nhập" : "not in imported data"));
  return `${v.scopus_id} (${v.publication_count})${v.preferred_name ? ` ${v.preferred_name}` : ""} - ${who}`;
}

/** Paste an external list of lecturers and Scopus IDs; see what the system confirms or adds. Read-only. */
export default function ScopusMergeCompare({ locale, onShowSystem }: { locale: string; onShowSystem?: () => void }) {
  const vi = locale === "vi";
  const { t } = useI18n();
  const copy = t.scopusMergeReport;
  const c = t.scopusReconciliation;
  const toast = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<MergeCompareResult | null>(null);

  const run = async () => {
    setBusy(true);
    setResult(null);
    try {
      setResult(await compareScopusMergeList(text));
    } catch (err) {
      toast.error(vi ? "Không đối chiếu được" : "Compare failed", getApiErrorMessage(err, vi ? "Lỗi máy chủ." : "Server error."));
    } finally {
      setBusy(false);
    }
  };

  const loadFile = async (file: File | undefined) => {
    if (!file) return;
    try { setText(await file.text()); setResult(null); }
    catch { toast.error(c.fileError, ""); }
  };

  const downloadInternal = () => {
    if (!result) return;
    const url = URL.createObjectURL(new Blob([result.text], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a"); a.href = url; a.download = "doi_chieu_noi_bo.txt";
    document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
  };
  const countText = (value: string, fields: Record<string, number>) =>
    value.replace(/\{(\w+)\}/g, (match, key: string) => String(fields[key] ?? match));

  const copyEnriched = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.text);
      toast.success(copy.copyInternal, copy.copiedInternal);
    } catch {
      toast.error(vi ? "Không sao chép được" : "Copy failed", "");
    }
  };

  return (
    <div className="space-y-4">
      <p className="rounded-[5px] border border-amber-300 bg-amber-50 p-3 text-amber-800">
        {copy.internalOnly}
      </p>
      <p className="text-slate-600">
        {vi
          ? "Dán danh sách giảng viên và Scopus ID cần đối chiếu (dạng \"Email ID (số bài) ID (số bài)\" hoặc \"Tên ID (số bài) ID (số bài)\"; có email thì tìm hồ sơ theo email trước, không có mới tìm theo họ tên; bảng copy từ trang Hướng dẫn gộp tài khoản Scopus của nhà trường, hoặc các dòng \"Tên trên Scopus  ID  Số bài\"), hoặc chọn tệp .txt/.csv. Hệ thống chỉ đối chiếu, không thay đổi dữ liệu."
          : "Paste the list (\"Email ID (papers) ...\" or \"Name ID (papers) ...\"; an email is matched to the lecturer profile first, otherwise the full name; a table copied from the university's Scopus merge guide page, or \"Scopus name  ID  papers\" rows) or pick a .txt/.csv file. Compare only; nothing is changed."}
      </p>
      <textarea
        value={text}
        disabled={busy}
        aria-label={c.reference}
        onChange={(e) => { setText(e.target.value); setResult(null); }}
        rows={8}
        className="w-full rounded-[5px] border border-slate-300 p-3 font-mono text-xs focus:border-[#3A5FC3] focus:outline-none"
        placeholder={vi
          ? "Ví dụ minh họa (không phải dữ liệu thật):\nmau.a@example.invalid 10000000001 (5) 10000000002 (2)\nGiảng viên mẫu B 10000000003 (3) 10000000004 (1)"
          : "Illustrative example (not real data):\nsample.a@example.invalid 10000000001 (5) 10000000002 (2)\nSample Lecturer B 10000000003 (3) 10000000004 (1)"}
      />
      <div className="flex flex-wrap items-center gap-2">
        <label className={buttonClass("secondary", "md")}>
          {vi ? "Chọn tệp" : "Choose file"}
          <input type="file" accept=".txt,.csv,.tsv" disabled={busy} className="hidden" onChange={(e) => { void loadFile(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <button type="button" className={buttonClass("primary", "md")} disabled={busy || !text.trim()} onClick={run}>
          {busy ? (vi ? "Đang đối chiếu..." : "Comparing...") : (vi ? "Đối chiếu" : "Compare")}
        </button>
        {result && (
          <button type="button" className={buttonClass("secondary", "md")} onClick={copyEnriched}>
            {copy.copyInternal}
          </button>
        )}
        {result && <button type="button" className={buttonClass("secondary", "md")} onClick={downloadInternal}>{c.downloadInternal}</button>}
        {onShowSystem && <button type="button" className={buttonClass("secondary", "md")} onClick={onShowSystem}>{c.showSubmission}</button>}
      </div>
      <p className="text-xs text-slate-500">{c.refreshHint}</p>

      {result && (
        <>
          {result.scope_counts && <div className="space-y-1 rounded-[5px] border border-slate-200 p-3" data-testid="reconciliation-scope">
            <p className="font-semibold">{countText(c.scope, { reference: result.scope_counts.reference_people, outside: result.scope_counts.system_only, total: result.scope_counts.compared_people })}</p>
            <p>{countText(c.systemScope, { groups: result.scope_counts.active_merge_groups, ready: result.scope_counts.ready_groups, review: result.scope_counts.needs_review_groups })}</p>
            <p className="text-xs text-slate-600">{countText(c.scopeHint, { inactive: result.scope_counts.inactive_reference, unresolved: result.scope_counts.unresolved_reference })}</p>
          </div>}
          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(result.summary).map(([k, n]) => (
              <span key={k} className="rounded-[5px] border border-slate-300 bg-white px-2 py-1 font-semibold text-slate-700">
                {c.verdicts[k] ?? k}: {n}
              </span>
            ))}
          </div>

          {result.people.length > 0 && (
            <div className="overflow-x-auto rounded-[5px] border border-slate-200">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="px-3 py-2 font-semibold">{vi ? "Trong danh sách" : "In the list"}</th>
                    <th className="px-3 py-2 font-semibold">{vi ? "Kết quả" : "Result"}</th>
                    <th className="px-3 py-2 font-semibold">{vi ? "Chi tiết ID" : "ID details"}</th>
                  </tr>
                </thead>
                <tbody>
                  {result.people.map((p, n) => (
                    <tr key={`${p.name}-${n}`} className="border-t border-slate-100 align-top">
                      <td className="px-3 py-2">
                        <div className="font-semibold text-slate-800">{p.name}</div>
                        {p.lecturer && <Link className={reviewLinkClass} target="_blank" rel="noopener noreferrer" to={`/lecturers?lecturer_id=${encodeURIComponent(p.lecturer.id)}`}>{c.profile}</Link>}
                        {p.lecturer && !p.lecturer.is_active && <p className="text-xs text-amber-700">{c.inactive}</p>}
                        {!p.lecturer && <><p className="text-xs text-amber-700">{c.unresolved}</p><Link className={reviewLinkClass} target="_blank" rel="noopener noreferrer" to={`/reviews?q=${encodeURIComponent(p.name)}`}>{c.queue}</Link></>}
                        <div className="text-xs text-slate-500">
                          {p.lecturer
                            ? `${vi ? "Hồ sơ" : "Profile"}: ${p.lecturer.full_name} (${p.lecturer.email ?? "-"}) · ${vi ? "khớp theo" : "by"} ${p.matched_by}`
                            : p.matched_by}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <span className={`inline-flex whitespace-nowrap rounded-[5px] border bg-white px-2 py-0.5 text-xs font-bold ${VERDICT_STYLE[p.verdict] ?? "border-slate-300 text-slate-600"}`}>
                          {c.verdicts[p.verdict] ?? p.verdict}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-mono text-xs leading-relaxed">
                        {p.matched_ids.map((v) => <div key={v.scopus_id} className="text-emerald-700">= {idText(v, vi)}<ScopusIdentityReviewLinks id={v} /></div>)}
                        {p.new_ids.map((v) => <div key={v.scopus_id} className="font-bold text-[#3A5FC3]">+ {idText(v, vi)}<ScopusIdentityReviewLinks id={v} /></div>)}
                        {p.unlinked_ids.map((v) => <div key={v.scopus_id} className="text-amber-700">? {idText(v, vi)}<ScopusIdentityReviewLinks id={v} /></div>)}
                        {(p.pending_ids ?? []).map((v) => <div key={v.scopus_id} className="text-amber-700">{c.pending}: {idText(v, vi)}<ScopusIdentityReviewLinks id={v} /></div>)}
                        {p.merge_report && <ScopusMergeReportDetails report={p.merge_report} />}
                        {!p.merge_report && <p className="text-xs text-slate-500">{c.noGroup}</p>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {result.system_only.length > 0 && (
            <div className="space-y-2">
              <h4 className="text-sm font-bold text-[#3A5FC3]">
                {vi
                  ? `Hệ thống phát hiện thêm: ${result.system_only.length} giảng viên có từ 2 Scopus ID mà danh sách chưa có`
                  : `Found by the system: ${result.system_only.length} lecturers with 2+ Scopus IDs not in the list`}
              </h4>
              <div className="overflow-x-auto rounded-[5px] border border-[#3A5FC3]/30">
                <table className="w-full text-left text-sm">
                  <thead className="bg-[#3A5FC3]/5 text-slate-600">
                    <tr>
                      <th className="px-3 py-2 font-semibold">#</th>
                      <th className="px-3 py-2 font-semibold">{vi ? "Giảng viên" : "Lecturer"}</th>
                      <th className="px-3 py-2 font-semibold">{vi ? "Các Scopus ID (số bài)" : "Scopus IDs (papers)"}</th>
                      <th className="px-3 py-2 font-semibold">{vi ? "Ghi chú" : "Note"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.system_only.map((x, n) => (
                      <tr key={x.lecturer.id} className="border-t border-slate-100 align-top">
                        <td className="px-3 py-2 text-slate-500">{n + 1}</td>
                        <td className="px-3 py-2">
                          <div className="font-semibold text-slate-800">{x.lecturer.full_name}</div>
                          <div className="text-xs text-slate-500">{x.lecturer.email ?? "-"}</div>
                        </td>
                        <td className="px-3 py-2">
                          <ScopusMergeReportDetails report={x} />
                          {(result.id_context ?? []).filter((id) => x.ids.some((g) => g.scopus_id === id.scopus_id) || x.pending_scopus_ids.includes(id.scopus_id)).map((id) => <div key={id.scopus_id} className="my-2 font-mono text-xs">{id.scopus_id}: {idText(id, vi)}<ScopusIdentityReviewLinks id={id} /></div>)}
                        </td>
                        <td className="px-3 py-2 text-xs text-amber-700">{copy.internalOnly}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {result.scopus_ids.length > 0 && (
            <div className="overflow-x-auto rounded-[5px] border border-slate-200">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="px-3 py-2 font-semibold">{vi ? "Tên trên Scopus" : "Scopus name"}</th>
                    <th className="px-3 py-2 font-semibold">Scopus ID</th>
                    <th className="px-3 py-2 font-semibold">{vi ? "Hệ thống" : "System"}</th>
                  </tr>
                </thead>
                <tbody>
                  {result.scopus_ids.map((x, n) => (
                    <tr key={`${x.scopus_id}-${n}`} className="border-t border-slate-100 align-top">
                      <td className="px-3 py-2">{x.name}</td>
                      <td className="px-3 py-2 font-mono text-xs">{x.scopus_id} ({x.publication_count})</td>
                      <td className="px-3 py-2 text-xs">
                        <div className="font-semibold text-slate-700">{c.verdicts[x.verdict] ?? x.verdict}</div>
                        <ScopusIdentityReviewLinks id={x} />
                        {x.approved_for.length > 0 && (
                          <div className="text-slate-600">{vi ? "Đã gắn" : "Linked"}: {x.approved_for.join("; ")}</div>
                        )}
                        {x.pending_for.length > 0 && (
                          <div className="text-amber-700">{vi ? "Chờ duyệt" : "Pending"}: {x.pending_for.join("; ")}</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-xs text-slate-500">
            {vi
              ? "Ký hiệu: = ID có ở cả hai bên; + ID hệ thống tìm thêm; ? ID trong danh sách nhưng chưa liên kết trong hệ thống. Số trong ngoặc là số bài trong dữ liệu đã nhập."
              : "= in both; + found by the system; ? listed but not linked here. Number in brackets = papers in imported data."}
          </p>
        </>
      )}
    </div>
  );
}
