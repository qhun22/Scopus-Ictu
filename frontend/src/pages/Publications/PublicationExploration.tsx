import { useState } from "react";
import { Link } from "react-router-dom";
import Button from "../../components/ui/Button";
import { useAuth } from "../../contexts/AuthContext";
import { useI18n } from "../../i18n";
import type { ExplorationStatistics, PublicationDetailResponse } from "../../types/publication";
import { saveBlob } from "../../utils/saveBlob";

const panel = "min-w-0 rounded-[5px] border border-slate-200 bg-white p-4 sm:p-5 space-y-3";

export function PublicationStatistics({ value, positionsOnly = false }: { value?: ExplorationStatistics | null; positionsOnly?: boolean }) {
  const { t } = useI18n();
  const c = t.publicationExploration;
  if (!value) return null;
  const blocks = ([[c.categories, value.publication_categories, c.categoryLabels], [c.positions, value.author_positions, c.positionLabels]] as const)
    .filter(([title]) => !positionsOnly || title === c.positions);
  return <section className={positionsOnly ? "min-w-0 space-y-3" : panel} data-testid="exploration-statistics">
    {!positionsOnly && <h2 className="font-bold text-slate-800">{c.statistics} · {value.total_publications}</h2>}
    <p className="text-sm text-slate-600">{value.position_denominator === "AUTHOR_SLOTS" ? c.slotScope : c.publicationScope}</p>
    <div className={`grid gap-4 ${positionsOnly ? "sm:max-w-md" : "sm:grid-cols-2"}`}>
      {blocks.map(([title, counts, labels]) => <div key={title}>
        <h3 className="mb-2 text-sm font-semibold">{title}</h3>
        <dl className="space-y-1 text-sm">{Object.entries(counts).map(([key, count]) => <div key={key} className="flex justify-between gap-3"><dt>{labels[key] ?? key}</dt><dd className="font-semibold tabular-nums">{count}</dd></div>)}</dl>
      </div>)}
    </div>
    <p className="text-xs text-slate-500">{c.positionHint}</p>
  </section>;
}

export function PublicationSourceContent({ publication, onNavigateAway }: { publication: PublicationDetailResponse; onNavigateAway?: () => void }) {
  const { t } = useI18n();
  const c = t.publicationExploration;
  const [version, setVersion] = useState(0);
  // Source-record details (versions, provenance, method notes) are for staff only.
  const { user } = useAuth();
  const isStaff = !!user;
  const sources = publication.source_supplement;
  const selected = sources?.versions[version] ?? sources?.versions[0];
  return <section className={panel} data-testid="publication-source-content">
    <h2 className="font-bold text-slate-800">{c.title}</h2>
    {isStaff && <p className="text-sm text-slate-600">{c.sourceNotice}</p>}
    {isStaff && sources?.has_differences && <p className="text-sm text-amber-800">{c.differences}</p>}
    {isStaff && !!sources?.versions.length && <label className="flex flex-wrap items-center gap-2 text-sm">{c.sourceVersion}
      <select aria-label={c.sourceVersion} value={version} onChange={e => setVersion(Number(e.target.value))} className="max-w-full rounded-[5px] border border-slate-300 p-1.5">
        {sources.versions.map((v, i) => <option key={v.source_version} value={i}>{c.sourceVersion} {v.source_version}</option>)}
      </select>
    </label>}
    {isStaff && selected?.provenance && <p className="break-all text-xs text-slate-500">{selected.provenance.file_name} · {selected.provenance.row_number} · {selected.provenance.file_sha256}</p>}
    <h3 className="font-semibold text-sm">{c.abstract}</h3>
    <p className="whitespace-pre-wrap break-words text-sm text-slate-700">{selected?.abstract || c.missing}</p>
    {([[c.authorKeywords, selected?.author_keywords], [c.indexKeywords, selected?.index_keywords]] as const).map(([label, terms]) => <div key={label}>
      <h3 className="mb-2 text-sm font-semibold">{label}</h3>
      {terms?.length ? <div className="flex flex-wrap gap-2">{terms.map(term => <Link key={term} to={`/publications?q=${encodeURIComponent(term)}`} onClick={onNavigateAway} className="max-w-full break-words rounded-[5px] bg-blue-50 px-2 py-1 text-sm text-[#3A5FC3] hover:underline" data-testid="keyword-link">{term}</Link>)}</div> : <p className="text-sm text-slate-500">{c.missing}</p>}
    </div>)}
    {isStaff && <p className="text-xs text-slate-500">{c.keywordHint}</p>}
  </section>;
}

export function PublicationBibtex({ publication }: { publication: PublicationDetailResponse }) {
  const { t } = useI18n();
  const c = t.publicationExploration;
  const [message, setMessage] = useState<"copied" | "copyError" | null>(null);
  const { user } = useAuth();
  const bib = publication.bibtex;
  if (!bib) return null;
  const copy = async () => {
    try { await navigator.clipboard.writeText(bib.text); setMessage("copied"); }
    catch { setMessage("copyError"); }
  };
  return <section className={panel} data-testid="publication-bibtex">
    <h2 className="font-bold text-slate-800">{c.bibtex}</h2>
    {(user || bib.author_name_basis === "UNAVAILABLE") && <p className="text-sm text-slate-600">{bib.author_name_basis === "UNAVAILABLE" ? c.missingNames : c.literalNames}</p>}
    <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-all rounded-[5px] bg-slate-50 p-3 text-xs" tabIndex={0}>{bib.text}</pre>
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" onClick={() => void copy()}>{c.copy}</Button>
      <Button variant="secondary" onClick={() => saveBlob(new Blob([bib.text], { type: "application/x-bibtex;charset=utf-8" }), bib.filename)}>{c.download}</Button>
    </div>
    {message && <p role="status" className="text-sm">{c[message]}</p>}
  </section>;
}
