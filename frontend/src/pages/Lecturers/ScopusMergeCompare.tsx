import { useState } from "react";
import { Link } from "react-router-dom";
import { getApiErrorMessage } from "../../api/errors";
import { compareScopusMergeList, type MergeCompareResult, type MergeIdRow, type MergeIdRows } from "../../api/lecturers";
import { assignScopusIdentity, setPrimaryScopusIdentity } from "../../api/lecturerScopus";
import { reopenRejectedCandidate } from "../../api/reviews";
import { buttonClass } from "../../components/ui/Button";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n";

const linkClass = "text-[#3A5FC3] underline underline-offset-2";
const fill = (s: string, v: Record<string, string | number>) => s.replace(/\{(\w+)\}/g, (m, k: string) => String(v[k] ?? m));

type Editing = { key: string; kind: "accept" | "primary" | "reopen"; reason: string } | null;

/** Paste "email ID (n) ID (n)" lines; each ID is reported as in / not in the system.
 * Nothing changes unless the ADMIN presses Accept or chooses a main ID (both with a reason,
 * through the normal review endpoints). */
export default function ScopusMergeCompare(_props: { locale: string; onShowSystem?: () => void }) {
  const { t } = useI18n();
  const c = t.externalIdCompare;
  const toast = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<MergeCompareResult | null>(null);
  const [editing, setEditing] = useState<Editing>(null);

  const run = async (quiet = false) => {
    if (!quiet) { setBusy(true); setResult(null); }
    try { setResult(await compareScopusMergeList(text)); }
    catch (err) { toast.error(c.compareError, getApiErrorMessage(err)); }
    finally { setBusy(false); }
  };

  const loadFile = async (file: File | undefined) => {
    if (!file) return;
    try { setText(await file.text()); setResult(null); } catch { toast.error(c.fileError, ""); }
  };

  const save = async (lecturerId: string, row: MergeIdRow) => {
    if (!editing) return;
    const reason = editing.reason.trim();
    if (!reason) { toast.error(c.reasonRequired, ""); return; }
    setSaving(true);
    try {
      if (editing.kind === "accept") {
        await assignScopusIdentity(lecturerId, { scopus_id: row.scopus_id, reason, create_author_if_missing: true });
        toast.success(fill(c.accepted, { id: row.scopus_id }), "");
      } else if (editing.kind === "reopen") {
        if (!row.candidate_id || row.candidate_version == null) return;
        await reopenRejectedCandidate(row.candidate_id, { candidate_version: row.candidate_version, reason });
        toast.success(fill(c.reopened, { id: row.scopus_id }), "");
      } else if (row.identity_id) {
        await setPrimaryScopusIdentity(lecturerId, { identity_id: row.identity_id, reason });
        toast.success(fill(c.primarySaved, { id: row.scopus_id }), "");
      }
      setEditing(null);
      await run(true);
    } catch (err) {
      toast.error(c.actionError, getApiErrorMessage(err));
    } finally { setSaving(false); }
  };

  const confirmSuggested = async (lecturerId: string, row: MergeIdRow) => {
    if (!row.identity_id) return;
    setSaving(true);
    try {
      await setPrimaryScopusIdentity(lecturerId, { identity_id: row.identity_id, reason: fill(c.suggestedReason, { count: row.publication_count }) });
      toast.success(fill(c.primarySaved, { id: row.scopus_id }), "");
      await run(true);
    } catch (err) { toast.error(c.actionError, getApiErrorMessage(err)); }
    finally { setSaving(false); }
  };

  const stateText = (r: MergeIdRow) => r.state === "LINKED" ? (r.in_list ? c.inSystem : c.systemExtra)
    : r.state === "OTHER" ? fill(c.ownedBy, { name: r.owners.join(", ") })
      : r.state === "DECIDED" ? c.decided : c.notInSystem;

  const copyResult = async () => {
    if (!result) return;
    const lines = result.people.map((p) => `${p.email ?? p.name} ` + p.id_rows.filter((r) => r.in_list)
      .map((r) => `${r.scopus_id} (${r.publication_count}) ${stateText(r)}`).join("; "));
    try { await navigator.clipboard.writeText(lines.join("\n")); toast.success(c.copied, ""); }
    catch { toast.error(c.copyError, ""); }
  };

  const idList = (lecturerId: string | null, g: MergeIdRows, canAct: boolean) => {
    const linkedCount = g.id_rows.filter((r) => r.state === "LINKED").length;
    return <ul className="mt-1 space-y-1">
      {g.id_rows.map((r) => {
        const key = `${lecturerId}-${r.scopus_id}`;
        const isPrimary = g.primary_scopus_id === r.scopus_id;
        const isSuggested = !g.primary_scopus_id && g.suggested_primary_scopus_id === r.scopus_id;
        const ok = r.state === "LINKED";
        const edit = editing?.key === key ? editing : null;
        return <li key={r.scopus_id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-mono text-xs">{r.scopus_id} ({r.publication_count})</span>
          <span className={ok ? "text-emerald-700" : r.state === "MISSING" ? "text-rose-700" : "text-amber-700"}>— {stateText(r)}</span>
          {r.listed_count != null && r.listed_count !== r.publication_count && <span className="text-xs text-slate-400">({fill(c.listSays, { count: r.listed_count })})</span>}
          {isPrimary && <span className="rounded-[5px] bg-emerald-100 px-1.5 text-xs font-semibold text-emerald-800">{c.primary}</span>}
          {isSuggested && <span className="rounded-[5px] bg-[#3A5FC3]/10 px-1.5 text-xs font-semibold text-[#3A5FC3]">{c.suggested}</span>}
          {r.state === "DECIDED" && r.decided_status !== "REJECTED" && r.candidate_id && <Link className={`${linkClass} text-xs`} target="_blank" rel="noopener noreferrer"
            to={`/reviews?candidate_id=${encodeURIComponent(r.candidate_id)}&q=${encodeURIComponent(r.scopus_id)}`}>{c.openReview}</Link>}
          {canAct && lecturerId && !edit && <>
            {r.state === "DECIDED" && r.decided_status === "REJECTED" && r.candidate_id && r.candidate_version != null && <button type="button" disabled={saving} className={buttonClass("secondary", "sm")}
              onClick={() => setEditing({ key, kind: "reopen", reason: c.reopenReasonDefault })}>{c.reopen}</button>}
            {r.state === "MISSING" && <button type="button" disabled={saving} className={buttonClass("primary", "sm")}
              onClick={() => setEditing({ key, kind: "accept", reason: c.acceptReasonDefault })}>{c.accept}</button>}
            {ok && isSuggested && <button type="button" disabled={saving} className={buttonClass("tonal", "sm")} onClick={() => void confirmSuggested(lecturerId, r)}>{c.confirmSuggested}</button>}
            {ok && !isPrimary && linkedCount >= 2 && <button type="button" disabled={saving} className={buttonClass("secondary", "sm")}
              onClick={() => setEditing({ key, kind: "primary", reason: "" })}>{c.makePrimary}</button>}
          </>}
          {edit && lecturerId && <span className="flex w-full flex-wrap items-center gap-2 pl-4">
            <input autoFocus value={edit.reason} aria-label={c.reason} placeholder={edit.kind === "primary" ? c.primaryReasonPlaceholder : c.reason}
              onChange={(e) => setEditing({ ...edit, reason: e.target.value })}
              className="h-7 min-w-[260px] flex-1 rounded-[5px] border border-slate-300 px-2 text-xs focus:border-[#3A5FC3] focus:outline-none" />
            <button type="button" disabled={saving || !edit.reason.trim()} className={buttonClass("primary", "sm")} onClick={() => void save(lecturerId, r)}>{c.save}</button>
            <button type="button" disabled={saving} className={buttonClass("secondary", "sm")} onClick={() => setEditing(null)}>{c.cancel}</button>
          </span>}
        </li>;
      })}
    </ul>;
  };

  const listed = result?.people.flatMap((p) => p.id_rows.filter((r) => r.in_list)) ?? [];

  return (
    <div className="space-y-3">
      <p className="text-slate-600">{c.hint}</p>
      <textarea value={text} disabled={busy} aria-label={c.hint} rows={6} placeholder={c.placeholder}
        onChange={(e) => { setText(e.target.value); setResult(null); setEditing(null); }}
        className="w-full rounded-[5px] border border-slate-300 p-3 font-mono text-xs focus:border-[#3A5FC3] focus:outline-none" />
      <div className="flex flex-wrap items-center gap-2">
        <label className={buttonClass("secondary", "md")}>
          {c.chooseFile}
          <input type="file" accept=".txt,.csv,.tsv" disabled={busy} className="hidden" onChange={(e) => { void loadFile(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <button type="button" className={buttonClass("primary", "md")} disabled={busy || !text.trim()} onClick={() => void run()}>
          {busy ? c.comparing : c.compare}
        </button>
        {result && result.people.length > 0 && <button type="button" className={buttonClass("secondary", "md")} onClick={() => void copyResult()}>{c.copy}</button>}
      </div>

      {result && <>
        <p className="font-semibold text-slate-800">{fill(c.summary, {
          people: result.people.length,
          inSystem: listed.filter((r) => r.state === "LINKED").length,
          notInSystem: listed.filter((r) => r.state !== "LINKED").length,
        })}</p>

        <div className="divide-y divide-slate-100 rounded-[5px] border border-slate-200">
          {result.people.map((p, n) => {
            const active = !!p.lecturer && p.lecturer.is_active;
            return <div key={`${p.email ?? p.name}-${n}`} className="p-3">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-semibold text-slate-800">{p.lecturer?.full_name ?? p.name}</span>
                <span className="text-xs text-slate-500">{p.lecturer?.email ?? p.email ?? ""}</span>
                {p.lecturer && <Link className={`${linkClass} text-xs`} target="_blank" rel="noopener noreferrer" to={`/lecturers?lecturer_id=${encodeURIComponent(p.lecturer.id)}`}>{c.openProfile}</Link>}
                {!p.lecturer && <span className="text-xs text-rose-700">{c.notFound}</span>}
                {p.lecturer && !p.lecturer.is_active && <span className="text-xs text-amber-700">{c.inactive}</span>}
              </div>
              {idList(p.lecturer?.id ?? null, p, active)}
            </div>;
          })}
        </div>

        {result.scopus_ids.length > 0 && <div className="rounded-[5px] border border-slate-200 p-3">
          <p className="font-semibold text-slate-700">{c.lookups}</p>
          <ul className="mt-1 space-y-1">{result.scopus_ids.map((x, n) => <li key={`${x.scopus_id}-${n}`}>
            {x.name} <span className="font-mono text-xs">{x.scopus_id} ({x.publication_count})</span>{" "}
            <span className={x.approved_for.length ? "text-emerald-700" : "text-rose-700"}>— {x.approved_for.length ? fill(c.ownedBy, { name: x.approved_for.join(", ") }) : c.notInSystem}</span>
          </li>)}</ul>
        </div>}

        {result.system_only.length > 0 && <details className="rounded-[5px] border border-slate-200">
          <summary className="cursor-pointer p-3 font-semibold text-[#3A5FC3]">{fill(c.systemOnly, { count: result.system_only.length })}</summary>
          <div className="divide-y divide-slate-100 border-t border-slate-100">
            {result.system_only.map((x) => <div key={x.lecturer.id} className="p-3">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-semibold text-slate-800">{x.lecturer.full_name}</span>
                <span className="text-xs text-slate-500">{x.lecturer.email ?? ""}</span>
                <Link className={`${linkClass} text-xs`} target="_blank" rel="noopener noreferrer" to={`/lecturers?lecturer_id=${encodeURIComponent(x.lecturer.id)}`}>{c.openProfile}</Link>
              </div>
              {idList(x.lecturer.id, x, true)}
            </div>)}
          </div>
        </details>}
      </>}
    </div>
  );
}
