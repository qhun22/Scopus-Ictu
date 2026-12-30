import { useId } from "react";
import type { ScopusImportItem } from "../../api/lecturerImport";
import { useI18n } from "../../i18n";

/** `preview`: before confirming an import; restoring there covers every lecturer in the file.
 * `pending`: after import; the bulk restore covers active lecturers only, inactive ones are
 * restored from their own profile. Every number is counted from `items`.
 */
export type ScopusImportReviewScope = "preview" | "pending";

const countIds = (items: ScopusImportItem[]) =>
  items.reduce((total, item) => total + item.scopus_ids.length, 0);

export const isActiveItem = (item: ScopusImportItem) => item.is_active !== false;

function fill(template: string, items: ScopusImportItem[]) {
  return template.replace("{count}", String(countIds(items))).replace("{lecturers}", String(items.length));
}

function ItemList({ items, primaryLabel }: { items: ScopusImportItem[]; primaryLabel: string }) {
  return (
    <ul className="mt-2 max-h-64 space-y-2 overflow-y-auto">
      {items.map((item, index) => (
        <li key={item.lecturer_id ?? index} className="rounded-[5px] border border-slate-200 px-3 py-2">
          <p className="font-semibold">{item.full_name} - {item.institutional_email}</p>
          <p className="break-words">{item.scopus_ids.join(", ")}</p>
          {item.primary_scopus_id && <p>{primaryLabel}: {item.primary_scopus_id}</p>}
        </li>
      ))}
    </ul>
  );
}

export default function ScopusImportReview({ scope, items, checked, reason, disabled, onChecked, onReason }: {
  scope: ScopusImportReviewScope;
  items: ScopusImportItem[];
  checked: boolean;
  reason: string;
  disabled: boolean;
  onChecked: (value: boolean) => void;
  onReason: (value: string) => void;
}) {
  const { t } = useI18n();
  const s = t.lecturerImport;
  const reasonId = useId();
  if (!items.length) return null;
  const active = items.filter(isActiveItem);
  const inactive = items.filter((item) => !isActiveItem(item));
  const restorable = scope === "preview" ? items : active;
  return (
    <section className="space-y-3 rounded-[5px] border border-slate-200 bg-white p-4 text-sm">
      <h3 className="font-bold text-slate-800">{scope === "preview" ? s.scopusReviewTitle : s.scopusPendingTitle}</h3>
      {scope === "preview" ? (
        <>
          <p data-testid="scopus-restore-count">{fill(s.scopusPreviewCount, items)}</p>
          <ul className="list-disc space-y-0.5 pl-5" data-testid="scopus-restore-groups">
            <li>{fill(s.scopusGroupActive, active)}</li>
            <li>{fill(s.scopusGroupInactive, inactive)}</li>
          </ul>
          <p className="text-slate-600">{s.scopusPreviewExplain}</p>
        </>
      ) : (
        <>
          <p data-testid="scopus-restore-count">{fill(s.scopusPendingCount, items)}</p>
          <ul className="list-disc space-y-0.5 pl-5" data-testid="scopus-restore-groups">
            {active.length > 0 && <li>{fill(s.scopusPendingBulk, active)}</li>}
            {inactive.length > 0 && <li>{fill(s.scopusPendingInactive, inactive)}</li>}
          </ul>
          {active.length > 0 && <p className="text-slate-600">{s.scopusPendingExplain}</p>}
        </>
      )}
      {restorable.length > 0 && (
        <details>
          <summary className="cursor-pointer font-semibold">{t.common.viewDetails}</summary>
          <ItemList items={restorable} primaryLabel={s.scopusReviewPrimary} />
        </details>
      )}
      {scope === "pending" && inactive.length > 0 && (
        <details>
          <summary className="cursor-pointer font-semibold">{s.scopusInactiveList}</summary>
          <ItemList items={inactive} primaryLabel={s.scopusReviewPrimary} />
        </details>
      )}
      {restorable.length > 0 && (
        <label className="flex items-start gap-2">
          <input type="checkbox" data-testid="scopus-restore-toggle" checked={checked} disabled={disabled} onChange={(e) => onChecked(e.target.checked)} className="mt-1 h-4 w-4 shrink-0 accent-slate-600" />
          <span>{s.scopusReviewConfirm}</span>
        </label>
      )}
      {restorable.length > 0 && checked && (
        <div className="space-y-1">
          <label htmlFor={reasonId} className="block font-semibold">{s.scopusReviewReason}</label>
          <input id={reasonId} value={reason} maxLength={4000} disabled={disabled} required
            placeholder={s.scopusReviewReasonPlaceholder} aria-invalid={!reason.trim()}
            onChange={(e) => onReason(e.target.value)} className="h-9 w-full rounded-[5px] border border-slate-200 px-3" />
          {!reason.trim() && <p className="text-amber-700">{s.scopusReviewReasonRequired}</p>}
        </div>
      )}
    </section>
  );
}
